#!/usr/bin/env python3
"""Report CI by job on a child's final SHA and on the tip of the default branch.

The engine behind verify-ci.sh; run that, not this. Python 3.9+ with PyYAML,
which the wrapper supplies. Read-only on GitHub.

Coordinators got CI verification wrong three ways (gregoryfoster/skills#394):
a workflow-level green read as a pass while a required job hadn't run;
`conclusion` read before `status` was `completed`; and a scheduled job failing
on the default branch unseen for about ten weeks. So this reads every job,
works out which jobs the push should have run from the workflows' own YAML,
reads `conclusion` only on a completed job, and reports each active
workflow's latest run on the branch, whatever its event. A job a gate job's
output skipped is no pass until the evidence the gate relied on is read
(gregoryfoster/skills#724). A merged pull request's head never had a push run
on the branch, so it is judged by its pull_request run, and the commit that
landed is named as the one to check next (gregoryfoster/skills#863).
"""

from __future__ import annotations

import argparse
import base64
import json
import re
import sys
import time
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _epic_edit import (  # noqa: E402
    REPO_FORM,
    Infra,
    Parser,
    Usage,
    add_token_flag,
    gh_cause,
    gh_json,
    indented,
    load_tokens,
    token_hint,
)

EXIT_OK, EXIT_USAGE, EXIT_INFRA = 0, 1, 2
MAX_PAGES = 20
# GitHub evaluates a path filter over the first 300 changed files only.
FILTER_FILES = 300
# A completed job whose conclusion means it didn't pass.
BAD = {
    "failure",
    "cancelled",
    "timed_out",
    "action_required",
    "startup_failure",
    "stale",
}
# Workflows reported but never judged: their runs say nothing about the
# child's CI. Dependabot's update job fails on the registry or the lockfile,
# and turned both live checks red with the child's CI green (the operator's
# decision on #394, 2026-11-15). Its dependency-graph job still counts.
ADVISORY = {"dynamic/dependabot/dependabot-updates": "Dependabot's update job"}
# Any of these in the head commit's message skips push workflows.
SKIP_CI_RE = re.compile(
    r"\[(?:skip ci|ci skip|no ci|skip actions|actions skip)\]", re.IGNORECASE
)

USAGE_EXTRA = """\
what it reads:
  - the workflows in .github/workflows at --sha, and the files changed from
    --base (default: --sha's first parent) to --sha. Each workflow not
    disabled on GitHub whose push trigger matches --branch, and whose paths /
    paths-ignore filter the changed files pass, is expected to run every job.
    A job with its own `if:`, or one that needs such a job, is "conditional":
    reported when it ran, never missing. A head commit carrying [skip ci] (or
    its kin) expects nothing.
  - the pull requests --sha belongs to, to know when it is one's head.
  - the check runs on --sha, each tied to its workflow by check suite.
  - the check runs on the branch's tip, when that isn't --sha.
  - each active workflow's latest run on the branch, any event but a pull
    request's, from this repo, not a fork, with its jobs: a scheduled job
    failing there shows, whichever commit it ran on.

  A push of several commits: pass --base as the commit before the push, or a
  file changed earlier in it is missed, and so is a workflow it triggered.

when --sha is a pull request's head (#863):
  - the head of a pull request merged into --branch, by a merge, a squash or a
    rebase: the push was of another commit, so no push run is owed here. The
    jobs its pull_request trigger should have run are judged by that run,
    with the pull request's whole diff (from its base) as the changed files.
    because then always names the commit that landed as the one to check next,
    on green too: this says nothing about the push run. A job only a push
    runs is in pull_request.push_only, never missing. When no job
    ran for the pull request, and its trigger or the push's runs some, the
    verdict is incomplete.
  - any other commit is read as the push, strictly: a pull request's head not
    merged into --branch, or one the branch was fast-forwarded to, or one with
    a push run on --branch. A missing job that ran for another event is then
    named with that event, its branch and its result, and stays missing.

output (JSON on stdout):
  rows: one per job, {target, workflow, job, sha, status, conclusion, url,
  event, branch, run_id, superseded, expected}. branch is the run's: only a push run
  on --branch counts for an expected job (on a merged pull request's head, its
  pull_request run). superseded is true for a job of a
  run that a later run of the same workflow, event and branch replaced, such
  as an earlier nightly on an idle tip: shown, never judged. advisory is
  true for Dependabot's update job (dynamic/dependabot/dependabot-updates),
  whose failures say nothing about the child's CI: shown, never judged,
  and a warning names it when it failed or hasn't finished. target is
  "sha", "main" (the branch's tip) or "main-latest". conclusion stays null
  until status is "completed".
  expected is true, "conditional" or false for a "sha" row, and null for the
  others, which are read, not predicted.
  missing: each expected job with no check run on --sha, {workflow, job}, and
  other_runs when it ran there for another event: {event, branch, run_id,
  result} each.
  pull_request: null, or the one --sha is the head of: {number, url,
  head_branch, base, judged_by, landed, push_only}. judged_by is the event
  whose run was judged: "pull_request", or "push" for the strict reading.
  landed is the commit to check next, null under "push".
  unmatched: expected jobs whose name is an expression this can't evaluate.
  skips: each run where a gate job succeeded and jobs were skipped whose
    `if:` reads its output negated (needs.<gate>.outputs.x != …, or !…), so
    that a set output skips them, as merge-check's `tested`; with the jobs
    needing them that have no `if:` of their own, and a local reusable
    workflow's jobs reading an input fed such an output:
    {target, workflow, run_id, sha, event, branch, gate, skipped, ran,
    evidence, reasons}. Such a skip says the work was proven elsewhere, so
    the proof is read, the cheapest first:
      same-commit  each skipped job passed on this commit in another run of
                   the workflow, such as a schedule's or a dispatch's
      tested-tree  the commit is a merge M, and a pull_request run of the
                   workflow from this repo, on M's second parent, concluded
                   success with every job passing but the gate, the skipped
                   jobs among them, and a step named `tested tree <tree>`
                   equal to M's tree (#537 step 11's rule)
    evidence is null when neither holds, and reasons say why. Jobs partly
    skipped and partly run behind one gate are never a pass. A job skipped
    by an `if:` that reads no gate's output, or reads one un-negated (a
    release job on release-please's `release_created`, a paths-filter's
    area), is conditional, as before.
  verdict, the first that holds (because names the jobs behind it):
    red         a completed job concluded failure, cancelled, timed_out,
                action_required, startup_failure or stale
    pending     a job isn't completed yet; re-run, or pass --wait
    incomplete  an expected job never ran, or ran only for another event, or
                a name couldn't be matched
    skipped-on-evidence
                a skip in skips has no evidence that holds: not a pass;
                read the proof the gate relied on by hand, or dispatch the
                workflow on the commit where that's safe, whose pass is
                same-commit evidence (a re-run applies the gate again)
    green       every job completed, and none of those; because names each
                skip's evidence and, on a merged pull request's head, the
                commit to check next. It is empty when there was neither
  changed_files: how many files GitHub's compare listed, 300 at most: at 300,
  a filtered workflow is "conditional", since GitHub filters on those only.
  warnings: what limited the reading, such as a filter over 300 files.

waiting:
  --wait SECONDS re-reads every --interval seconds (default 15) until no job is
  pending and none is missing, or the time is up. The default, 0, reads once.

exit codes (scan.sh's): 0 report written, whatever the verdict; 1 usage;
2 gh failed (its whole stderr shown, and on a 403 or 404 the token to try).
"""


# ---------------------------------------------------------------- filters


def glob_re(pattern: str) -> re.Pattern:
    """GitHub's filter glob as a regex over a whole path.

    `*` stays within a directory, `**` crosses them, and a `**/` matches zero
    directories too, so `**/x` matches a root `x` (auditing-ci-cost trap 6).
    `?` and `+` act on the character before them, as GitHub's cheat sheet
    says; `[...]` is a class. A pattern naming a directory matches nothing
    under it unless it ends in `/**`, as in GitHub.
    """
    out, i = [], 0
    while i < len(pattern):
        c = pattern[i]
        if pattern.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
            continue
        if pattern.startswith("**", i):
            out.append(".*")
            i += 2
            continue
        if c == "*":
            out.append("[^/]*")
        elif c in "?+" and out:
            out.append(c)
        elif c == "[":
            j = pattern.find("]", i + 1)
            if j == -1:
                out.append(re.escape(c))
            else:
                out.append(pattern[i : j + 1])
                i = j + 1
                continue
        else:
            out.append(re.escape(c))
        i += 1
    return re.compile("".join(out) + r"\Z")


def matches(patterns: list[str], path: str) -> bool:
    """Whether path matches the list, read in order: a `!` pattern unmatches."""
    hit = False
    for p in patterns:
        neg = p.startswith("!")
        if glob_re(p[1:] if neg else p).match(path):
            hit = not neg
    return hit


def as_list(value) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    return [str(v) for v in value]


def trigger_of(doc: dict, event: str):
    """The workflow's trigger for event: None when it has none, {} when bare."""
    on = doc.get("on", doc.get(True))  # YAML 1.1 reads a bare `on` as True
    if isinstance(on, str):
        return {} if on == event else None
    if isinstance(on, list):
        return {} if event in on else None
    if isinstance(on, dict) and event in on:
        return on[event] or {}
    return None


def runs_on_every_head(trigger: dict) -> bool:
    """Whether a pull_request trigger's `types` cover both ways a commit
    becomes a pull request's head. One that leaves either out, such as
    [labeled], may never have run on this one."""
    types = as_list(trigger.get("types"))
    return not types or {"opened", "synchronize"} <= set(types)


def trigger_runs(
    trigger: dict,
    branch: str,
    files: list[str] | None,
    warnings: list[str],
    wf: str,
    capped: bool = False,
):
    """True, False, or "conditional" when the files can't settle it. branch is
    the one pushed to, or a pull request's base."""
    branches = as_list(trigger.get("branches"))
    ignored = as_list(trigger.get("branches-ignore"))
    if branches and not matches(branches, branch):
        return False
    if ignored and matches(ignored, branch):
        return False
    tagged = any(trigger.get(k) is not None for k in ("tags", "tags-ignore"))
    if not branches and not ignored and tagged:
        return False  # tag filters only: a branch push doesn't trigger it
    paths = as_list(trigger.get("paths"))
    ignore = as_list(trigger.get("paths-ignore"))
    if not paths and not ignore:
        return True
    if files is None:
        warnings.append(
            f"{wf}: the commit has no parent, so the files a path filter reads"
            " are unknown"
        )
        return "conditional"
    if capped:  # GitHub's compare lists no more than these (CR 2262)
        warnings.append(
            f"{wf}: {FILTER_FILES} or more files changed, and GitHub filters on"
            f" the first {FILTER_FILES} only, so whether it ran can't be predicted"
        )
        return "conditional"
    if paths:
        return any(matches(paths, f) for f in files)
    return not all(matches(ignore, f) for f in files)


# ---------------------------------------------------------------- jobs


def display_names(doc: dict) -> dict[str, str]:
    """Each job's key to the name its check run carries."""
    out = {}
    for key, job in (doc.get("jobs") or {}).items():
        name = job.get("name") if isinstance(job, dict) else None
        out[str(key)] = str(name) if name is not None else str(key)
    return out


def conditional_jobs(doc: dict) -> set[str]:
    """Jobs with their own `if:`, and those needing one, transitively."""
    jobs = {
        str(k): v for k, v in (doc.get("jobs") or {}).items() if isinstance(v, dict)
    }
    cond = {k for k, v in jobs.items() if "if" in v}
    grew = True
    while grew:
        grew = False
        for k, v in jobs.items():
            if k not in cond and set(as_list(v.get("needs"))) & cond:
                cond.add(k)
                grew = True
    return cond


def name_prefix(name: str) -> str | None:
    """The literal part of a name to match by: all of it, or what precedes
    its first `${{`; None when that is empty."""
    head = name.split("${{", 1)[0].rstrip()
    return head or None


def runs_as(check_name: str, prefix: str, whole: bool) -> bool:
    """A check run's name for a job: the name, a matrix `name (…)`, or a
    reusable workflow's `name / job`. A name cut at an expression matches
    anything that starts with its literal part."""
    if not whole:
        return check_name.startswith(prefix)
    return check_name == prefix or check_name.startswith(
        (prefix + " (", prefix + " / ")
    )


# ---------------------------------------------------------------- reading


def pages(path: str, what: str, key: str | None = None):
    sep = "&" if "?" in path else "?"
    for page in range(1, MAX_PAGES + 1):
        data = gh_json(["api", f"{path}{sep}per_page=100&page={page}"], what)
        batch = ((data or {}).get(key) or []) if key else (data or [])
        yield from batch
        if len(batch) < 100:
            return
    # No option narrows these reads (CR 2261): an idle tip collects a suite
    # per scheduled run, and the reading stops rather than judge a part.
    raise Infra(
        f"{what}: more than {MAX_PAGES * 100} rows, more than this reads, so no"
        " verdict is given. Read that commit's jobs on GitHub by hand (#394)"
    )


def workflows_at(repo: str, sha: str, warnings: list[str]) -> dict[str, dict]:
    """Each workflow file at sha, path to its parsed YAML."""
    try:
        listing = gh_json(
            ["api", f"repos/{repo}/contents/.github/workflows?ref={sha}"],
            "listing the workflows",
        )
    except Infra as e:
        if "HTTP 404" in str(e):
            warnings.append(f"no .github/workflows at {sha[:12]}: nothing is expected")
            return {}
        raise
    out = {}
    for f in listing if isinstance(listing, list) else []:
        path = f.get("path", "")
        if f.get("type") != "file" or not path.endswith((".yml", ".yaml")):
            continue
        blob = gh_json(
            ["api", f"repos/{repo}/contents/{path}?ref={sha}"], f"reading {path}"
        )
        try:
            text = base64.b64decode(blob.get("content") or "").decode()
            doc = yaml.safe_load(text)
        except (ValueError, UnicodeDecodeError, yaml.YAMLError) as e:
            warnings.append(
                f"{path} unreadable as YAML, so its jobs aren't expected: {e}"
            )
            continue
        if isinstance(doc, dict):
            out[path] = doc
    return out


def changed_files(repo: str, base: str, sha: str) -> tuple[list[str], int]:
    """The paths the change touches, and how many files GitHub listed: a
    rename is one file, two paths."""
    files, listed = [], 0
    for f in pages(
        f"repos/{repo}/compare/{base}...{sha}", "reading the changed files", "files"
    ):
        listed += 1
        files.append(f.get("filename", ""))
        if f.get("previous_filename"):  # a rename touches both paths
            files.append(f["previous_filename"])
    return files, listed


def check_rows(repo: str, sha: str, target: str) -> list[dict]:
    """One row per check run on sha, tied to its workflow by check suite."""
    runs = {
        r.get("check_suite_id"): r
        for r in pages(
            f"repos/{repo}/actions/runs?head_sha={sha}",
            f"listing the workflow runs on {sha[:12]}",
            "workflow_runs",
        )
    }
    # Scheduled and issue_comment runs are created on the tip, so an idle
    # tip collects a suite per run: only the newest run of each workflow,
    # event and branch is read for the verdict (CR 2260).
    newest: dict[tuple, int] = {}
    for r in runs.values():
        k = (r.get("path"), r.get("event"), r.get("head_branch"))
        newest[k] = max(newest.get(k, 0), int(r.get("id") or 0))
    rows = []
    for c in pages(
        f"repos/{repo}/commits/{sha}/check-runs",
        f"listing the check runs on {sha[:12]}",
        "check_runs",
    ):
        run = runs.get((c.get("check_suite") or {}).get("id")) or {}
        rows.append(
            job_row(
                c,
                target,
                run.get("path"),
                run.get("event"),
                sha,
                run.get("head_branch"),
                run.get("id"),
            )
        )
        k = (run.get("path"), run.get("event"), run.get("head_branch"))
        rows[-1]["superseded"] = bool(run) and int(run.get("id") or 0) < newest[k]
    return rows


def job_row(
    c: dict,
    target: str,
    workflow: str | None,
    event: str | None,
    sha: str,
    branch: str | None = None,
    run_id: int | None = None,
) -> dict:
    status = c.get("status")
    return {
        "target": target,
        "workflow": workflow.split("@", 1)[0] if workflow else None,
        "job": c.get("name"),
        "sha": c.get("head_sha") or sha,
        "status": status,
        # Read only once it is completed: an in-progress run's conclusion
        # is null, or stale from an earlier attempt (#394).
        "conclusion": c.get("conclusion") if status == "completed" else None,
        "url": c.get("html_url"),
        "event": event,
        # The branch the run was for: a push run on another branch, at the
        # same SHA, doesn't stand for the branch's own (CR 2258).
        "branch": branch,
        # The workflow run the job belongs to: a gate job and the jobs its
        # output skipped are read together, by run (#724).
        "run_id": run_id,
        # A later run of the same workflow, event and branch replaced it:
        # shown, never judged (CR 2260).
        "superseded": False,
        # Shown, never judged (ADVISORY).
        "advisory": bool(workflow) and workflow.split("@", 1)[0] in ADVISORY,
        "expected": None,
    }


# Runs GitHub's branch= filter returns that aren't this repo's own: it
# matches head_branch, which a fork's pull request from its own `main` carries
# too, and a pull_request_target run is a stranger's PR run in this repo's
# context (CR 2259).
FOREIGN_EVENTS = {"pull_request", "pull_request_target"}
# Pages of a workflow's runs on the branch read for its latest own run.
LATEST_PAGES = 3


def own_latest(repo: str, wf: dict, branch: str) -> tuple[dict | None, bool]:
    """The workflow's newest run on branch that is this repo's own: not a
    fork's, and not a pull request's (CR 2259); and whether any run was
    passed over to look for it."""
    passed = False
    for page in range(1, LATEST_PAGES + 1):
        data = gh_json(
            [
                "api",
                f"repos/{repo}/actions/workflows/{wf['id']}/runs"
                f"?branch={branch}&per_page=100&page={page}",
            ],
            f"reading {wf.get('path')}'s latest run on {branch}",
        )
        batch = (data or {}).get("workflow_runs") or []
        for r in batch:
            head = str((r.get("head_repository") or {}).get("full_name") or "")
            if head.lower() == repo.lower() and r.get("event") not in FOREIGN_EVENTS:
                return r, passed
            passed = True
        if len(batch) < 100:
            return None, passed
    return None, passed


def workflow_states(repo: str) -> list[dict]:
    """GitHub's workflows, each with its state: active, or disabled."""
    return list(
        pages(f"repos/{repo}/actions/workflows", "listing the workflows", "workflows")
    )


def latest_on_branch(
    repo: str, branch: str, warnings: list[str], listing: list[dict]
) -> list[dict]:
    """Each active workflow's latest own run on branch, any event but a pull
    request's, with its jobs."""
    rows = []
    for wf in listing:
        if wf.get("state") != "active":
            continue
        latest, passed = own_latest(repo, wf, branch)
        if not latest:
            if passed:  # one never run on the branch has nothing to say
                warnings.append(
                    f"{wf.get('path')}: no run of its own on {branch} in its"
                    f" latest {LATEST_PAGES * 100}, only pull requests' or forks',"
                    " so none is read"
                )
            continue
        jobs = list(
            pages(
                f"repos/{repo}/actions/runs/{latest['id']}/jobs",
                f"listing the jobs of run {latest['id']}",
                "jobs",
            )
        )
        # A queued run has no jobs yet: the run stands for them, or its
        # pending state would read as nothing to report.
        for j in jobs or [dict(latest, name="(no jobs yet)")]:
            rows.append(
                job_row(
                    j,
                    "main-latest",
                    wf.get("path"),
                    latest.get("event"),
                    latest.get("head_sha"),
                    latest.get("head_branch"),
                    latest.get("id"),
                )
            )
    return rows


# ---------------------------------------------------------------- judging


def expect(
    docs: dict[str, dict],
    branch: str,
    files: list[str] | None,
    skip_ci: bool,
    warnings: list[str],
    capped: bool = False,
    disabled: dict[str, str] | None = None,
    event: str = "push",
) -> list[dict]:
    """Each job the event should run: {workflow, job, prefix, whole, conditional,
    triggered}. triggered says the workflow ran for certain, whatever the job's
    own `if:` decided: its run leaves a check run for each, skipped or not."""
    out = []
    if skip_ci:
        warnings.append(
            f"the head commit asks to skip CI, so no {event} workflow is expected"
        )
        return out
    for path, doc in sorted(docs.items()):
        trigger = trigger_of(doc, event)
        if trigger is None:
            continue
        if path in (disabled or {}):  # it never runs (CR 2263)
            warnings.append(
                f"{path} is {disabled[path]} on GitHub, so its jobs aren't expected"
            )
            continue
        trigger = trigger if isinstance(trigger, dict) else {}
        runs = trigger_runs(
            trigger,
            branch,
            files,
            warnings,
            path,
            capped,
        )
        if runs is False:
            continue
        triggered = runs is True
        if event == "pull_request" and not runs_on_every_head(trigger):
            triggered = False
            runs = "conditional"
        cond = conditional_jobs(doc)
        for key, name in display_names(doc).items():
            prefix = name_prefix(name)
            out.append(
                {
                    "workflow": path,
                    "job": name,
                    "prefix": prefix,
                    "whole": prefix == name,
                    "conditional": runs == "conditional" or key in cond,
                    "triggered": triggered,
                }
            )
    return out


def other_runs(e: dict, rows: list[dict]) -> list[dict]:
    """Where an expected job ran on --sha for an event that doesn't count:
    one entry per run, its legs' results together."""
    by_run: dict[tuple, list[str]] = {}
    for r in rows:
        if (
            r["target"] == "sha"
            and r["event"]
            and r["workflow"] == e["workflow"]
            and runs_as(r["job"] or "", e["prefix"], e["whole"])
        ):
            k = (r["event"], r["branch"], r["run_id"])
            by_run.setdefault(k, []).append(str(r["conclusion"] or r["status"]))
    return [
        {"event": ev, "branch": br, "run_id": rid, "result": ", ".join(sorted(set(v)))}
        for (ev, br, rid), v in by_run.items()
    ]


def judge(
    expected: list[dict], rows: list[dict], branch: str, event: str = "push"
) -> tuple[list[dict], list[dict]]:
    """Mark each "sha" row's expected; return (missing, unmatched). Only a run
    of event on branch counts: the push, or a merged pull request's head's
    own run, on its head branch (#863)."""
    missing, unmatched = [], []
    for row in rows:
        if row["target"] == "sha":
            row["expected"] = False
    rows = [r for r in rows if not r["superseded"]]
    for e in expected:
        if e["prefix"] is None:
            unmatched.append({"workflow": e["workflow"], "job": e["job"]})
            continue
        hits = [
            r
            for r in rows
            if r["target"] == "sha"
            and r["event"] == event
            and r["branch"] == branch
            and r["workflow"] == e["workflow"]
            and runs_as(r["job"] or "", e["prefix"], e["whole"])
        ]
        for r in hits:
            if r["expected"] is not True:
                r["expected"] = "conditional" if e["conditional"] else True
        if not hits and not e["conditional"]:
            gone = {"workflow": e["workflow"], "job": e["job"]}
            ran = other_runs(e, rows)
            missing.append(dict(gone, other_runs=ran) if ran else gone)
    return missing, unmatched


# ---------------------------------------------------------------- a PR's head (#863)


def head_pull(
    repo: str, sha: str, branch: str, warnings: list[str]
) -> tuple[dict | None, str | None]:
    """The pull request sha is the head of, as the report gives it, and its
    base commit; (None, None) when there is none.

    GitHub lists the pull request for the commit it landed as too, so the head
    is matched. merge_commit_sha is what landed for a merge, a squash or a
    rebase, but GitHub's own test merge until then: read only once merged. One
    merged into another branch, or landed as the head itself (a fast-forward),
    leaves the head to the strict reading."""
    try:
        listed = list(
            pages(
                f"repos/{repo}/commits/{sha}/pulls",
                f"listing the pull requests of {sha[:12]}",
            )
        )
    except Infra as e:
        # Reading CI needs no pull request permission, so a token without it
        # still gets the strict reading.
        if not re.search(r"\bHTTP 40[34]\b", str(e)):
            raise
        warnings.append(
            "this token can't list the commit's pull requests, so it is read as"
            " a push: on a merged pull request's head, its jobs read as missing"
        )
        return None, None
    heads = [p for p in listed if (p.get("head") or {}).get("sha") == sha]
    if not heads:
        return None, None

    def landed(p: dict) -> str | None:
        got = p.get("merge_commit_sha")
        merged_here = p.get("merged_at") and p["base"].get("ref") == branch
        return got if merged_here and got != sha else None

    # The one that landed here, else one aimed here, else any.
    p = max(heads, key=lambda p: (bool(landed(p)), p["base"].get("ref") == branch))
    return {
        "number": p.get("number"),
        "url": p.get("html_url"),
        "head_branch": p["head"].get("ref"),
        "base": p["base"].get("ref"),
        "judged_by": "pull_request" if landed(p) else "push",
        "landed": landed(p),
        "push_only": [],
        # Not reported: a fast-forward is merged here with nothing else landed.
        "merged_here": bool(p.get("merged_at")) and p["base"].get("ref") == branch,
    }, p["base"].get("sha")


def check_next(pull: dict) -> str:
    """The line that keeps a head's reading from standing for the push's. The
    number carries no #, which in another repo's comment links its own issue."""
    only = ", ".join(f"{j['workflow']} / {j['job']}" for j in pull["push_only"])
    return (
        f"next: check {pull['landed']}, which pull request {pull['number']}"
        f" landed on {pull['base']} as; this read the head's pull_request run,"
        " not the push's" + (f", which alone runs {only}" if only else "")
    )


# ---------------------------------------------------------------- skips (#724)

# A reference to a job's output, in each form GitHub's expressions take, any
# case (contexts are case-insensitive, CR 3167): `needs.gate.outputs.x`,
# `needs['gate'].outputs.x`, `needs.gate['outputs']['x']`.
_KEY = r"""(?:\.\s*([A-Za-z_][\w-]*)|\[\s*['"]([^'"]+)['"]\s*\])"""
GATE_OUTPUT_RE = re.compile(
    rf"""\bneeds\s*{_KEY}\s*(?:\.\s*outputs\b|\[\s*['"]outputs['"]\s*\])"""
    r"""\s*(?:\.\s*[A-Za-z_][\w-]*|\[\s*['"][^'"]*['"]\s*\])?""",
    re.IGNORECASE,
)
INPUT_RE = re.compile(rf"\binputs\s*{_KEY}", re.IGNORECASE)
# The step a tested-tree rule reads: `tested tree <tree sha>` (#537 step 11,
# archiver's scripts/ci_tested.sh).
TREE_STEP = "tested tree "
# Passing pull_request runs read, newest first, as archiver's rule reads them.
TREE_CANDIDATES = 3


def gate_refs(expr, needs: list[str]) -> list[tuple[str, bool]]:
    """Each job among needs whose output expr reads, and whether it reads it
    negated: `!= …`, `… !=` or `!…`, so that a set output skips the job."""
    by_lower = {n.lower(): n for n in needs}
    text, out = str(expr or ""), []
    for m in GATE_OUTPUT_RE.finditer(text):
        gate = by_lower.get((m.group(1) or m.group(2)).lower())
        if gate is None:
            continue
        before = text[: m.start()].rstrip().rstrip("(").rstrip()
        negated = before.endswith(("!", "!=")) or text[m.end() :].lstrip().startswith(
            "!="
        )
        out.append((gate, negated))
    return out


def gates(doc: dict, docs: dict | None = None) -> tuple[dict, set, dict]:
    """Which jobs a gate job's output skips when it says the work was proven
    elsewhere: (gated, readers, inner).

    A reader's own `if:` reads needs.<gate>.outputs negated, with <gate>
    among its needs: a set output skips it, as merge-check's `tested`
    (CR 3164). A job that runs when an output is set, such as a release
    job on release-please's `release_created` or a paths-filter's area, is
    skipped because it isn't needed: conditional, as before. gated adds the
    jobs needing a gated job that have no `if:` of their own, skipped with it
    (CR 3165). Each job maps to every gate it reads (CR 3166). inner is each
    local reusable workflow's caller whose `with:` passes a gate's output:
    caller key to (the called workflow, input name to gates) (CR 3168).
    GitHub's API returns no job's outputs, so the expression is what says a
    skip rests on one."""
    jobs = {
        str(k): v for k, v in (doc.get("jobs") or {}).items() if isinstance(v, dict)
    }
    readers: dict[str, set[str]] = {}
    for key, job in jobs.items():
        hit = {
            g for g, neg in gate_refs(job.get("if"), as_list(job.get("needs"))) if neg
        }
        if hit:
            readers[key] = hit
    gated = {k: set(v) for k, v in readers.items()}
    grew = True
    while grew:
        grew = False
        for key, job in jobs.items():
            if key in readers or "if" in job:
                continue  # its own `if:` decides its own skip
            got: set[str] = set()
            for need in as_list(job.get("needs")):
                got |= gated.get(need, set())
            if got - gated.get(key, set()):
                gated[key] = gated.get(key, set()) | got
                grew = True
    inner: dict[str, tuple[dict, dict[str, set[str]]]] = {}
    for key, job in jobs.items():
        uses = job.get("uses")
        if not isinstance(uses, str) or not uses.startswith("./"):
            continue
        fed: dict[str, set[str]] = {}
        for name, value in (job.get("with") or {}).items():
            got = {g for g, _ in gate_refs(value, as_list(job.get("needs")))}
            if got:
                fed[str(name).lower()] = got
        called = (docs or {}).get(uses[2:].split("@", 1)[0])
        if fed and isinstance(called, dict):
            inner[key] = (called, fed)
    return gated, set(readers), inner


def inner_gated(called: dict, fed: dict[str, set[str]]) -> dict[str, set[str]]:
    """The called workflow's jobs whose `if:` reads an input a gate fed, to
    those gates. Polarity isn't read through the input: the caller's value
    may already be negated."""
    out: dict[str, set[str]] = {}
    for key, job in (called.get("jobs") or {}).items():
        if not isinstance(job, dict):
            continue
        for m in INPUT_RE.finditer(str(job.get("if") or "")):
            got = fed.get((m.group(1) or m.group(2)).lower())
            if got:
                out.setdefault(str(key), set()).update(got)
    return out


def job_key(names: dict[str, str], check_name: str) -> str | None:
    """The workflow job a check run is, by its name, as judge() matches."""
    for key, name in names.items():
        prefix = name_prefix(name)
        if prefix is not None and runs_as(check_name, prefix, prefix == name):
            return key
    return None


def find_skips(rows: list[dict], docs_for) -> list[dict]:
    """Each run in which a gate job succeeded and jobs its output decides were
    skipped: the work was proven elsewhere, and isn't a pass until that proof
    is read. One entry per run and gate, the first target that showed it.

    A job is skipped when every check run of it is: a reusable workflow's
    caller that ran has inner check runs, `caller / job`, and an inner one
    skipped by its own `if:` doesn't make the caller skipped (CR 3168)."""
    runs: dict[tuple, list[dict]] = {}
    for r in rows:
        if r["superseded"] or r["advisory"] or not r["workflow"] or not r["run_id"]:
            continue
        runs.setdefault((r["workflow"], r["run_id"]), []).append(r)
    order = ("sha", "main", "main-latest")
    out = []
    for (wf, run_id), members in runs.items():
        # The tip's run is read as "main" and again as "main-latest": the
        # first target that showed it stands for it.
        first = min(members, key=lambda m: order.index(m["target"]))
        members = [m for m in members if m["target"] == first["target"]]
        if not any(m["conclusion"] == "skipped" for m in members):
            continue
        # The workflows at the run's own commit (CR 3171).
        docs = docs_for(members[0]["sha"])
        doc = docs.get(wf)
        if not doc:
            continue
        gated, readers, inner = gates(doc, docs)
        names = display_names(doc)
        by_key: dict[str, list[dict]] = {}
        for m in members:
            k = job_key(names, m["job"] or "")
            if k is not None:
                by_key.setdefault(k, []).append(m)

        def skipped_job(k: str) -> bool:
            rows_of = by_key.get(k) or []
            if isinstance((doc.get("jobs") or {}).get(k), dict) and doc["jobs"][k].get(
                "uses"
            ):
                # A caller has a check run of its own name only when it
                # didn't run: one that ran shows its inner jobs instead.
                rows_of = [m for m in rows_of if m["job"] == names[k]]
            return bool(rows_of) and all(m["conclusion"] == "skipped" for m in rows_of)

        every = set().union(
            *gated.values(), *(g for _, fed in inner.values() for g in fed.values())
        )
        for gate in sorted(every):
            gate_rows = by_key.get(gate, [])
            if not gate_rows or any(m["conclusion"] != "success" for m in gate_rows):
                continue  # a gate that failed is red; one that didn't run decided nothing
            skipped = {
                m["job"]
                for k, gs in gated.items()
                if gate in gs and skipped_job(k)
                for m in by_key[k]
            }
            for caller, (called, fed) in inner.items():
                if skipped_job(caller) or not by_key.get(caller):
                    continue  # a skipped caller is judged as a job, above
                inner_names = display_names(called)
                for ik, gs in inner_gated(called, fed).items():
                    if gate not in gs:
                        continue
                    whole = f"{names[caller]} / {inner_names.get(ik, ik)}"
                    hits = [m for m in by_key[caller] if runs_as(m["job"], whole, True)]
                    if hits and all(m["conclusion"] == "skipped" for m in hits):
                        skipped |= {m["job"] for m in hits}
            if not skipped:
                continue
            ran = {
                names[k]
                for k in readers
                if gate in gated[k] and by_key.get(k) and not skipped_job(k)
            }
            out.append(
                {
                    "target": first["target"],
                    "workflow": wf,
                    "run_id": run_id,
                    "sha": first["sha"],
                    "event": first["event"],
                    "branch": first["branch"],
                    "gate": gate_rows[0]["job"],
                    "skipped": sorted(skipped),
                    "ran": sorted(ran),
                    "evidence": None,
                    "reasons": [],
                }
            )
    return out


def same_commit(skip: dict, rows: list[dict]) -> dict | None:
    """Each skipped job passed on the same commit in another run of the same
    workflow, such as a schedule's or a dispatch's: the job's own pass, every
    leg of it in that run (CR 3169). A pull request's run isn't read here:
    it may be a fork's, or pull_request_target's."""
    found = []
    for job in skip["skipped"]:
        legs: dict[int, list[dict]] = {}
        for r in rows:
            if (
                not r["superseded"]
                and r["sha"] == skip["sha"]
                and r["workflow"] == skip["workflow"]
                and r["run_id"] not in (None, skip["run_id"])
                and r["event"] not in FOREIGN_EVENTS
                and runs_as(r["job"] or "", job, True)
            ):
                legs.setdefault(r["run_id"], []).append(r)
        passing = [
            rs for rs in legs.values() if all(r["conclusion"] == "success" for r in rs)
        ]
        if not passing:
            skip["reasons"].append(
                f"{job} didn't pass on {skip['sha'][:12]} in another run of"
                f" {skip['workflow']}"
            )
            return None
        found.append(passing[0][0])
    return {
        "kind": "same-commit",
        "runs": sorted({r["run_id"] for r in found}),
        "url": found[0]["url"],
        "event": found[0]["event"],
    }


def tested_tree(repo: str, skip: dict, commit_of) -> dict | None:
    """#537 step 11's rule, as archiver's scripts/ci_tested.sh states it: the
    commit M is a merge, and a pull_request run of the same workflow, from
    this repo, on M's second parent, concluded success with every job passing
    but the gate (skipped there), the skipped jobs among them, and a job's
    step named `tested tree <tree>` equal to M's tree. A PR run re-run to red
    since the merge no longer counts: its conclusion is the latest attempt's."""
    commit = commit_of(skip["sha"])
    parents = [p.get("sha") for p in commit.get("parents") or []]
    tree = ((commit.get("commit") or {}).get("tree") or {}).get("sha")
    if len(parents) != 2 or not tree:
        skip["reasons"].append(
            f"{skip['sha'][:12]} isn't a merge, so no pull request's run tested it"
        )
        return None
    head = parents[1]
    candidates = sorted(
        (
            r
            for r in pages(
                f"repos/{repo}/actions/runs?head_sha={head}&event=pull_request",
                f"listing the pull request runs on {head[:12]}",
                "workflow_runs",
            )
            if r.get("event") == "pull_request"
            and r.get("head_sha") == head
            and str(r.get("path") or "").split("@", 1)[0] == skip["workflow"]
            and str((r.get("head_repository") or {}).get("full_name") or "").lower()
            == repo.lower()
            and r.get("status") == "completed"
            and r.get("conclusion") == "success"
        ),
        key=lambda r: int(r.get("id") or 0),
        reverse=True,
    )[:TREE_CANDIDATES]
    if not candidates:
        skip["reasons"].append(
            f"no passing pull_request run of {skip['workflow']} from {repo} on"
            f" {head[:12]}, the head {skip['sha'][:12]} merged"
        )
        return None
    for run in candidates:
        jobs = list(
            pages(
                f"repos/{repo}/actions/runs/{run['id']}/jobs",
                f"listing the jobs of run {run['id']}",
                "jobs",
            )
        )
        why = tree_verdict(jobs, skip, tree)
        if why is None:
            return {
                "kind": "tested-tree",
                "runs": [run["id"]],
                "url": run.get("html_url"),
                "event": "pull_request",
                "tree": tree,
            }
        skip["reasons"].append(f"pull_request run {run['id']}: {why}")
    return None


def tree_verdict(jobs: list[dict], skip: dict, tree: str) -> str | None:
    """Why a pull_request run's jobs aren't the evidence, or None when they are."""
    bad = [
        f"{j.get('name')} ({j.get('conclusion') or j.get('status')})"
        for j in jobs
        if j.get("conclusion")
        not in (
            ("success", "skipped") if j.get("name") == skip["gate"] else ("success",)
        )
    ]
    if bad:
        return "jobs " + ", ".join(bad)
    names = [str(j.get("name") or "") for j in jobs]
    absent = [s for s in skip["skipped"] if not any(runs_as(n, s, True) for n in names)]
    if absent:
        return "no " + ", ".join(absent) + " in the run"
    stated = [
        str(s.get("name"))[len(TREE_STEP) :].strip()
        for j in jobs
        for s in j.get("steps") or []
        if str(s.get("name") or "").startswith(TREE_STEP)
    ]
    if not stated:
        return f"no job states a tested tree (a step named '{TREE_STEP}<sha>')"
    if tree not in stated:
        return f"tested tree {stated[0][:12]}, not {tree[:12]}"
    return None


def read_evidence(repo: str, skips: list[dict], rows: list[dict], commit_of) -> None:
    """Fill each skip's evidence, the cheapest first, or its reasons."""
    for skip in skips:
        if skip["ran"]:
            skip["reasons"].append(
                f"behind the same gate, {', '.join(skip['ran'])} ran and"
                f" {', '.join(skip['skipped'])} skipped: never a pass (#724)"
            )
            continue
        skip["evidence"] = same_commit(skip, rows) or tested_tree(repo, skip, commit_of)
        if skip["evidence"]:
            skip["reasons"] = []


def verdict(
    rows: list[dict],
    missing: list[dict],
    unmatched: list[dict],
    skips: list[dict] | None = None,
    branch: str = "",
    pull: dict | None = None,
) -> tuple[str, list[str]]:
    """The verdict, and the jobs behind it, so a red from a managed run such
    as Dependabot's (event "dynamic") reads as that, not as the child's."""
    event = pull["judged_by"] if pull else "push"
    owed_on = pull["head_branch"] if pull and event == "pull_request" else branch

    def name(r: dict) -> str:
        return f"{r['target']}: {r['workflow'] or '(no workflow)'} / {r['job']} ({r['event']})"

    rows = [r for r in rows if not r["superseded"] and not r["advisory"]]

    red = [f"{name(r)} {r['conclusion']}" for r in rows if r["conclusion"] in BAD]
    if red:
        return "red", red
    pending = [f"{name(r)} {r['status']}" for r in rows if r["status"] != "completed"]
    if pending:
        return "pending", pending

    def why(m: dict) -> str:
        if not m.get("other_runs"):
            return "never ran"
        ran = "; ".join(
            f"its {o['event']} run on {o['branch']}: {o['result']}"
            for o in m["other_runs"]
        )
        return f"has no {event} run on {owed_on}, only {ran}"

    if missing or unmatched:
        because = [f"sha: {m['workflow']} / {m['job']} {why(m)}" for m in missing]
        because += [
            f"sha: {m['workflow']} / {m['job']} name not matched" for m in unmatched
        ]
        if pull and event == "push" and not pull["merged_here"]:
            because.append(
                f"the commit is the head of pull request {pull['number']}, which"
                f" isn't merged into {branch}"
            )
        return "incomplete", because
    if (
        pull
        and (pull["push_only"] or pull.get("owed"))
        and not any(r["target"] == "sha" and r["expected"] for r in rows)
    ):
        return "incomplete", [
            f"sha: no job ran for pull request {pull['number']}, and its trigger"
            " or the push's runs some, so nothing was judged"
        ]

    def skip_name(s: dict) -> str:
        return (
            f"{s['target']}: {s['workflow']} / {', '.join(s['skipped'])} skipped"
            f" by {s['gate']}'s output ({s['event']})"
        )

    skips = skips or []
    unproven = [s for s in skips if s["evidence"] is None]
    if unproven:
        return "skipped-on-evidence", [
            f"{skip_name(s)}: no evidence holds: {'; '.join(s['reasons'])}"
            for s in unproven
        ]
    return "green", [
        f"{skip_name(s)}: proven by {s['evidence']['event']} run"
        f" {', '.join(str(i) for i in s['evidence']['runs'])}"
        + (
            f", tested tree {s['evidence']['tree'][:12]}"
            if s["evidence"].get("tree")
            else ", the same jobs passing on this commit"
        )
        + f" ({s['evidence']['url']})"
        for s in skips
    ]


# ---------------------------------------------------------------- main


def read_once(a, report: dict, docs: dict, spans: dict, skip_ci: bool) -> None:
    warnings: list[str] = list(report["warnings_fixed"])
    listing = workflow_states(a.repo)
    rows = check_rows(a.repo, report["sha"], "sha")
    pull = dict(report["head_of"]) if report["head_of"] else None
    if pull and any(
        r["event"] == "push" and r["branch"] == report["branch"] for r in rows
    ):  # the branch was pushed to this commit itself, whatever the PR says
        pull.update(judged_by="push", landed=None)
    event = pull["judged_by"] if pull else "push"
    base, files, listed = spans[event]

    def owed(event: str, warnings: list[str]) -> list[dict]:
        return expect(
            docs,
            report["branch"],
            files,
            skip_ci,
            warnings,
            (listed or 0) >= FILTER_FILES,
            {
                str(wf.get("path")): str(wf.get("state"))
                for wf in listing
                if wf.get("state") != "active"
            },
            event,
        )

    expected = owed(event, warnings)
    if pull and event == "pull_request":
        here = {e["workflow"] for e in expected}
        pull["owed"] = any(e["triggered"] for e in expected)
        pull["push_only"] = [
            {"workflow": e["workflow"], "job": e["job"]}
            for e in owed("push", [])  # its warnings are the first read's again
            if e["workflow"] not in here and not e["conditional"]
        ]
    tip = gh_json(
        ["api", f"repos/{a.repo}/branches/{report['branch']}"],
        f"reading {report['branch']}'s tip",
    )
    report["main_sha"] = ((tip or {}).get("commit") or {}).get("sha")
    if report["main_sha"] and report["main_sha"] != report["sha"]:
        rows += check_rows(a.repo, report["main_sha"], "main")
    rows += latest_on_branch(a.repo, report["branch"], warnings, listing)
    missing, unmatched = judge(
        expected,
        rows,
        pull["head_branch"] if pull and event == "pull_request" else report["branch"],
        event,
    )
    docs_at = {report["sha"]: docs}

    def docs_for(sha: str) -> dict:
        # A tip's run reads its own commit's workflows, fetched only for a skip.
        if sha not in docs_at:
            docs_at[sha] = workflows_at(a.repo, sha, warnings)
        return docs_at[sha]

    commits: dict[str, dict] = {}

    def commit_of(sha: str) -> dict:
        if sha not in commits:
            commits[sha] = gh_json(
                ["api", f"repos/{a.repo}/commits/{sha}"], f"reading {sha[:12]}"
            )
        return commits[sha]

    skips = find_skips(rows, docs_for)
    read_evidence(a.repo, skips, rows, commit_of)
    report.update(
        base=base,
        changed_files=listed,
        pull_request=pull
        and {k: v for k, v in pull.items() if k not in ("merged_here", "owed")},
        rows=rows,
        missing=missing,
        unmatched=unmatched,
        skips=skips,
        warnings=warnings,
    )
    report["verdict"], report["because"] = verdict(
        rows, missing, unmatched, skips, report["branch"], pull
    )
    if pull and event == "pull_request":
        report["because"].append(check_next(pull))
    for r in rows:
        if r["advisory"] and not r["superseded"]:
            state = r["conclusion"] if r["status"] == "completed" else r["status"]
            if state in BAD or r["status"] != "completed":
                warnings.append(
                    f"{r['workflow']}: {ADVISORY[r['workflow']]} {state} on"
                    f" {r['target']}, shown in rows, not judged"
                )


def run(argv: list[str]) -> int:
    p = Parser(
        prog="verify-ci.sh",
        description="Report CI by job on a final SHA and on the default branch's tip (read-only).",
        epilog=USAGE_EXTRA,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("--repo", required=True, help="owner/repo the commit is in")
    p.add_argument(
        "--sha",
        required=True,
        help="the child's final commit: what was pushed to --branch, or the head"
        " of a pull request merged into it",
    )
    p.add_argument(
        "--base",
        help="the commit before the push (default: --sha's first parent, or the"
        " pull request's base on a merged one's head)",
    )
    p.add_argument("--branch", help="the branch pushed to (default: GitHub's default)")
    p.add_argument(
        "--wait",
        type=int,
        default=0,
        metavar="SECONDS",
        help="re-read until nothing is pending or missing, up to this long (default 0: one read)",
    )
    p.add_argument(
        "--interval",
        type=int,
        default=15,
        metavar="SECONDS",
        help="seconds between reads with --wait (default 15)",
    )
    add_token_flag(p)
    a = p.parse_args(argv)
    if not re.fullmatch(REPO_FORM, a.repo):
        p.error("--repo must be owner/repo")
    for name in ("sha", "base"):
        v = getattr(a, name)
        if v is not None and not re.fullmatch(r"[0-9a-fA-F]{7,40}", v):
            p.error(f"--{name} must be a commit SHA")
    if a.wait < 0 or a.interval < 1:
        p.error("--wait must be 0 or more, and --interval 1 or more")
    try:
        load_tokens(a.token_for)
    except Usage as e:
        p.error(str(e))
    try:
        commit = gh_json(
            ["api", f"repos/{a.repo}/commits/{a.sha}"], "reading the commit"
        )
        sha = commit.get("sha") or a.sha
        parents = commit.get("parents") or []
        base = a.base or (parents[0].get("sha") if parents else None)
        message = (commit.get("commit") or {}).get("message") or ""
        branch = a.branch or gh_json(
            ["api", f"repos/{a.repo}"], "reading the default branch"
        ).get("default_branch")
        fixed: list[str] = []

        def span(start: str | None) -> tuple:
            return (
                start,
                *(changed_files(a.repo, start, sha) if start else (None, None)),
            )

        head_of, pull_base = head_pull(a.repo, sha, branch, fixed)
        spans = {"push": span(base)}
        if head_of and head_of["judged_by"] == "pull_request":
            spans["pull_request"] = (
                spans["push"]
                if a.base or pull_base in (None, base)
                else span(pull_base)
            )
        docs = workflows_at(a.repo, sha, fixed)
        report = {
            "repo": a.repo,
            "sha": sha,
            "base": base,
            "branch": branch,
            "changed_files": None,
            "head_of": head_of,
            "warnings_fixed": fixed,
        }
        deadline = time.monotonic() + a.wait
        while True:
            read_once(a, report, docs, spans, bool(SKIP_CI_RE.search(message)))
            left = deadline - time.monotonic()
            # An unmatched name stays unmatched: only a pending job or a
            # missing one, whose run may not exist yet, can change.
            waiting = report["verdict"] == "pending" or (
                report["verdict"] == "incomplete" and report["missing"]
            )
            if not waiting or left <= 0:
                break
            time.sleep(min(a.interval, left))
        if waiting and a.wait:
            report["warnings"].append(
                f"still {report['verdict']} after --wait {a.wait}"
            )
        report.pop("warnings_fixed")
        report.pop("head_of")
        print(json.dumps(report, indent=2))
        return EXIT_OK
    except Infra as e:
        if e.code is None:  # not gh's own exit: the message is the cause
            print(f"ERROR {indented(str(e))}", file=sys.stderr)
        else:
            what = str(e).split("\n", 1)[0].split(": gh ", 1)[0]
            print(f"ERROR {what}:", file=sys.stderr)
            print(f"  gh's error: {indented(gh_cause(e))}", file=sys.stderr)
        if re.search(r"\bHTTP 40[34]\b", gh_cause(e)):
            hint = token_hint(a.repo)
            print(f"  {hint or f'check which token reaches {a.repo}'}", file=sys.stderr)
        return EXIT_INFRA


if __name__ == "__main__":
    sys.exit(run(sys.argv[1:]))
