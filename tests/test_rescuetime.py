"""The sample has the header and formats of RescueTime's real answers."""

import time
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

import pytest
import requests
from typer.testing import CliRunner

import aw_import_rescuetime as rt

HEADER = "Date,Time Spent (seconds),Number of People,Activity,Category,Productivity\n"
JULY = (
    "2024-07-15T09:00:00,1200,1,github.com,General Software Development,2\n"
    "2024-07-15T09:00:00,600,1,Mail,Email,0\n"
    "2024-07-15T10:00:00,3600,1,Mail,Email,0\n"
    "2024-07-15T10:00:00,3600,1,youtube.com,Video,-2\n"
)
JANUARY = "2024-01-15T09:00:00,60,1,Mail,Email,0\n"


def utc(*args):
    return datetime(*args, tzinfo=timezone.utc)


def parse(text, tz="Europe/Stockholm"):
    return rt.parse_csv((HEADER + text).splitlines(), ZoneInfo(tz))


def test_times_are_local_in_summer_and_winter():
    assert list(parse(JULY)) == [utc(2024, 7, 15, 7), utc(2024, 7, 15, 8)]
    assert list(parse(JANUARY)) == [utc(2024, 1, 15, 8)]


def test_activities_follow_each_other_within_the_hour():
    first, second = parse(JULY)[utc(2024, 7, 15, 7)]
    assert first["data"] == {
        "app": "github.com",
        "title": "github.com",
        "category": "General Software Development",
        "productivity": 2,
    }
    assert (rt._start(first), first["duration"]) == (utc(2024, 7, 15, 7), 1200)
    assert (rt._start(second), second["duration"]) == (utc(2024, 7, 15, 7, 20), 600)


def test_two_devices_at_once_fit_into_the_hour():
    assert [e["duration"] for e in parse(JULY)[utc(2024, 7, 15, 8)]] == [1800, 1800]


# The clocks go back from 03:00 to 02:00, so both hours have the same time.
OCTOBER = (
    "2024-10-27T02:00:00,3000,1,Mail,Email,0\n"
    "2024-10-27T02:00:00,2400,1,youtube.com,Video,-2\n"
)
OCTOBER_LATER = "2024-10-27T03:00:00,600,1,Mail,Email,0\n"


def test_the_repeated_hour_keeps_both_hours():
    hours = parse(OCTOBER + OCTOBER_LATER)
    events = [e for hour in hours.values() for e in hour]
    assert [e["duration"] for e in events] == [3000, 2400, 600]
    assert rt._start(events[2]) == utc(2024, 10, 27, 2)
    # More than two hours are still shortened, and other hours are as before.
    double = [e["duration"] for e in parse(OCTOBER * 2)[utc(2024, 10, 27, 0)]]
    assert sum(double) == pytest.approx(7200, abs=0.01)
    assert list(parse(OCTOBER_LATER)) == [utc(2024, 10, 27, 2)]


def test_importing_the_repeated_hour_again_replaces_it(web):
    zone = ZoneInfo("Europe/Stockholm")
    first = OCTOBER + "2024-10-27T02:00:00,900,1,github.com,General Software Development,2\n"
    for text in (first, first.replace(",900,", ",1200,")):
        rt.store("http://aw", [rt.parse_csv((HEADER + text).splitlines(), zone)])
    stored = web.buckets[rt.ACTIVITIES[0]]
    assert sorted(e["duration"] for e in stored) == [1200, 2400, 3000]


@pytest.mark.parametrize(
    "text, message",
    [("Date,Activity\n", "no column Time Spent"), (HEADER + "2024-07-15,60,1,Mail,Email,0\n", "by hour")],
)
def test_other_data_is_refused(text, message):
    with pytest.raises(rt.ImportFailed, match=message):
        rt.parse_csv(text.splitlines())


def test_totals_by_day_are_refused(tmp_path):
    path = tmp_path / "days.csv"
    path.write_text(HEADER + "2024-07-15T00:00:00,9000,1,Mail,Email,0\n")
    with pytest.raises(rt.ImportFailed, match="by day"):
        rt._load([path], None, None, None, "Asia/Kolkata")


def test_months():
    assert list(rt._months(date(2023, 12, 30), date(2024, 2, 3))) == [
        (date(2023, 12, 30), date(2023, 12, 31)),
        (date(2024, 1, 1), date(2024, 1, 31)),
        (date(2024, 2, 1), date(2024, 2, 3)),
    ]


class FakeWeb:
    """RescueTime with `csv` for each month, and ActivityWatch's buckets."""

    def __init__(self):
        self.csv, self.buckets, self.ids, self.asked = {}, {}, 0, []

    def reply(self, status=200, body=None, text="", kind="application/json"):
        resp = requests.Response()
        resp.status_code, resp._content = status, text.encode()
        resp.headers["Content-Type"] = kind
        resp.json = lambda: body
        return resp

    def get(self, url, params, timeout):
        if url == rt.RESCUETIME_API:
            if params["key"] != "good":
                return self.reply(400, text=f'{{"error":"# key not found: {params["key"]}"}}')
            self.asked.append((params["restrict_begin"], params["restrict_end"]))
            text = HEADER + self.csv.get(params["restrict_begin"][:7], "")
            return self.reply(text=text, kind="text/csv; charset=utf-8")
        return self.reply(body=list(self.buckets[url.split("/buckets/")[1].split("/")[0]]))

    def post(self, url, json, timeout):
        name = url.split("/buckets/")[1].split("/")[0]
        if not url.endswith("/events"):
            self.buckets.setdefault(name, [])
            return self.reply()
        for event in json:
            self.ids += 1
            self.buckets[name].append({**event, "id": self.ids})
        return self.reply()

    def delete(self, url, timeout):
        name, _, id = url.split("/buckets/")[1].split("/")
        self.buckets[name] = [e for e in self.buckets[name] if e["id"] != int(id)]
        return self.reply()


@pytest.fixture
def web(monkeypatch):
    web = FakeWeb()
    for method in ("get", "post", "delete"):
        monkeypatch.setattr(rt.requests, method, getattr(web, method))
    return web


def run(*args, key="good"):
    zone = ["--timezone", "Asia/Kolkata"]  # its hours start at half past in UTC
    return CliRunner().invoke(rt.app, ["import-data", *args, *zone], env={"RESCUETIME_KEY": key})


def test_importing_again_follows_rescuetime(web):
    web.csv = {"2024-01": JANUARY, "2024-07": JULY}
    assert "5 entries, 5 of them new" in run("--from", "2024-01-01", "--to", "2024-07-31").output
    assert "5 entries, 0 of them new" in run("--from", "2024-01-01", "--to", "2024-07-31").output

    assert web.asked[0] == ("2024-01-01", "2024-01-31") and len(web.asked) == 14

    # An hour that was not over at the first import, and another category for Mail.
    web.csv["2024-07"] = JULY.replace("T09:00:00,600,1,Mail,Email,0", "T09:00:00,900,1,Mail,Email,1")
    assert "4 entries, 1 of them new" in run("--from", "2024-07-01", "--to", "2024-07-31").output
    stored = web.buckets[rt.ACTIVITIES[0]]
    assert len(stored) == 5  # January is still there
    assert sorted(e["duration"] for e in stored) == [60, 900, 1200, 1800, 1800]
    assert sorted(e["duration"] for e in web.buckets[rt.ACTIVE[0]]) == [60, 2100, 3600]


@pytest.fixture
def los_angeles():
    """This computer's time zone is Los Angeles."""
    if not hasattr(time, "tzset"):
        pytest.skip("Windows has no way to set the zone of one process")
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("TZ", "America/Los_Angeles")
        time.tzset()
        yield
    time.tzset()


@pytest.mark.usefixtures("los_angeles")
@pytest.mark.parametrize("command", ["import-data", "preview"])
def test_days_are_named_in_the_zone_of_the_data(web, command):
    # 09:00 in Kolkata is still the 14th in Los Angeles.
    web.csv = {"2024-07": JULY}
    zone = ["--timezone", "Asia/Kolkata"]
    args = [command, "--from", "2024-07-01", "--to", "2024-07-31", *zone]
    result = CliRunner().invoke(rt.app, args, env={"RESCUETIME_KEY": "good"})
    assert result.exit_code == 0, result.output
    assert "2024-07-15" in result.output and "2024-07-14" not in result.output


def test_a_wrong_key_is_explained_and_not_printed(web):
    result = run("--from", "2024-07-01", key="my-secret")
    assert result.exit_code == 1
    assert "key not found" in result.output and "my-secret" not in result.output
    assert web.buckets == {}
