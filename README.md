# swimdash

Swim and recruiting dashboard, rebuilt by `swim_report.py` on a schedule
( `.github/workflows/weekly_swim_report.yml` ) and published from `docs/`.

## Data sources

- **Swimcloud** ( profile and `/times/` ): best times, Power Index, class and state recruiting ranks. This is the source of truth for best times.
- **SwimStandards** profile: fills gaps only. Its `/rankings/` pages sit behind a bot check, so they are skipped unless `SWIMSTANDARDS_RANKINGS=1`.
- **ScoreMeUp** swimmer page: best times and team, LSC, zone and USA ranks when Swimcloud blocks the script.
- **Pacific Swimming** official results ( pacswim.org, "SD3 (zipped)" files ): every swim at PC meets, posted 1 to 5 days after a meet. Each file is read once; the swimmer's swims are kept in `data/pacswim_cache.json`.
- **RSS feeds**: news.

Best times are the fastest of Swimcloud, ScoreMeUp, Pacific Swimming and earlier sourced values.

Every page shows when Swimcloud data was last confirmed. If Swimcloud can't be
reached, the page keeps the last known values, says so, and sends no PB, cut,
Power Index or rank alerts for that run.

## Where it runs

It runs on GitHub's own runners 3 times a day ( 7 AM, 1 PM and 7 PM Pacific ), with the Monday 7 AM run sending the weekly digest. A self-hosted runner is optional:

1. GitHub repo > Settings > Actions > Runners > **New self-hosted runner** ( macOS, ARM64 ), and follow the commands it shows. Then run `./svc.sh install && ./svc.sh start` in the runner folder so it starts on login.
2. Settings > Secrets and variables > Actions > **Variables** > add `SWIMDASH_RUNNER` = `self-hosted`.

Delete the variable to go back to GitHub's runners. Runs are skipped while the Mac is asleep and catch up on the next schedule.

## Tests

```
pip install -r requirements.txt pytest
python -m pytest -q tests
```
