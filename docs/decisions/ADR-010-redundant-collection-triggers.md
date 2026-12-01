# ADR-010 – Redundant GitHub Actions triggers with a manifest-based duplicate guard

**Status:** accepted · **Date:** 2026-11-29 · **Type:** reliability fix (no change to data, targets or study window)

**Context.** Since 2026-11-28 22:02Z the hourly collection runs in GitHub Actions (ADR-007, cron `5 * * * *`).
GitHub treats scheduled workflows as best effort. Between the manual runs on 28 Nov (22:01Z, 22:06Z) and the check at
29 Nov 15:02Z, GitHub started the schedule only **twice** (02:59Z, 11:48Z), about 2 of 17 hourly slots. Every run that
did start succeeded, so the workflow was fine and the trigger was the problem. At that rate the data target O1
(≥ 24 of 27 usable dates per site) is at risk once the study window opens on 30 Nov.

Options examined:

| Option | Reliability | Cost / risk | Verdict |
|---|---|---|---|
| A. External scheduler (e.g. cron-job.org) calling the `workflow_dispatch` API hourly | High | Needs a GitHub token stored at a third party; an external account | Optional add-on, needs the student's own token |
| B. Several cron triggers per hour + a guard so only the first run collects | Better (3 chances/hour) | No secrets; skipped runs last a few seconds | **Chosen now** |
| C. Local PC as backup collector | Low (PC not always on) | Two writers of `manifest.jsonl` → git conflicts (ADR-007) | Rejected |

The old workflow could not just be triggered more often. Each Actions run starts with an **empty** PostgreSQL, so the
collector's per-slot duplicate check never sees earlier runs. This already happened once: the two manual runs at
22:01Z and 22:06Z both stored a `2205Z` snapshot for every site. In addition, every `workflow_dispatch` forced the
archive retrieval, so an hourly external trigger (A) would have called the archive every hour.

**Decision.**
1. `collect.yml` triggers at `5,25,45 * * * *`.
2. The first step runs `python -m irrigation.ciplan` (`src/irrigation/ciplan.py`, standard library only). It reads
   the committed `data/raw/manifest.jsonl` and outputs the sites that still have no forecast snapshot for the current
   slot (HH:05 UTC of the hour the run executes in, as before). It also says whether the daily archive retrieval is
   still due (from 07:00 UTC, once per UTC day). PostgreSQL and the Python dependencies start only if something is
   missing. Otherwise the run ends after a few seconds and commits nothing.
3. The run checks out the latest default branch, not the trigger commit, so a run queued behind another one (the
   `concurrency` group serialises them) sees that run's data.
4. The archive no longer depends on starting exactly at 07Z. It rides along with the first collecting run at or after
   07:00Z. A manual run triggers it only when the `archive` input is ticked.

**Verification.** `tests/test_ciplan.py` (8 tests): the second trigger in the same hour skips, a partial slot collects
only the missing sites, the previous hour does not count, archive files are not counted as forecasts, the archive is due
once per UTC day from 07Z, the real manifest format is read and a damaged line is tolerated, and GitHub outputs are
written. The full suite was re-run on local PostgreSQL 16.

**Consequences.** Each hour has three chances instead of one. Receipt times are still stored as received, and a slot
collected at :45 is labelled HH:05 as before, with its true receipt time. The existing duplicate `2205Z` files from
28 Nov stay in place, because the history is never rewritten. `rebuild` already counts them as duplicates. Actions
minutes: a skipped run is billed 1 minute, so the worst case is about 4 minutes per hour. If GitHub's monthly
free minutes for private repositories turn out to be too few, reduce the cron to `5,35`. If GitHub still drops too many runs, add
option A: an external hourly POST to
`https://api.github.com/repos/<owner>/<repo>/actions/workflows/collect.yml/dispatches` with body `{"ref":"main"}`
and a fine-grained token limited to this repository with *Actions: read and write*. The guard makes this safe to
combine with the schedule.

**Update 2026-12-01 (option A, local variant).** From 29 Nov 22:12Z to 1 Dec 19:10Z GitHub started the schedule only
4 times (about 4 of 45 hourly slots), so the three cron triggers were not enough. A Windows scheduled task on the
student's PC ("irrigation-advisor collect dispatch", hourly at :07) now calls `gh workflow run collect`. It only
*triggers* the Actions workflow; the data are still collected and committed by GitHub Actions, so there is still a
single writer of `manifest.jsonl` (option C stays rejected). The `ciplan` guard skips slots already stored. Limitation:
it fires only while the PC is on. The cloud variant (cron-job.org with a fine-grained token) remains the fallback.
