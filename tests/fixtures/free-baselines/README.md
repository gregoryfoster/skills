# Free baselines for #446 and #445

Two labelled sets and the plain matches scored on them, so neither issue is
re-measured from nothing. No model was asked anything, so there is no cache and
`scripts/typesafe-eval.py` doesn't replay them:
`tests/structural/test_free_baselines.py` does. The source repos are public, all ten
checked at commit time (2026-12-27).

`baselines.py` holds the code for both. `--help` lists what each command needs.

## #446: claims in an issue body that went stale before the work began

| File | Holds |
|---|---|
| `windows.tsv` | one row per issue: when its body was read, and the commits between filing and the start of its own work |
| `pairs.tsv` | 82 sentences a merged commit made false. `kind` is `line` (only a line number moved) or `fact` |
| `claims.jsonl` | every checkable sentence in those bodies, by hash, with the five matches as `flags` (path, name, either, both, gone) and its BM25 rank |

`shown` on a `fact` says whether the best-matching hunks (BM25's first five,
and the first three holding a cited name) show that the claim is false, read by
hand. On a `line` it says whether following the line through git finds it moved.

Result: the best match short of flagging most claims catches 42 of 62 facts
(68%, against a bar of 70% fixed first), at a median of 5 false alarms an issue.
The hunks show the break for 33 of 62, or 36 with the doubtful ones. Most of the
rest are counts and sizes, which a diff doesn't state and a command does.

**A window must end before the issue's own first commit.** The first scoring ran
to the report's date instead, counted matches on the issue's own fix, and read
50 of 69.

Limits: one labeller. The pairs come from comments that reported them, so a
stale claim nobody reported counts here as a false alarm.

## #445: present-tense claims about another repo

`cross-repo.tsv` holds 18 sentences later rewritten because they stated another
repo's present, with the commit that rewrote each. The text of six is left out,
because it describes a private repo; their two scores are recorded. Two regexes were scored on
them, and on the last 200 commits at `066a15da` that add Markdown prose:

| Regex | Finds | Flags a commit |
|---|---|---|
| a cohort repo or the cohort, no date | 15 of 18 | 1.78 |
| the same, with a present-tense verb | 13 of 18 | 1.09 |

Process logs are left out of the flags: with them, 1.82 and 1.11. Of 40 flags
read by hand, about 6 were real undated claims.

Limits: the sentences were mined by repo name, so a claim that names no repo is
missing and recall reads high.
