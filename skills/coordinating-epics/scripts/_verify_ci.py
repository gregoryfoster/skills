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
(gregoryfoster/skills#724).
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
  - the check runs on --sha, each tied to its workflow by check suite.
  - the check runs on the branch's tip, when that isn't --sha.
  - each active workflow's latest run on the branch, any event but a pull
    request's, from this repo, not a fork, with its jobs: a scheduled job
    failing there shows, whichever commit it ran on.

  A push of several commits: pass --base as the commit before the push, or a
  file changed earlier in it is missed, and so is a workflow it triggered.

output (JSON on stdout):
  rows: one per job, {target, workflow, job, sha, status, conclusion, url,
  event, branch, run_id, superseded, expected}. branch is the run's: only a push run
  on --branch counts for an expected job. superseded is true for a job of a
  run that a later run of the same workflow, event and branch replaced, such
  as an earlier nightly on an idle tip: shown, never judged. advisory is
  true for Dependabot's update job (dynamic/dependabot/dependabot-updates),
  whose failures say nothing about the child's CI: shown, never judged,
  and a warning names it when it failed or hasn't finished. target is
  "sha", "main" (the branch's tip) or "main-latest". conclusion stays null
  until status is "completed".
  expected is true, "conditional" or false for a "sha" row, and null for the
  others, which are read, not predicted.
  missing: each expected job with no check run on --sha, {workflow, job}.
  unmatched: expected jobs whose name is an expression this can't evaluate.
  skips: each run where a gate job succeeded and jobs whose `if:` reads its
    output (needs.<gate>.outputs.*), or that need such a job, were skipped:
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
    by an `if:` that reads no gate's output is conditional, as before.
  verdict, the first that holds (because names the jobs behind it):
    red         a completed job concluded failure, cancelled, timed_out,
                action_required, startup_failure or stale
    pending     a job isn't completed yet; re-run, or pass --wait
    incomplete  an expected job never ran, or a name couldn't be matched
    skipped-on-evidence
                a skip in skips has no evidence that holds: not a pass;
                read the proof the gate relied on by hand, or re-run the jobs
    green       every job completed, and none of those; because names each
                skip's evidence, and is empty when there was no such skip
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


def push_trigger(doc: dict):
    """The workflow's push trigger: None when it has none, {} when it is bare."""
    on = doc.get("on", doc.get(True))  # YAML 1.1 reads a bare `on` as True
    if isinstance(on, str):
        return {} if on == "push" else None
    if isinstance(on, list):
        return {} if "push" in on else None
    if isinstance(on, dict) and "push" in on:
        return on["push"] or {}
    return None


def push_runs(
    trigger: dict,
    branch: str,
    files: list[str] | None,
    warnings: list[str],
    wf: str,
    capped: bool = False,
):
    """True, False, or "conditional" when the files can't settle it."""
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
) -> list[dict]:
    """Each job the push should run: {workflow, job, prefix, whole, conditional}."""
    out = []
    if skip_ci:
        warnings.append(
            "the head commit asks to skip CI, so no push workflow is expected"
        )
        return out
    for path, doc in sorted(docs.items()):
        trigger = push_trigger(doc)
        if trigger is None:
            continue
        if path in (disabled or {}):  # it never runs (CR 2263)
            warnings.append(
                f"{path} is {disabled[path]} on GitHub, so its jobs aren't expected"
            )
            continue
        runs = push_runs(
            trigger if isinstance(trigger, dict) else {},
            branch,
            files,
            warnings,
            path,
            capped,
        )
        if runs is False:
            continue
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
                }
            )
    return out


def judge(
    expected: list[dict], rows: list[dict], branch: str
) -> tuple[list[dict], list[dict]]:
    """Mark each "sha" row's expected; return (missing, unmatched)."""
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
            and r["event"] == "push"
            and r["branch"] == branch
            and r["workflow"] == e["workflow"]
            and runs_as(r["job"] or "", e["prefix"], e["whole"])
        ]
        for r in hits:
            if r["expected"] is not True:
                r["expected"] = "conditional" if e["conditional"] else True
        if not hits and not e["conditional"]:
            missing.append({"workflow": e["workflow"], "job": e["job"]})
    return missing, unmatched


# ---------------------------------------------------------------- skips (#724)

# A job's `if:` reading another job's output: `needs.gate.outputs.x`, or the
# index form `needs['gate'].outputs.x`.
GATE_OUTPUT_RE = re.compile(
    r"""\bneeds\s*(?:\.\s*([A-Za-z_][\w-]*)|\[\s*['"]([^'"]+)['"]\s*\])\s*\.\s*outputs\b"""
)
# The step a tested-tree rule reads: `tested tree <tree sha>` (#537 step 11,
# archiver's scripts/ci_tested.sh).
TREE_STEP = "tested tree "
# Passing pull_request runs read, newest first, as archiver's rule reads them.
TREE_CANDIDATES = 3


def gates(doc: dict) -> tuple[dict[str, str], set[str]]:
    """Each job a gate job's output can skip, key to the gate's key, and the
    ones that read the output themselves. A job reads it when its own `if:`
    names needs.<gate>.outputs and <gate> is among its needs; a job needing
    such a job is skipped with it. GitHub's API returns no job's outputs, so
    the expression is what says a skip rests on one."""
    jobs = {
        str(k): v for k, v in (doc.get("jobs") or {}).items() if isinstance(v, dict)
    }
    gated: dict[str, str] = {}
    for key, job in jobs.items():
        needs = set(as_list(job.get("needs")))
        for dot, index in GATE_OUTPUT_RE.findall(str(job.get("if", ""))):
            if (dot or index) in needs:
                gated[key] = dot or index
                break
    readers = set(gated)
    grew = True
    while grew:
        grew = False
        for key, job in jobs.items():
            if key in gated:
                continue
            for need in as_list(job.get("needs")):
                if need in gated:
                    gated[key] = gated[need]
                    grew = True
                    break
    return gated, readers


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
    is read. One entry per run and gate, the first target that showed it."""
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
        doc = docs_for(members[0]["sha"]).get(wf)
        if not doc:
            continue
        gated, readers = gates(doc)
        names = display_names(doc)
        keyed = [(job_key(names, m["job"] or ""), m) for m in members]
        for gate in sorted(set(gated.values())):
            gate_rows = [m for k, m in keyed if k == gate]
            if not gate_rows or any(m["conclusion"] != "success" for m in gate_rows):
                continue  # a gate that failed is red; one that didn't run decided nothing
            skipped = [
                m
                for k, m in keyed
                if gated.get(k) == gate and m["conclusion"] == "skipped"
            ]
            if not skipped:
                continue
            ran = [
                m
                for k, m in keyed
                if k in readers and gated[k] == gate and m["conclusion"] != "skipped"
            ]
            out.append(
                {
                    "target": first["target"],
                    "workflow": wf,
                    "run_id": run_id,
                    "sha": first["sha"],
                    "event": first["event"],
                    "branch": first["branch"],
                    "gate": gate_rows[0]["job"],
                    "skipped": sorted({m["job"] for m in skipped}),
                    "ran": sorted({m["job"] for m in ran}),
                    "evidence": None,
                    "reasons": [],
                }
            )
    return out


def same_commit(skip: dict, rows: list[dict]) -> dict | None:
    """Each skipped job passed on the same commit in another run of the same
    workflow, such as a schedule's or a dispatch's: the job's own pass."""
    found = []
    for job in skip["skipped"]:
        hit = next(
            (
                r
                for r in rows
                if not r["superseded"]
                and r["sha"] == skip["sha"]
                and r["workflow"] == skip["workflow"]
                and r["run_id"] not in (None, skip["run_id"])
                and runs_as(r["job"] or "", job, True)
                and r["conclusion"] == "success"
            ),
            None,
        )
        if hit is None:
            skip["reasons"].append(
                f"{job} didn't pass on {skip['sha'][:12]} in another run of"
                f" {skip['workflow']}"
            )
            return None
        found.append(hit)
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
) -> tuple[str, list[str]]:
    """The verdict, and the jobs behind it, so a red from a managed run such
    as Dependabot's (event "dynamic") reads as that, not as the child's."""

    def name(r: dict) -> str:
        return f"{r['target']}: {r['workflow'] or '(no workflow)'} / {r['job']} ({r['event']})"

    rows = [r for r in rows if not r["superseded"] and not r["advisory"]]

    red = [f"{name(r)} {r['conclusion']}" for r in rows if r["conclusion"] in BAD]
    if red:
        return "red", red
    pending = [f"{name(r)} {r['status']}" for r in rows if r["status"] != "completed"]
    if pending:
        return "pending", pending
    if missing or unmatched:
        return "incomplete", [
            f"sha: {m['workflow']} / {m['job']} {why}"
            for ms, why in ((missing, "never ran"), (unmatched, "name not matched"))
            for m in ms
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


def read_once(
    a, report: dict, docs: dict, files: list[str] | None, skip_ci: bool
) -> None:
    warnings: list[str] = list(report["warnings_fixed"])
    listing = workflow_states(a.repo)
    expected = expect(
        docs,
        report["branch"],
        files,
        skip_ci,
        warnings,
        (report["changed_files"] or 0) >= FILTER_FILES,
        {
            str(wf.get("path")): str(wf.get("state"))
            for wf in listing
            if wf.get("state") != "active"
        },
    )
    rows = check_rows(a.repo, report["sha"], "sha")
    tip = gh_json(
        ["api", f"repos/{a.repo}/branches/{report['branch']}"],
        f"reading {report['branch']}'s tip",
    )
    report["main_sha"] = ((tip or {}).get("commit") or {}).get("sha")
    if report["main_sha"] and report["main_sha"] != report["sha"]:
        rows += check_rows(a.repo, report["main_sha"], "main")
    rows += latest_on_branch(a.repo, report["branch"], warnings, listing)
    missing, unmatched = judge(expected, rows, report["branch"])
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
        rows=rows,
        missing=missing,
        unmatched=unmatched,
        skips=skips,
        warnings=warnings,
    )
    report["verdict"], report["because"] = verdict(rows, missing, unmatched, skips)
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
    p.add_argument("--sha", required=True, help="the child's final commit")
    p.add_argument(
        "--base", help="the commit before the push (default: --sha's first parent)"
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
        files, listed = changed_files(a.repo, base, sha) if base else (None, None)
        docs = workflows_at(a.repo, sha, fixed)
        report = {
            "repo": a.repo,
            "sha": sha,
            "base": base,
            "branch": branch,
            "changed_files": listed,
            "warnings_fixed": fixed,
        }
        deadline = time.monotonic() + a.wait
        while True:
            read_once(a, report, docs, files, bool(SKIP_CI_RE.search(message)))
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
