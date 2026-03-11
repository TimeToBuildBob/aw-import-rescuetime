"""Import RescueTime CSV exports into ActivityWatch."""

import csv
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import requests
import typer
from rich.console import Console
from rich.table import Table

app = typer.Typer(help="Import RescueTime exports into ActivityWatch")
console = Console()

AW_API = "http://localhost:5600/api"
BUCKET_ID = "aw-import-rescuetime"

# RescueTime productivity score mapping
PRODUCTIVITY_LABELS = {
    -2: "Very Distracting",
    -1: "Distracting",
    0: "Neutral",
    1: "Productive",
    2: "Very Productive",
}


def parse_rescuetime_csv(filepath: Path) -> list[dict]:
    """Parse RescueTime detailed activity CSV export.

    Expected format (from Reports > Detailed > Export as CSV):
        Date,Time Spent (seconds),Number of People,Activity,Category,Productivity
    """
    events = []
    with open(filepath, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            # Skip summary rows (no Date field or Date is a total line)
            date_str = row.get("Date", "").strip()
            if not date_str or date_str.startswith("Grand Total"):
                continue

            try:
                duration_secs = int(row["Time Spent (seconds)"])
            except (ValueError, KeyError):
                continue

            if duration_secs <= 0:
                continue

            # Parse date — RescueTime uses "2024-01-15" format
            try:
                date = datetime.strptime(date_str, "%Y-%m-%d").replace(
                    tzinfo=timezone.utc
                )
            except ValueError:
                continue

            try:
                productivity = int(row.get("Productivity", "0"))
            except ValueError:
                productivity = 0

            events.append(
                {
                    "timestamp": date.isoformat(),
                    "duration": duration_secs,
                    "data": {
                        "activity": row.get("Activity", "").strip(),
                        "category": row.get("Category", "").strip(),
                        "productivity": productivity,
                        "productivity_label": PRODUCTIVITY_LABELS.get(
                            productivity, "Unknown"
                        ),
                        "number_of_people": int(row.get("Number of People", "1") or 1),
                    },
                }
            )
    return events


def _format_duration(seconds: int) -> str:
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h}h {m}m"
    return f"{m}m {s}s"


@app.command()
def preview(
    csv_file: Path = typer.Argument(..., help="Path to RescueTime CSV export"),
    json_out: bool = typer.Option(False, "--json", help="Output as JSON"),
    limit: int = typer.Option(20, "--limit", help="Max rows to show"),
) -> None:
    """Preview RescueTime CSV data without importing."""
    events = parse_rescuetime_csv(csv_file)
    if not events:
        console.print("[red]No events found in CSV.[/red]")
        raise typer.Exit(1)

    if json_out:
        print(json.dumps(events[:limit], indent=2))
        return

    # Summary by category
    by_category: dict[str, int] = {}
    for e in events:
        cat = e["data"]["category"] or "Uncategorized"
        by_category[cat] = by_category.get(cat, 0) + e["duration"]

    table = Table(title=f"RescueTime Import Preview ({len(events)} activities)")
    table.add_column("Date")
    table.add_column("Duration")
    table.add_column("Activity")
    table.add_column("Category")
    table.add_column("Productivity")

    for e in events[:limit]:
        prod = e["data"]["productivity"]
        prod_label = e["data"]["productivity_label"]
        color = {2: "green", 1: "cyan", 0: "white", -1: "yellow", -2: "red"}.get(
            prod, "white"
        )
        table.add_row(
            e["timestamp"][:10],
            _format_duration(e["duration"]),
            e["data"]["activity"][:40],
            e["data"]["category"][:30],
            f"[{color}]{prod_label}[/{color}]",
        )

    console.print(table)

    cat_table = Table(title="Time by Category")
    cat_table.add_column("Category")
    cat_table.add_column("Total Time")
    for cat, secs in sorted(by_category.items(), key=lambda x: -x[1])[:10]:
        cat_table.add_row(cat, _format_duration(secs))
    console.print(cat_table)


@app.command()
def import_data(
    csv_file: Path = typer.Argument(..., help="Path to RescueTime CSV export"),
    aw_url: str = typer.Option(AW_API, "--aw-url", help="ActivityWatch API URL"),
    bucket: str = typer.Option(BUCKET_ID, "--bucket", help="Target bucket ID"),
    dry_run: bool = typer.Option(False, "--dry-run", help="Preview without importing"),
) -> None:
    """Import RescueTime activities into ActivityWatch."""
    events = parse_rescuetime_csv(csv_file)
    if not events:
        console.print("[red]No events found in CSV.[/red]")
        raise typer.Exit(1)

    console.print(f"Found [bold]{len(events)}[/bold] activities to import")

    if dry_run:
        console.print("[yellow]Dry run — no data written.[/yellow]")
        return

    # Create bucket
    bucket_url = f"{aw_url}/0/buckets/{bucket}"
    try:
        resp = requests.post(
            bucket_url,
            json={"client": "aw-import-rescuetime", "type": "rescuetime.activity", "hostname": "imported"},
            timeout=5,
        )
        if resp.status_code not in (200, 304):
            console.print(f"[red]Failed to create bucket: {resp.status_code} {resp.text}[/red]")
            raise typer.Exit(1)
    except requests.ConnectionError:
        console.print(f"[red]Cannot connect to ActivityWatch at {aw_url}[/red]")
        raise typer.Exit(1)

    # Insert events
    events_url = f"{aw_url}/0/buckets/{bucket}/events"
    # AW expects events with timestamp, duration, data
    aw_events = [
        {"timestamp": e["timestamp"], "duration": e["duration"], "data": e["data"]}
        for e in events
    ]

    resp = requests.post(events_url, json=aw_events, timeout=30)
    if resp.status_code == 200:
        console.print(f"[green]✓ Imported {len(events)} activities into bucket '{bucket}'[/green]")
    else:
        console.print(f"[red]Import failed: {resp.status_code} {resp.text}[/red]")
        raise typer.Exit(1)
