# aw-import-rescuetime

Import your [RescueTime](https://www.rescuetime.com/) history into [ActivityWatch](https://activitywatch.net/).

It appears in ActivityWatch as a device of its own, `rescuetime`, next to your computer. Your categories apply to it, too.

## Usage

You need

- ActivityWatch running,
- an API key from RescueTime: log in and create one on <https://www.rescuetime.com/anapi/manage>,
- [uv](https://docs.astral.sh/uv/getting-started/installation/), which fetches everything else. On Windows, open PowerShell, install uv with `winget install astral-sh.uv`, then close PowerShell and open it again.

Look at what would be imported, from the day you choose until today. It asks for your API key:

```
uvx --from https://github.com/TimeToBuildBob/aw-import-rescuetime/archive/refs/heads/main.zip aw-import-rescuetime preview --from 2024-01-01
```

And import it:

```
uvx --from https://github.com/TimeToBuildBob/aw-import-rescuetime/archive/refs/heads/main.zip aw-import-rescuetime import-data --from 2024-01-01
```

In ActivityWatch, click **Activity**, choose the device `rescuetime`, and go to a day on which RescueTime ran.

## Good to know

- **To the hour, not to the minute:** the history is fetched as the time spent on each activity in each hour. Within an hour, the activities are placed one after the other from its start. The totals of an hour and a day are right; the exact minute of something is not known.
- **Two devices at once:** if an hour has more than 60 minutes of activity, all of it is shortened in proportion to fit. The hour that repeats when the clocks go back has room for 120 minutes.
- **Time zone:** times are read in your computer's time zone. If RescueTime is set to another one, add it: `--timezone Europe/Stockholm`.
- **Importing again** brings the days you ask for up to date. Everything else stays.
- **Entries removed in RescueTime:** an entry at the very start or end of the imported time that you removed in RescueTime stays until you undo the import.
- **To undo an import,** delete the buckets `aw-import-rescuetime-window_rescuetime` and `aw-import-rescuetime-afk_rescuetime` on ActivityWatch's **Data** page.
- RescueTime's category and productivity score are kept with each entry. You see them on the **Timeline** page when you click one.
- The key is sent to RescueTime only and not stored.
- CSV files that you got from the API by hour (`perspective=interval&resolution_time=hour&restrict_kind=activity`) can be given instead of `--from`.

## Tried with

Two months of real data (2011 and 2015) in the API's CSV format, in ActivityWatch v0.14.6. Fetching with a real API key has not been tried yet, because we have no RescueTime account. If it worked for you, or didn't, please [say so](https://github.com/TimeToBuildBob/aw-import-rescuetime/issues).

## License

MIT
