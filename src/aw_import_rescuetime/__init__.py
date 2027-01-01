"""Import RescueTime's history into ActivityWatch.

RescueTime's API gives, for each hour, the seconds spent on each activity, in the
account's local time:

  Date,Time Spent (seconds),Number of People,Activity,Category,Productivity
  2015-09-03T06:00:00,349,1,github.com,General Software Development,2
"""

import csv
import json
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable, Iterator, Optional
from zoneinfo import ZoneInfo

import requests
import typer
from rich.console import Console
from rich.markup import escape
from rich.table import Table

app = typer.Typer(help="Import RescueTime's history into ActivityWatch", no_args_is_help=True)
console = Console()

AW_API = "http://localhost:5600/api"
RESCUETIME_API = "https://www.rescuetime.com/anapi/data"
# A device of its own, so that the history never hides what ActivityWatch records.
HOST = "rescuetime"
# The Activity page shows a device only if it has a bucket of both types.
ACTIVITIES = (f"aw-import-rescuetime-window_{HOST}", "currentwindow")
ACTIVE = (f"aw-import-rescuetime-afk_{HOST}", "afkstatus")
NEEDED = ("Date", "Time Spent (seconds)", "Activity")
HOUR = timedelta(hours=1)
CHUNK = 5000


# The start of each hour, and the events in it.
Hours = dict[datetime, list[dict]]


class ImportFailed(Exception):
    """The message says what is wrong and what to do."""


def _event(start: datetime, seconds: float, data: dict) -> dict:
    return {"timestamp": start.isoformat(), "duration": seconds, "data": data}


def _start(event: dict) -> datetime:
    return datetime.fromisoformat(event["timestamp"].replace("Z", "+00:00"))


def parse_csv(lines: Iterable[str], tz: Optional[ZoneInfo] = None) -> Hours:
    """Turn RescueTime's rows into events, in `tz` or this computer's time zone.

    The order within an hour is not known, so its activities are laid one after
    the other from the start of the hour. If they add up to more than the hour,
    because two devices were used at once, they are shortened in proportion.
    When the clocks go back, RescueTime gives the hour and its repetition the
    same time, so there is room for both.
    """
    reader = csv.DictReader(lines)
    missing = [c for c in NEEDED if c not in (reader.fieldnames or [])]
    if missing:
        raise ImportFailed(f"This is not RescueTime's CSV: no column {', '.join(missing)}.")

    rows: dict[datetime, list[tuple[int, dict]]] = defaultdict(list)
    ends: dict[datetime, datetime] = {}
    for row in reader:
        try:
            local = datetime.strptime(row["Date"], "%Y-%m-%dT%H:%M:%S")
            seconds = int(row["Time Spent (seconds)"])
        except (TypeError, ValueError) as e:
            raise ImportFailed(f"Line {reader.line_num}: {e}. The data has to be by hour.")
        # Without a zone, astimezone() takes the time as local to this computer.
        local = local.replace(minute=0, second=0, tzinfo=tz)
        hour = local.astimezone(timezone.utc)
        if seconds > 0:
            activity = row["Activity"] or "unknown"
            data = {
                "app": activity,
                "title": row.get("Document") or activity,
                "category": row.get("Category") or "",
                "productivity": int(row.get("Productivity") or 0),
            }
            rows[hour].append((seconds, data))
            # More than an hour later if the clocks go back in between.
            ends[hour] = max(hour + HOUR, (local + HOUR).astimezone(timezone.utc))

    hours: Hours = defaultdict(list)
    for hour, activities in sorted(rows.items()):
        room = (ends[hour] - hour).total_seconds()
        scale = min(1.0, room / sum(seconds for seconds, _ in activities))
        start = hour
        for seconds, data in activities:
            # aw-server keeps milliseconds
            duration = int(seconds * scale * 1000) / 1000
            hours[hour].append(_event(start, duration, data))
            start += timedelta(seconds=duration)
        # So that importing again also replaces what is in the repetition.
        hours.setdefault(ends[hour] - HOUR, [])
    return hours


def _months(first: date, last: date) -> Iterator[tuple[date, date]]:
    while first <= last:
        following = (first.replace(day=1) + timedelta(days=32)).replace(day=1)
        yield first, min(last, following - timedelta(days=1))
        first = following


def fetch(key: str, first: date, last: date) -> list[str]:
    """Get the CSV lines of one period from RescueTime."""
    params = {
        "key": key,
        "format": "csv",
        "perspective": "interval",
        "resolution_time": "hour",
        "restrict_kind": "activity",
        "restrict_begin": first.isoformat(),
        "restrict_end": last.isoformat(),
    }
    try:
        resp = requests.get(RESCUETIME_API, params=params, timeout=120)
    except requests.RequestException as e:
        # Not the error's own text: it has the address, and the key is in it.
        raise ImportFailed(f"Cannot reach RescueTime ({type(e).__name__}).")
    if resp.status_code != 200 or "csv" not in resp.headers.get("Content-Type", ""):
        answer = resp.text[:200].replace(key, "KEY")
        raise ImportFailed(f"RescueTime refused the request ({resp.status_code}): {answer}")
    return resp.content.decode("utf-8-sig").splitlines()


def active_periods(events: list[dict]) -> list[dict]:
    """The time covered by any activity, as "not away" events."""
    periods: list[list[datetime]] = []
    for event in sorted(events, key=_start):
        start = _start(event)
        end = start + timedelta(seconds=event["duration"])
        # A rest from rounding is not a break.
        if periods and start - periods[-1][1] < timedelta(seconds=1):
            periods[-1][1] = max(periods[-1][1], end)
        else:
            periods.append([start, end])
    return [_event(s, (e - s).total_seconds(), {"status": "not-afk"}) for s, e in periods]


def _key(event: dict) -> tuple:
    data = json.dumps(event["data"], sort_keys=True)
    return _start(event), round(event["duration"], 2), data


class Bucket:
    def __init__(self, aw_url: str, name: str, bucket_type: str) -> None:
        self.url = f"{aw_url}/0/buckets/{name}"
        body = {"client": "aw-import-rescuetime", "type": bucket_type, "hostname": HOST}
        resp = requests.post(self.url, json=body, timeout=10)
        if resp.status_code != 304:  # 304: the bucket exists
            resp.raise_for_status()

    def events(self) -> list[dict]:
        resp = requests.get(f"{self.url}/events", params={"limit": -1}, timeout=300)
        resp.raise_for_status()
        return resp.json()

    def replace(self, events: list[dict], stored: list[dict]) -> int:
        """Put `events` in the place of the `stored` ones. Returns how many are new."""
        ids = defaultdict(list)
        for event in stored:
            ids[_key(event)].append(event["id"])
        new = []
        for event in events:
            same = ids[_key(event)]
            if same:
                same.pop()
            else:
                new.append(event)
        for i in range(0, len(new), CHUNK):
            chunk = new[i : i + CHUNK]
            requests.post(f"{self.url}/events", json=chunk, timeout=300).raise_for_status()
        for outdated in (id for same in ids.values() for id in same):
            requests.delete(f"{self.url}/events/{outdated}", timeout=10).raise_for_status()
        return len(new)


def store(aw_url: str, periods: list[Hours]) -> int:
    """Store the events in the place of what was there for the same periods."""
    hours: Hours = {}
    for period in periods:
        hours.update(period)
    spans = [(min(period), max(period) + HOUR) for period in periods]

    bucket = Bucket(aw_url, *ACTIVITIES)
    there = [e for e in bucket.events() if any(a <= _start(e) < b for a, b in spans)]
    added = bucket.replace([e for events in hours.values() for e in events], there)
    active = Bucket(aw_url, *ACTIVE)
    active.replace(active_periods(bucket.events()), active.events())
    return added


def _zone(tz_name: Optional[str]) -> Optional[ZoneInfo]:
    try:
        return ZoneInfo(tz_name) if tz_name else None
    except (KeyError, ValueError, OSError):
        raise ImportFailed(f"Unknown time zone {tz_name}. Example: Europe/Stockholm")


def _load(
    files: Optional[list[Path]],
    first: Optional[datetime],
    last: Optional[datetime],
    key: Optional[str],
    tz_name: Optional[str],
) -> list[Hours]:
    tz = _zone(tz_name)
    periods = []
    if files:
        for path in files:
            try:
                with open(path, encoding="utf-8-sig", newline="") as f:
                    periods.append(parse_csv(f, tz))
            except (OSError, UnicodeDecodeError) as e:
                raise ImportFailed(f"Cannot read {path}: {e}")
            local = [hour.astimezone(tz) for hour in periods[-1]]
            if local and not any(time.hour for time in local):
                raise ImportFailed(f"{path} has totals by day. The data has to be by hour.")
    else:
        if not first:
            raise ImportFailed("Add the day to start from, for example --from 2024-01-01")
        key = key or typer.prompt("Your RescueTime API key", hide_input=True)
        for begin, end in _months(first.date(), (last or datetime.now()).date()):
            periods.append(parse_csv(fetch(key.strip(), begin, end), tz))
            console.print(f"{begin} to {end}: {sum(map(len, periods[-1].values()))} entries")
    periods = [p for p in periods if p]
    if not periods:
        raise ImportFailed("RescueTime has no activities for that time.")
    return periods


FILES = typer.Argument(None, help="CSV files from RescueTime's API, if you have them already")
FROM = typer.Option(None, "--from", formats=["%Y-%m-%d"], help="First day to import, e.g. 2024-01-01")
TO = typer.Option(None, "--to", formats=["%Y-%m-%d"], help="Last day to import; today if left out")
KEY = typer.Option(None, "--key", envvar="RESCUETIME_KEY", help="API key; asked for if left out")
TIMEZONE = typer.Option(
    None, "--timezone", help="Time zone set in RescueTime, if not this computer's"
)


@app.command()
def preview(
    files: Optional[list[Path]] = FILES,
    first: Optional[datetime] = FROM,
    last: Optional[datetime] = TO,
    key: Optional[str] = KEY,
    tz: Optional[str] = TIMEZONE,
    limit: int = typer.Option(20, "--limit", help="Max activities to show"),
) -> None:
    """Show what would be imported, without importing it."""
    try:
        periods = _load(files, first, last, key, tz)
        zone = _zone(tz)
        events = [e for period in periods for hour in period.values() for e in hour]
    except ImportFailed as e:
        console.print(f"[red]{escape(str(e))}[/red]")
        raise typer.Exit(1)
    totals: dict[str, float] = defaultdict(float)
    for event in events:
        totals[event["data"]["app"]] += event["duration"]
    days = [_start(e).astimezone(zone) for e in events]
    table = Table(title=f"{min(days):%Y-%m-%d} to {max(days):%Y-%m-%d}, {len(events)} entries")
    table.add_column("Activity")
    table.add_column("Hours", justify="right")
    for name, seconds in sorted(totals.items(), key=lambda t: -t[1])[:limit]:
        table.add_row(escape(name), f"{seconds / 3600:.1f}")
    console.print(table)
    console.print(f"Total: {sum(totals.values()) / 3600:.1f} hours")


@app.command()
def import_data(
    files: Optional[list[Path]] = FILES,
    first: Optional[datetime] = FROM,
    last: Optional[datetime] = TO,
    key: Optional[str] = KEY,
    tz: Optional[str] = TIMEZONE,
    aw_url: str = typer.Option(AW_API, "--aw-url", help="ActivityWatch API URL"),
) -> None:
    """Import RescueTime's history. Run it again to bring it up to date."""
    try:
        periods = _load(files, first, last, key, tz)
        zone = _zone(tz)
        added = store(aw_url, periods)
    except ImportFailed as e:
        console.print(f"[red]{escape(str(e))}[/red]")
        raise typer.Exit(1)
    except requests.ConnectionError:
        console.print(f"[red]Cannot connect to ActivityWatch at {aw_url}. Is it running?[/red]")
        raise typer.Exit(1)
    except requests.RequestException as e:
        console.print(f"[red]The import failed: {escape(str(e))}[/red]")
        raise typer.Exit(1)
    days = [hour.astimezone(zone) for period in periods for hour in period]
    count = sum(len(events) for period in periods for events in period.values())
    console.print(f"[green]{count} entries, {added} of them new.[/green]")
    console.print(
        f'In ActivityWatch, click Activity, choose the device "{HOST}", and go to a day '
        f"between {min(days):%Y-%m-%d} and {max(days):%Y-%m-%d}."
    )
