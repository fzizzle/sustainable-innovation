# Improvement Plan, 2026-11-05

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Before you start a task, write a detailed plan for it (superpowers:writing-plans). This file sets the order and the reasons; it does not give code.

**Starting point.** Everything in the [2026-10-31 plan](2026-10-31-project-improvement.md) is done, and PRs #1 and #2 are merged. The suite passes: 361 tests in about 15 s. The detector defaults to the dock gap and orders the round by absolute gap. The app has five pages and shows every time in Paris time.

**The main weakness.** Every result rests on one stretch of data, 1–4 Oct 2026. That data is now a month old. The Task 8 ordering was chosen on 1–2 Oct and confirmed on 3–4 Oct, but no test has used days the project never looked at. Better evidence matters more now than new features.

## Global constraints (carried over)

- Run commands from `velib-explorer/` unless a task says otherwise.
- `velib/validate.py` stays the only module that reads `disabled_bikes` / `disabled_docks`.
- No look-ahead. Do not retune a parameter on the data that reports it. Fix a choice before you look at the data that confirms it.
- Report lift over random beside every precision figure.
- `docs/validation-log.md` is append-only.

## To-do list

**A. Evidence (do first)**
- [ ] A1: Collect again, as a service that survives a reboot
- [ ] A2: Validate on held-out data
- [ ] A3: Run the blind Paris field check

**B. Detector**
- [ ] B1: Fix the blend slider's scale *(decision needed)*
- [ ] B2: Decide what staleness is for *(decision needed, after A2)*

**C. Repository and delivery**
- [ ] C1: Rename the default branch to `main` *(decision needed)*
- [ ] C2: Add CI
- [ ] C3: Keep snapshot growth out of git history *(decision needed)*
- [ ] C4: Keep the hosted app's data fresh

**D. Cleanup**
- [ ] D1: Remove the Kaggle path
- [ ] D2: Retire or explain `velib-data/`
- [ ] D3: Remove the themes the app no longer offers
- [ ] D4: Split `velib/ui.py`
- [ ] D5: Fix stale wording in the app README

**Done 2026-11-05:** a root README; the merged branches `docs/project-improvement-plan`, `feat/app-redesign` and `feat/round-order` deleted from GitHub; auto-delete of merged branches turned on.

---

## A. Evidence

### A1: Collect again, as a service that survives a reboot

There has been no data since 4 Oct. `./run_poller.sh start` does not survive a reboot. The project now runs on Linux, not the Mac the older notes assume.

- Add a systemd **user** unit, such as `velib-poller.service` with `Restart=on-failure`, that runs `python3 -m velib.poller run`. Run `loginctl enable-linger` so it keeps going after logout. Commit the unit and document install and uninstall in the app README.
- Keep `run_poller.sh` as the manual route.
- Target: at least two weeks, with weekdays and weekends both in it, before A2.
- Check: `systemctl --user status velib-poller` shows it running after a reboot, and a new `data/snapshots/<city>/<date>.parquet` appears each day.

### A2: Validate on held-out data

Freeze the detector as it is now: `weight_gap = 1`, absolute-gap order, `confidence 0.75`, `K = 3`. Write that down **before** looking at the new data. Then run `python3 -m velib.backtest --save` on Lyon over only the days A1 collected.

- Log mean precision@20, lift per cut-off and units reached. Split them by weekday against weekend and by time of day, because the random baseline runs from 0.28 to 0.66 through the day.
- Repeat the Task 8 comparison of orderings on the new days as a second confirmation. Do not add new candidates.
- Pass: the gap's mean lift stays at or above 1.5 and it beats random at most cut-offs. If it fails, log the failure and stop before changing anything.

### A3: Run the blind Paris field check

Paris cannot be validated from the feed, and on Lyon the gap partly rebuilds its own label: the identity holds for 63% of stations (build log). The only independent evidence is to go and look.

- On the Detector validation page, download the field sheet and its key (`velib.fieldwork.build_walk`). The sheet mixes top-ranked stations with random controls and carries no scores, so the walker cannot tell them apart. Walk it on one morning, then open the key and log the hit rate in each group.
- The sheet has no scoring step yet. Add a small `fieldwork.score_walk(sheet, key)` that joins the two and reports each group's hit rate, with a test.
- Even 20 + 20 stations would give the project its first non-circular result.

## B. Detector

### B1: Fix the blend slider's scale *(decision needed)*

Since Task 8, the score is `w·max(gap,0) + (1−w)·staleness·suspect_bikes`. The two terms are counts on different scales, so at `w = 0.5` staleness dominates. The slider no longer means what its label says. Also, `detect.DEFAULT_WEIGHT_GAP = 0.5` while the page defaults to 1.0, which is confusing to read.

Options:
1. **Rescale.** Divide each term by a robust spread, such as its 90th percentile over the round, so that `w` is a true mix. The `combined` series then changes again. Log that.
2. **Hide the blend.** Keep the gap only, and move staleness to an "experimental" toggle. Simplest, and honest given A2.

Either way, make `DEFAULT_WEIGHT_GAP` match what the page uses, and update the tests that pin it.

### B2: Decide what staleness is for *(decision needed, after A2)*

Staleness has scored below random at every reading: lift 0.45 at `alpha = 5`, and 0.69 at `alpha = 0.5`. If two more weeks still leave it below 1.0, either drop it from the ranking and keep it as context in the tooltip, or test one stated hypothesis for why it fails. Possible reasons: it pools mechanical and electric bikes; rebalancing vans reset it; low-demand stations dominate. Choose one with Fred before anyone touches the data.

## C. Repository and delivery

### C1: Rename the default branch to `main` *(decision needed)*

`velib-explorer` is also the name of the app directory, which makes "the `velib-explorer` branch" and "the `velib-explorer/` folder" easy to mix up. Renaming the branch on GitHub redirects open PRs and old links, but three other things need updating at the same time:
- the Streamlit Community Cloud app's **Branch** setting;
- the hosting table in `velib-explorer/README.md` and the branch note in the root README;
- everyone's local clone: `git branch -m velib-explorer main && git fetch && git branch -u origin/main`.

### C2: Add CI

There is no `.github/`. Add a workflow that installs `requirements.txt` on Python 3.14 and runs `python3 -m pytest -q` on every push and PR. Then protect the default branch so that merging requires a passing run. While you are in there, move `pytest` into a `requirements-dev.txt`, so the hosted app does not install it.

### C3: Keep snapshot growth out of git history *(decision needed)*

The snapshots take about 2.3 MB a day for both cities, so committing them adds about 70 MB a month and about 850 MB a year to history. That history can never be shrunk without rewriting it. Options:
1. Commit only a rolling window, such as the last 14 days, plus a daily aggregate. Archive older raw days as GitHub release assets.
2. Git LFS for `data/snapshots/**`. Check first that Streamlit Cloud can fetch LFS files on your plan.
3. Keep committing everything and accept the growth for the course's lifetime.

### C4: Keep the hosted app's data fresh

The hosted app shows whatever was last pushed, which is 4 Oct. Once A1 runs, add a daily job, either a systemd timer or `/schedule`, that pushes the new day's snapshots on a `data/…` branch, or commits straight to the default branch if Fred approves. Do this after C3, so the job follows the chosen storage rule.

## D. Cleanup

### D1: Remove the Kaggle path

Decision 6 (2026-11-03) dropped the December 2025 data, but `loaders.load_kaggle`, the `kaggle2025` branch in `build.py`, `config.KAGGLE_PARQUET` and their tests remain. Remove them, or keep them behind a one-line README note saying they are dormant. Removing them is better, because git history keeps them.

### D2: Retire or explain `velib-data/`

The 15-minute logger in `velib-data/` predates `velib.poller`, which polls every 60 s and records the same fields. Choose one:
- retire it and move `analyse_archive.py` into `velib-explorer/` or `docs/`; or
- keep it as the format-compatible extension of the upstream archive, and add a short `velib-data/README.md` that says so and says that nothing in the app needs it running.

### D3: Remove the themes the app no longer offers

`velib/themes.py` still defines Graphite, Nocturne, Signal and Papier, though only Zinc is offered. Delete them and the fonts that only they use. `static/fonts/` ships 16 files, and Zinc needs only IBM Plex. Keep `tests/test_themes.py` running over whatever remains.

### D4: Split `velib/ui.py`

At 1,095 lines and 59 functions, it is the largest module. Split it into a package without changing behaviour, roughly `ui/theme.py` (colours, ramps, legends), `ui/tables.py`, `ui/map.py`, and `ui/station.py` (dock strip, flag reasons, panel). Re-export from `ui/__init__.py` so the views do not change. The existing tests are the safety net, and the suite must pass with no test edits except imports.

### D5: Fix stale wording in the app README

`velib-explorer/README.md` still mentions the **Era comparison** page, which the five-page redesign removed (Datasets section, Kaggle bullet). Its "Broken-bike detector" section is long. Consider moving the method detail to `docs/` and linking to it, so the README stays a setup-and-orientation page.

## Suggested order

A1 now, because it needs calendar time. While the data accumulates, do C2, D1, D3, D5, then D4. Settle the decisions B1, C1 and C3 with Fred. After two weeks, do A2, then B2. Do A3 on any morning in Paris.
