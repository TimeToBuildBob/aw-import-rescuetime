# aw-import-rescuetime

Import [RescueTime](https://www.rescuetime.com/) exports into [ActivityWatch](https://activitywatch.net/).

RescueTime is a popular productivity tracker. This tool lets you migrate your historical activity data into ActivityWatch.

## Installation

```bash
pip install aw-import-rescuetime
```

Or with uv:
```bash
uv tool install aw-import-rescuetime
```

## Usage

### 1. Export from RescueTime

1. Go to **Reports → Detailed → Activity by Category**
2. Set date range (e.g. last year)
3. Click **Export as CSV**

### 2. Preview the data

```bash
aw-import-rescuetime preview rescuetime_export.csv
```

Output shows a table of activities with duration, category, and productivity scores, plus a category summary.

Add `--json` for machine-readable output:
```bash
aw-import-rescuetime preview rescuetime_export.csv --json | jq '.[] | select(.data.productivity == 2)'
```

### 3. Import into ActivityWatch

Make sure ActivityWatch is running, then:

```bash
aw-import-rescuetime import-data rescuetime_export.csv
```

Events are imported into a new bucket `aw-import-rescuetime`. Each event corresponds to one activity row from the CSV.

**Note**: RescueTime exports aggregate data by date, not by precise timestamp. Each imported event has a timestamp of midnight UTC on the activity date, with the reported duration. This means you get accurate *totals* but not exact *when* within the day.

### Options

```
--aw-url    ActivityWatch API URL (default: http://localhost:5600/api)
--bucket    Target bucket ID (default: aw-import-rescuetime)
--dry-run   Preview without importing
```

## Event Format

Each imported event has this structure:

```json
{
  "timestamp": "2024-01-15T00:00:00+00:00",
  "duration": 3600,
  "data": {
    "activity": "Visual Studio Code",
    "category": "Editing & IDE",
    "productivity": 2,
    "productivity_label": "Very Productive",
    "number_of_people": 1
  }
}
```

Productivity scores:
- `2`: Very Productive
- `1`: Productive
- `0`: Neutral
- `-1`: Distracting
- `-2`: Very Distracting

## Related Projects

- [TimeToBuildBob/aw-import-toggl](https://github.com/TimeToBuildBob/aw-import-toggl) — Import Toggl Track exports
- [ActivityWatch/aw-import-ical](https://github.com/ActivityWatch/aw-import-ical) — Import iCal calendars
- [0xbrayo/aw-import-wakatime](https://github.com/0xbrayo/aw-import-wakatime) — Import WakaTime exports

## License

MIT
