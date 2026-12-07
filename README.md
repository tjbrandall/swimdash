# swimdash

Swim and recruiting dashboard, rebuilt by `swim_report.py` on a schedule
( `.github/workflows/weekly_swim_report.yml` ) and published from `docs/`.

## Data sources

- **Swimcloud** ( profile and `/times/` ): best times, Power Index, class and state recruiting ranks. This is the source of truth for best times.
- **SwimStandards** profile: fills gaps only. Its `/rankings/` pages sit behind a bot check, so they are skipped unless `SWIMSTANDARDS_RANKINGS=1`.
- **ScoreMeUp**: competition windows. **RSS feeds**: news.

Every page shows when Swimcloud data was last confirmed. If Swimcloud can't be
reached, the page keeps the last known values, says so, and sends no PB, cut,
Power Index or rank alerts for that run.

## Where it runs

Swimcloud blocks GitHub's cloud runners. To run on a home Mac instead:

1. GitHub repo > Settings > Actions > Runners > **New self-hosted runner** ( macOS, ARM64 ), and follow the commands it shows. Then run `./svc.sh install && ./svc.sh start` in the runner folder so it starts on login.
2. Settings > Secrets and variables > Actions > **Variables** > add `SWIMDASH_RUNNER` = `self-hosted`.

Delete the variable to go back to GitHub's runners. Runs are skipped while the Mac is asleep and catch up on the next schedule.

## Tests

```
pip install -r requirements.txt pytest
python -m pytest -q tests
```
