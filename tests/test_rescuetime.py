"""Tests for aw-import-rescuetime."""

import csv
import tempfile
from pathlib import Path

import pytest

from aw_import_rescuetime import (
    PRODUCTIVITY_LABELS,
    _format_duration,
    parse_rescuetime_csv,
)


def make_csv(rows: list[dict], tmp_path: Path) -> Path:
    """Write rows to a temp CSV file in RescueTime format."""
    filepath = tmp_path / "rescuetime_export.csv"
    fieldnames = [
        "Date",
        "Time Spent (seconds)",
        "Number of People",
        "Activity",
        "Category",
        "Productivity",
    ]
    with open(filepath, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
    return filepath


def test_parse_basic(tmp_path):
    """Parse a basic RescueTime CSV export."""
    filepath = make_csv(
        [
            {
                "Date": "2024-01-15",
                "Time Spent (seconds)": "3600",
                "Number of People": "1",
                "Activity": "Visual Studio Code",
                "Category": "Editing & IDE",
                "Productivity": "2",
            },
            {
                "Date": "2024-01-15",
                "Time Spent (seconds)": "1800",
                "Number of People": "1",
                "Activity": "YouTube",
                "Category": "Entertainment",
                "Productivity": "-2",
            },
        ],
        tmp_path,
    )
    events = parse_rescuetime_csv(filepath)
    assert len(events) == 2
    assert events[0]["data"]["activity"] == "Visual Studio Code"
    assert events[0]["data"]["category"] == "Editing & IDE"
    assert events[0]["data"]["productivity"] == 2
    assert events[0]["data"]["productivity_label"] == "Very Productive"
    assert events[0]["duration"] == 3600
    assert events[1]["data"]["productivity"] == -2
    assert events[1]["data"]["productivity_label"] == "Very Distracting"


def test_skip_grand_total_rows(tmp_path):
    """Summary/total rows should be skipped."""
    filepath = make_csv(
        [
            {
                "Date": "2024-01-15",
                "Time Spent (seconds)": "3600",
                "Number of People": "1",
                "Activity": "VS Code",
                "Category": "Editing & IDE",
                "Productivity": "2",
            },
            {
                "Date": "Grand Total",
                "Time Spent (seconds)": "7200",
                "Number of People": "1",
                "Activity": "",
                "Category": "",
                "Productivity": "0",
            },
        ],
        tmp_path,
    )
    events = parse_rescuetime_csv(filepath)
    assert len(events) == 1
    assert events[0]["data"]["activity"] == "VS Code"


def test_skip_zero_duration(tmp_path):
    """Events with zero or negative duration should be skipped."""
    filepath = make_csv(
        [
            {
                "Date": "2024-01-15",
                "Time Spent (seconds)": "0",
                "Number of People": "1",
                "Activity": "Something",
                "Category": "Other",
                "Productivity": "0",
            },
        ],
        tmp_path,
    )
    events = parse_rescuetime_csv(filepath)
    assert len(events) == 0


def test_timestamp_is_utc_midnight(tmp_path):
    """Timestamps should be UTC midnight of the export date."""
    filepath = make_csv(
        [
            {
                "Date": "2024-06-01",
                "Time Spent (seconds)": "1200",
                "Number of People": "1",
                "Activity": "Slack",
                "Category": "Communication",
                "Productivity": "0",
            },
        ],
        tmp_path,
    )
    events = parse_rescuetime_csv(filepath)
    assert events[0]["timestamp"] == "2024-06-01T00:00:00+00:00"


def test_productivity_labels():
    """All productivity scores have labels."""
    assert PRODUCTIVITY_LABELS[-2] == "Very Distracting"
    assert PRODUCTIVITY_LABELS[2] == "Very Productive"
    assert PRODUCTIVITY_LABELS[0] == "Neutral"


def test_format_duration():
    """Duration formatting is human-readable."""
    assert _format_duration(3600) == "1h 0m"
    assert _format_duration(90) == "1m 30s"
    assert _format_duration(7322) == "2h 2m"


def test_multiple_days(tmp_path):
    """Activities across multiple days are all parsed."""
    filepath = make_csv(
        [
            {
                "Date": f"2024-01-{day:02d}",
                "Time Spent (seconds)": "600",
                "Number of People": "1",
                "Activity": f"App {day}",
                "Category": "Software Development",
                "Productivity": "1",
            }
            for day in range(1, 8)
        ],
        tmp_path,
    )
    events = parse_rescuetime_csv(filepath)
    assert len(events) == 7
    assert events[0]["timestamp"][:10] == "2024-01-01"
    assert events[6]["timestamp"][:10] == "2024-01-07"


def test_total_duration(tmp_path):
    """Total duration sums correctly across all events."""
    filepath = make_csv(
        [
            {
                "Date": "2024-01-15",
                "Time Spent (seconds)": str(secs),
                "Number of People": "1",
                "Activity": f"App {i}",
                "Category": "Software Development",
                "Productivity": "1",
            }
            for i, secs in enumerate([3600, 1800, 900, 450])
        ],
        tmp_path,
    )
    events = parse_rescuetime_csv(filepath)
    total = sum(e["duration"] for e in events)
    assert total == 6750
