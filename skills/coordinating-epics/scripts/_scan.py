#!/usr/bin/env python3
"""Report what changed around an epic since the last check-in, by three cursors.

The engine behind scan.sh; run that, not this. Stdlib only, Python 3.9+.
Read-only: it writes nothing to GitHub, and only `git fetch` touches the
local checkout (skip it with --no-fetch).

Each run that used one cursor alone missed something (gregoryfoster/skills#348):

- **number watermark:** issues and PRs numbered above the last one seen,
  including follow-ups that never mention the epic (archiver#300 finding 10);
- **updated since:** anything updated since the last check-in, with the new or
  edited comments on the epic's own items and on the epic itself. This catches
  a reply on a closed child, a gate flipped in another thread, or a sibling
  coordinator's note on the epic (seventh run 152, watcher F13, CR 289);
- **commit range:** every commit from the last verified SHA to the tip, with
  or without an issue number, attributed (broker#80 128, watcher F39).

Plus every cross-repo ref the epic body links, with its state and last
activity (processor#24 F86/F133). One quoted only in code isn't read (#415).
And the repo's open Dependabot alerts, which no cursor shows: a count and the
packages, or why they weren't read, never a 0 that wasn't read (#690).
"""

from __future__ import annotations

import argparse
import datetime as dt
import email.utils
import json
import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _epic_edit import (  # noqa: E402
    FIELD_RE,
    GH_ISSUE_URL_RE,
    LOG_MARK_RE,
    OWNER_REPO,
    RECORD_MARK_RE,
    REF_RE,
    Infra,
    Parser,
    Usage,
    add_token_flag,
    box_state,
    fenced,
    gh,
    gh_cause,
    gh_graphql,
    gh_json,
    key,
    line_ref,
    line_subjects,
    load_tokens,
    normalize,
    per_repo_cursor,
    ref_text,
    refs_in,
    scrub,
    token_hint,
)

EXIT_OK, EXIT_USAGE, EXIT_INFRA = 0, 1, 2
MAX_PAGES = 20
# The updated-since window opens this far before since. GitHub's listing left
# out an issue updated 14 minutes before the scan (#407): twice that, rounded.
OVERLAP = dt.timedelta(minutes=30)
# Aliases per GraphQL query in the cross-check of the epic's own items.
GRAPHQL_BATCH = 100
TS_RE = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d(?::\d\d)?(?:Z|[+-]\d\d:\d\d)")
SHA_RE = re.compile(r"\b[0-9a-f]{7,40}\b")


def parse_ts(value: str) -> dt.datetime:
    """An ISO time with a zone, as an aware datetime. A naive time is refused."""
    d = dt.datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    if d.tzinfo is None:
        raise ValueError(f"{value!r} has no time zone; add Z or an offset")
    return d


def utc_z(value: str) -> str:
    """`…Z` in UTC. A `+02:00` offset would reach GitHub's query as a space (CR 256)."""
    return parse_ts(value).astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def fetch_epic(host: str, epic: int, warnings: list[str]) -> tuple[str, str]:
    """(body, now): now is GitHub's own clock, from the response's Date header.

    It becomes {checked} and the next window's since, which GitHub compares
    with its own updated_at. A local clock running ahead would open a gap
    between two windows that neither scan sees (CR 301).
    """
    out = gh(["api", "-i", f"repos/{host}/issues/{epic}"], "fetching the epic")
    parts = re.split(r"\r?\n\r?\n", out, maxsplit=1)
    head, body = (parts[0], parts[1]) if len(parts) == 2 else ("", out)
    try:
        data = json.loads(body)
    except json.JSONDecodeError:
        raise Infra(
            f"fetching the epic: gh returned non-JSON: {body[:200]!r}"
        ) from None
    for ln in head.splitlines():
        if ln.lower().startswith("date:"):
            try:
                when = email.utils.parsedate_to_datetime(ln[5:].strip())
                return data.get("body") or "", when.astimezone(
                    dt.timezone.utc
                ).strftime("%Y-%m-%dT%H:%M:%SZ")
            except (TypeError, ValueError):
                break
    warnings.append("GitHub sent no usable Date header: 'now' is this machine's clock")
    return data.get("body") or "", dt.datetime.now(dt.timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )


def header_fields(lines: list[str]) -> dict[str, str]:
    """The first unindented "**Field:**" line of each field, outside fences.

    Top-level only, as epic-edit.sh's header op reads: an indented one is a
    checklist item's sub-note, not the header's (#528).
    """
    fence = fenced(lines)
    out = {}
    for i, ln in enumerate(lines):
        m = FIELD_RE.match(ln)
        if m and not fence[i] and not ln[:1].isspace():
            out.setdefault(m.group("field").strip().lower(), m.group("value").strip())
    return out


def cursors_from_body(lines: list[str], warnings: list[str]) -> dict:
    f = header_fields(lines)
    out: dict = {"since": None, "watermark": None, "from_sha": None}
    checked = f.get("last check-in", "")
    if m := TS_RE.search(checked):
        try:
            out["since"] = utc_z(m.group(0))
        except ValueError as e:  # the right shape, not a real time (CR 267)
            warnings.append(f"Last check-in {m.group(0)!r} is not a valid time: {e}")
    elif checked:
        warnings.append(f"Last check-in {checked!r} holds no ISO time with a zone")
    if m := re.search(r"#(\d+)", f.get("last issue seen", "")):
        out["watermark"] = int(m.group(1))
    if m := SHA_RE.search(f.get("last verified sha", "")):
        out["from_sha"] = m.group(0)
    return out


def also_watermark(lines: list[str], repo: str, warnings: list[str]) -> int | None:
    """The "Last issue seen (owner/repo)" cursor, owner case folded (#400).

    Its value is owner/repo#N, or a bare #N. One naming another repo is no
    cursor: GitHub links it to that repo's issue, so it's a warning.
    """
    for field, value in header_fields(lines).items():
        if per_repo_cursor(field) != repo.lower():
            continue
        m = re.search(r"(?:(?P<repo>" + OWNER_REPO + r"))?#(?P<num>[0-9]+)", value)
        if not m:
            return None
        if m.group("repo") and m.group("repo").lower() != repo.lower():
            warnings.append(
                f"{repo}: its Last issue seen holds {m.group(0)}, another repo's"
                " ref, so it is not used as a cursor; write"
                f" {repo}#N (or {{last_seen:{repo}}})"
            )
            return None
        return int(m.group("num"))
    return None


def item_keys(lines: list[str], host: str) -> set[str]:
    fence = fenced(lines)
    out = set()
    for i, ln in enumerate(lines):
        lr = line_ref(ln, host)
        if lr and not fence[i]:
            out.add(lr[1])
    return out


CAPPED: list[str] = []  # what stopped at MAX_PAGES this run: report["capped"]


def pages(path: str, what: str, stop=None, capped: list[str] | None = None):
    sep = "&" if "?" in path else "?"
    for page in range(1, MAX_PAGES + 1):
        batch = gh_json(["api", f"{path}{sep}per_page=100&page={page}"], what)
        if not batch:
            return
        yield from batch
        if len(batch) < 100 or (stop and stop(batch[-1])):
            return
    # A cap reached in silence reads as a complete answer (CR 259).
    (CAPPED if capped is None else capped).append(what)


def overlapped(since: str) -> str:
    """since, moved back by OVERLAP: where a listing's window opens (#407)."""
    return (parse_ts(since) - OVERLAP).strftime("%Y-%m-%dT%H:%M:%SZ")


def in_overlap(updated_at: str | None, since: str) -> bool:
    """Updated before since: the last scan's window held it, unless a listing
    left it out then."""
    return bool(updated_at) and parse_ts(updated_at) < parse_ts(since)


def marker(body: str | None, epic: str) -> str | None:
    """ "log" or "record" when the comment's first line is the coordinator's
    own marker (#654), else None. By the line, never the author: every thread
    writes as one account. A record names its epic, as owner/repo#N: one
    naming another epic is a sibling coordinator's, news here (CR 2209)."""
    first = next((ln.strip() for ln in (body or "").splitlines() if ln.strip()), "")
    if LOG_MARK_RE.match(first):
        return "log"
    m = RECORD_MARK_RE.match(first)
    if m and re.fullmatch(OWNER_REPO + r"#[0-9]+", m.group("ref").strip()):
        repo, num = m.group("ref").strip().rsplit("#", 1)
        if key(repo, num, "") == epic:
            return "record"
    return None


def new_comments(
    host: str,
    num: int,
    since: str,
    what: str,
    drop: str | None = None,
    epic: int | None = None,
    epic_key: str | None = None,
    capped: list[str] | None = None,
) -> tuple[list[dict], list[dict]]:
    """Comments updated since, read from the overlapped window (#407), and
    apart, the ones whose marker is drop (#654). The body is read for the
    marker only; no row carries it. A record is dropped only when it names
    epic (CR 2209). epic_key names it for another repo's issue, which host
    would key wrong (#400)."""
    path = f"repos/{host}/issues/{num}/comments?since={overlapped(since)}"
    kept, dropped = [], []
    epic_key = epic_key or key(None, epic or num, host)
    for c in pages(path, what, capped=capped):
        row = {
            "id": c["id"],
            "author": (c.get("user") or {}).get("login"),
            "created_at": c.get("created_at"),
            "updated_at": c.get("updated_at"),
            "edited": c.get("updated_at") != c.get("created_at"),
            "in_overlap": in_overlap(c.get("updated_at"), since),
            "url": c.get("html_url"),
        }
        mine = drop and marker(c.get("body"), epic_key) == drop
        (dropped if mine else kept).append(row)
    return kept, dropped


# GitHub stamps the issue up to a second after the comment that updated it:
# 21 of #516's 190 compaction rows, 2026-11-16 (#666).
RECORD_STAMP_SLACK = dt.timedelta(seconds=2)


def record_only(row: dict, records: list[dict], queried: str) -> bool:
    """True when the row's record comments are its only reason to be listed:
    no other new comment, the latest record is the issue's latest update, to
    within RECORD_STAMP_SLACK, and no close inside the window. An edit before
    the record, or inside the slack, can't be seen this way: own_comments
    names every row dropped (#654, #666)."""
    if not records or row.get("new_comments"):
        return False
    latest = max(r.get("updated_at") or "" for r in records)
    closed = row.get("closed_at")
    return (
        bool(latest)
        and bool(row.get("updated_at"))
        and parse_ts(row["updated_at"]) <= parse_ts(latest) + RECORD_STAMP_SLACK
        and not (closed and parse_ts(closed) >= parse_ts(queried))
    )


def item_updates(
    host: str, numbers: set[int]
) -> tuple[dict[int, str], list[int], list[str]]:
    """Each item's own updatedAt, the numbers that resolved to nothing, and
    GitHub's errors, which say why (CR 1190).

    One GraphQL query per GRAPHQL_BATCH items, not a REST call each: #516
    holds about 120 refs (#407).
    """
    owner, name = host.split("/")
    found: dict[int, str] = {}
    missing: list[int] = []
    errors: list[str] = []
    nums = sorted(numbers)
    for i in range(0, len(nums), GRAPHQL_BATCH):
        batch = nums[i : i + GRAPHQL_BATCH]
        fields = " ".join(
            f"i{n}: issueOrPullRequest(number: {n}) {{"
            " ... on Issue { updatedAt } ... on PullRequest { updatedAt } }"
            for n in batch
        )
        data, errs = gh_graphql(
            "query($owner: String!, $name: String!) {"
            f" repository(owner: $owner, name: $name) {{ {fields} }} }}",
            {"owner": owner, "name": name},
            "cross-checking the epic's items",
        )
        errors += errs
        repo = data.get("repository") or {}
        for n in batch:
            node = repo.get(f"i{n}") or {}
            if node.get("updatedAt"):
                found[n] = node["updatedAt"]
            else:
                missing.append(n)
    return found, missing, errors


def item_lines(lines: list[str], host: str) -> dict[str, list[tuple[bool, str]]]:
    """Each subject's checklist items outside fences, as (ticked, line).

    host keys a bare #N: a sibling epic's own repo, not the scan's (#660).
    """
    fence = fenced(lines)
    out: dict[str, list[tuple[bool, str]]] = {}
    for i, ln in enumerate(lines):
        ls = None if fence[i] else line_subjects(ln, host)
        if ls and ls[0] == "item":
            for s in ls[1]:
                out.setdefault(s, []).append((box_state(ln) == "done", ln.strip()))
    return out


def ref_order(k: str) -> tuple[str, int]:
    repo, num = k.rsplit("#", 1)
    return repo, int(num)


def child_states(keys: set[str], warnings: list[str]) -> dict[str, str | None]:
    """Each key's state, lowercase as REST gives it, in one GraphQL query per
    repo per GRAPHQL_BATCH; None where it couldn't be read, with a warning."""
    by_repo: dict[str, list[int]] = {}
    for k in sorted(keys, key=ref_order):
        repo, num = ref_order(k)
        by_repo.setdefault(repo, []).append(num)
    out: dict[str, str | None] = dict.fromkeys(keys)
    for repo, nums in by_repo.items():
        owner, name = repo.split("/")
        for i in range(0, len(nums), GRAPHQL_BATCH):
            batch = nums[i : i + GRAPHQL_BATCH]
            fields = " ".join(
                f"i{n}: issueOrPullRequest(number: {n}) {{"
                " ... on Issue { state } ... on PullRequest { state } }"
                for n in batch
            )
            try:
                data, errs = gh_graphql(
                    "query($owner: String!, $name: String!) {"
                    f" repository(owner: $owner, name: $name) {{ {fields} }} }}",
                    {"owner": owner, "name": name},
                    f"reading {repo}'s shared children",
                )
            except Infra as e:
                hint = token_hint(repo)
                warnings.append(
                    f"cross_epic: the state of {repo}'s shared children is unknown:"
                    f" {gh_cause(e)}" + (f"; {hint}" if hint else "")
                )
                continue
            node = data.get("repository") or {}
            for n in batch:
                st = (node.get(f"i{n}") or {}).get("state")
                out[f"{repo}#{n}"] = st.lower() if st else None
            if errs:
                warnings.append(
                    f"cross_epic: some of {repo}'s shared children are unread: "
                    + "; ".join(errs)
                )
    return out


def cross_epic(
    lines: list[str], host: str, siblings: dict[str, str], warnings: list[str]
) -> tuple[list[dict], list[dict]]:
    """(cross_epic, siblings): each child leading a checklist item both here
    and on a sibling epic, with both boxes, and each sibling's counts or the
    reason it went unread. Reporting only (#660)."""
    mine = item_lines(lines, host)
    rows: list[dict] = []
    read: list[dict] = []
    for ref in siblings.values():
        repo, num = ref.rsplit("#", 1)
        try:
            it = gh_json(["api", f"repos/{repo}/issues/{num}"], f"reading {ref}")
        except Infra as e:
            # Listed with its error, so an unread sibling never reads as one
            # in step; the warning names the token to map (#520).
            read.append({"epic": ref, "error": gh_cause(e)})
            hint = token_hint(repo) or f"check which token reaches {repo}"
            warnings.append(
                f"--sibling {ref} unreadable, so its lines weren't compared;"
                f" {hint}: {gh_cause(e)}"
            )
            continue
        theirs = item_lines(normalize(it.get("body") or ""), repo)
        shared = sorted(set(mine) & set(theirs), key=ref_order)
        # A closed sibling's lines froze when it closed: its drift is history,
        # not a lag, so the row says which it is (CR 2319).
        read.append(
            {
                "epic": ref,
                "state": it.get("state"),
                "children": len(theirs),
                "shared": len(shared),
            }
        )
        for k in shared:
            for here_ticked, here_line in mine[k]:
                for ticked, line in theirs[k]:
                    rows.append(
                        {
                            "child": k,
                            "here": {"ticked": here_ticked, "line": here_line},
                            "sibling": {"epic": ref, "ticked": ticked, "line": line},
                            "drift": here_ticked != ticked,
                        }
                    )
    states = child_states({r["child"] for r in rows}, warnings)
    for r in rows:
        r["state"] = states[r["child"]]
    drift = list(dict.fromkeys(r["child"] for r in rows if r["drift"]))
    if drift:
        warnings.append(
            "cross_epic: boxes drift across epics for "
            + ", ".join(drift)
            + ": tick or untick to match the child's state, or keep its record on"
            " one epic and point to it from the other (siblings.md)"
        )
    return rows, read


def issue_row(
    it: dict, host: str, epic: int, items: set[str], epic_key: str | None = None
) -> dict:
    body = it.get("body") or ""
    # As GitHub renders the body: no ref in a fenced block or code span (#415).
    mentions = (epic_key or key(None, epic, host)) in refs_in(body.splitlines(), host)
    return {
        "number": it["number"],
        "kind": "pr" if it.get("pull_request") else "issue",
        "title": it.get("title"),
        "state": it.get("state"),
        "author": (it.get("user") or {}).get("login"),
        "created_at": it.get("created_at"),
        "updated_at": it.get("updated_at"),
        "closed_at": it.get("closed_at"),
        "labels": [lb.get("name") for lb in it.get("labels") or []],
        "in_epic": key(None, it["number"], host) in items,
        "mentions_epic": mentions,
    }


def scan_also(
    repo: str,
    host: str,
    epic: int,
    items: set[str],
    since: str | None,
    wm: int | None,
    warnings: list[str],
) -> dict:
    """One --also repo's walk: its number walk above its own watermark and
    its updated-since, keeping only rows that are the epic's children there,
    or mention the epic or a child by ref (#400). A row of neither is counted
    in "unrelated" and still moves max_number. Keyed by the host's epic, so
    the record filter drops the coordinator's own records on children here.
    """
    epic_key = key(None, epic, host)
    capped: list[str] = []
    out: dict = {"repo": repo, "cursors": {"watermark": wm}}
    unrelated = {"new_numbers": 0, "updated_since": 0}

    def row_of(it: dict) -> dict | None:
        row = issue_row(it, repo, epic, items, epic_key)
        own = key(None, it["number"], repo)
        refs = refs_in((it.get("body") or "").splitlines(), repo) - {own, epic_key}
        row["repo"] = repo
        row["mentions_child"] = bool(refs & items)
        if row["in_epic"] or row["mentions_epic"] or row["mentions_child"]:
            return row
        return None

    newest = gh_json(
        [
            "api",
            f"repos/{repo}/issues?state=all&sort=created&direction=desc&per_page=1",
        ],
        f"reading {repo}'s highest number",
    )
    top = [newest[0]["number"] if newest else 0]
    if wm is None:
        warnings.append(f"{repo}: no watermark: new numbers not scanned")
        out["new_numbers"] = None
    else:
        rows = []
        for it in pages(
            f"repos/{repo}/issues?state=all&sort=created&direction=desc",
            "listing new numbers",
            stop=lambda last: last["number"] <= wm,
            capped=capped,
        ):
            if it["number"] <= wm:
                continue
            top.append(it["number"])
            row = row_of(it)
            if row is None:
                unrelated["new_numbers"] += 1
            else:
                rows.append(row)
        out["new_numbers"] = sorted(rows, key=lambda r: r["number"])

    if since is None:
        out["updated_since"] = out["own_comments"] = None
    else:
        queried = overlapped(since)
        records: dict[int, list[dict]] = {}

        def update_row(it: dict) -> dict | None:
            top.append(it["number"])
            row = row_of(it)
            if row is None:
                unrelated["updated_since"] += 1
                return None
            row["in_overlap"] = in_overlap(it.get("updated_at"), since)
            if row["in_epic"]:
                row["new_comments"], rec = new_comments(
                    repo,
                    it["number"],
                    since,
                    "reading new comments",
                    "record",
                    epic,
                    epic_key,
                    capped,
                )
                if rec:
                    row["record_comments"] = len(rec)
                    records[it["number"]] = rec
            return row

        rows = [
            r
            for r in (
                update_row(it)
                for it in pages(
                    f"repos/{repo}/issues?state=all&since={queried}",
                    "listing updates",
                    capped=capped,
                )
            )
            if r is not None
        ]
        # The epic's own items here, each by its own updatedAt, as the
        # host's are: a listing can leave one out (#407).
        prefix = repo.lower() + "#"
        own = {int(k[len(prefix) :]) for k in items if k.startswith(prefix)} - {
            r["number"] for r in rows
        }
        try:
            updated, missing, errors = item_updates(repo, own) if own else ({}, [], [])
        except Infra as e:
            warnings.append(
                f"{repo}: the epic's items there weren't cross-checked, so an"
                f" update the listing left out goes unreported: {gh_cause(e)}"
            )
        else:
            if missing:
                warnings.append(
                    f"{repo}: the cross-check read nothing for "
                    + ", ".join(f"#{n}" for n in missing)
                    + ": "
                    + ("; ".join(errors) or "GitHub gave no reason")
                )
            for n, when in sorted(updated.items()):
                if parse_ts(when) < parse_ts(queried):
                    continue
                it = gh_json(["api", f"repos/{repo}/issues/{n}"], f"reading {repo}#{n}")
                row = update_row(it)
                if row is not None:
                    row["recovered"] = True
                    rows.append(row)
                    warnings.append(
                        f"{repo}#{n} was updated at {when}, but the updates listing"
                        " left it out; added from the epic's own items (#407)"
                    )
        gone = [
            r["number"]
            for r in rows
            if record_only(r, records.get(r["number"], []), queried)
        ]
        out["updated_since"] = sorted(
            (r for r in rows if r["number"] not in gone), key=lambda r: r["number"]
        )
        out["own_comments"] = {
            "record": sum(len(v) for v in records.values()),
            "rows_dropped": sorted(gone),
        }
    out["unrelated"] = unrelated
    out["max_number"] = max(top)
    out["capped"] = list(dict.fromkeys(capped))
    warnings.extend(
        f"{repo}: {w}: stopped at {MAX_PAGES * 100} rows; the list is incomplete"
        for w in out["capped"]
    )
    return out


# Always dropped, whatever the installed git lists: the ones #189 and CR 261
# were about.
GIT_LOCAL_FLOOR = {
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_INDEX_FILE",
    "GIT_COMMON_DIR",
    "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
}


# Listed by --local-env-vars, but they carry `git -c` and GIT_CONFIG_KEY_n
# settings, which name no repository: an http.extraheader the fetch needs to
# authenticate can arrive this way (CR 303).
GIT_CONFIG_KEEP = {"GIT_CONFIG_PARAMETERS", "GIT_CONFIG_COUNT"}


def git_env() -> dict:
    """The environment minus git's repository-local variables.

    An inherited GIT_DIR beats `git -C` (docs/STYLE.md, #189), and so do
    GIT_COMMON_DIR, GIT_OBJECT_DIRECTORY and the rest of what
    `git rev-parse --local-env-vars` lists (CR 261), bar GIT_CONFIG_KEEP.
    Auth variables such as GIT_SSH_COMMAND and GIT_ASKPASS stay too, or the
    fetch can't authenticate. Prompts are off, so a fetch fails rather than
    hangs (CR 268).
    """
    bare = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    try:
        r = subprocess.run(
            ["git", "rev-parse", "--local-env-vars"],
            capture_output=True,
            text=True,
            env=bare,
        )
        local = set(r.stdout.split()) if r.returncode == 0 else set()
    except OSError:
        local = set()
    # Silent on purpose: on failure the scrub narrows to GIT_LOCAL_FLOOR. The
    # listing needs no repository, so it fails only when git can't run, and
    # the next git() call reports that (#398).
    drop = (local - GIT_CONFIG_KEEP) | GIT_LOCAL_FLOOR
    env = {k: v for k, v in os.environ.items() if k not in drop}
    env["GIT_TERMINAL_PROMPT"] = "0"
    return env


def git(args: list[str], git_dir: str, what: str, quiet_miss: bool = False):
    """git's stdout. With quiet_miss, None for exit 1: `-q`'s "no such ref".

    The exit code alone decides, not an empty stderr: GIT_TRACE and its kin
    write there on a miss too. git's own errors exit 128: not a repository,
    a directory it can't enter, a malformed name given to symbolic-ref.
    rev-parse --verify -q reads a malformed name as a miss (CR 347, 352;
    measured on git 2.39).
    """
    env = git_env()
    try:
        r = subprocess.run(
            ["git", "-C", git_dir, *args], capture_output=True, text=True, env=env
        )
    except OSError as e:  # git not installed: the commit cursor's loss only (CR 279)
        raise Infra(f"{what}: git could not run: {e}") from None
    if quiet_miss and r.returncode == 1:
        return None
    if r.returncode != 0:
        raise Infra(
            f"{what}: git {' '.join(args)} exited {r.returncode}:\n{r.stderr.strip()}"
        )
    return r.stdout


class NoTip(Exception):
    """No --ref, and no default tip resolves in this clone (#411)."""


def default_tip(git_dir: str, host: str, fetched: bool) -> tuple[str, str]:
    """origin/HEAD, else origin/<GitHub's default branch>: the first that resolves.

    origin/HEAD is read as its branch when it's a symref, and as itself when
    it's a plain ref (CR 343, 353).

    A clone made by `git init` + `git remote add` has no origin/HEAD, and one
    can name a branch since renamed, so each candidate is checked (#411). Run
    after the fetch, which can create origin/<default> in a fresh clone.

    Returns (the full refname the range reads to, its short name for the
    report). The range takes the full one: a local branch named origin/main
    would win git's lookup of the short name, and -q hides the ambiguity
    (CR 345).

    With no tip, NoTip names the fix that fits the cause (CR 344).
    """

    def resolves(ref: str) -> bool:
        what = f"checking {ref}"
        return (
            git(["rev-parse", "--verify", "-q", ref + "^{commit}"], git_dir, what, True)
            is not None
        )

    tried = []
    head = git(
        ["symbolic-ref", "-q", "refs/remotes/origin/HEAD"],
        git_dir,
        "reading origin/HEAD",
        True,
    )
    if head is None:
        # Not a symref, but a plain origin/HEAD is still the tip the old
        # default read, with no gh call (CR 343).
        if resolves("refs/remotes/origin/HEAD"):
            return "refs/remotes/origin/HEAD", "origin/HEAD"
        tried.append("origin/HEAD is unset")
    else:
        full = head.strip()
        short = full.removeprefix("refs/remotes/")
        if resolves(full):
            return full, short
        tried.append(f"origin/HEAD names {short}, which doesn't resolve")
    try:
        branch = gh_json(["api", f"repos/{host}"], "reading the default branch")
        branch = branch.get("default_branch") if isinstance(branch, dict) else None
    except Infra as e:
        tried.append(f"GitHub's default branch unread: {gh_cause(e)}")
    else:
        if not branch:
            tried.append("GitHub named no default branch")
        elif resolves(f"refs/remotes/origin/{branch}"):
            return f"refs/remotes/origin/{branch}", f"origin/{branch}"
        else:
            tried.append(f"origin/{branch}, GitHub's default branch, doesn't resolve")
            # This clone lacks the branch itself, so --ref origin/<branch>
            # fails the same way, and set-head -a would point at a missing
            # ref: what's missing is the fetch.
            fix = (
                "fetch it (this run used --no-fetch)"
                if not fetched
                else f"check that --git-dir is a clone of {host} whose fetch"
                f" refspec covers {branch}"
            )
            raise NoTip(
                f"no tip for the range ({'; '.join(tried)}): {fix}, or pass"
                " --ref with a tip this clone has"
            )
    raise NoTip(
        f"no tip for the range ({'; '.join(tried)}): pass --ref origin/<default>,"
        " or run `git remote set-head origin -a` once in this clone"
    )


# gh rejects a --json field it doesn't know before any lookup, so this answer
# is the same for every number (#412): gh 2.45.0 gives it, 2.89.0 doesn't.
NO_CLOSING_FIELD = 'Unknown JSON field: "closingIssuesReferences"'
# The cache key that marks this run's gh as unable to read closing issues.
OLD_GH = "old gh"


SEVERITIES = ("critical", "high", "medium", "low")


def paginated_rows(text: str) -> list[dict]:
    """The rows of gh --paginate's output: one array, or one per page back to
    back, by gh's version. Anything else, nothing at all included, raises
    ValueError, so it reads as not read, never as no rows."""
    dec, rows, i, arrays = json.JSONDecoder(), [], 0, 0
    while True:
        while i < len(text) and text[i].isspace():
            i += 1
        if i == len(text):
            break
        page, i = dec.raw_decode(text, i)
        if not isinstance(page, list) or not all(isinstance(r, dict) for r in page):
            raise ValueError(
                f"gh returned {type(page).__name__}, not an array of alerts"
            )
        rows += page
        arrays += 1
    if not arrays:
        raise ValueError("gh returned nothing")
    return rows


def dependabot_alerts(host: str, warnings: list[str]) -> dict:
    """The host repo's open Dependabot alerts, or why they weren't read (#690).

    An alert is no issue, PR, comment or commit, so no cursor shows one, and
    an exit has looked met with four open (processor#84 F5). A read that
    fails, for a token without the scope or a repo with alerts turned off, is
    "not read" with gh's own words, never 0, and a warning, not a failed
    scan. The endpoint refuses page= (HTTP 400 [measured]): its pages are
    cursors in the Link header, which --paginate follows, with no page cap.
    """
    try:
        out = gh(
            [
                "api",
                f"repos/{host}/dependabot/alerts?state=open&per_page=100",
                "--paginate",
            ],
            "reading the repo's open Dependabot alerts",
        )
        rows = paginated_rows(out)
    except (Infra, ValueError) as e:
        # json's JSONDecodeError is a ValueError, and says where it stopped.
        cause = gh_cause(e) if isinstance(e, Infra) else scrub(f"unreadable: {e}")
        hint = token_hint(host)
        warnings.append(
            "alerts: the open Dependabot alerts weren't read, so their count is"
            f" unknown, not 0: {cause}" + (f"; {hint}" if hint else "")
        )
        return {
            "read": False,
            "count": None,
            "packages": None,
            "by_severity": None,
            "error": cause,
        }
    sev: dict[str, int] = {}
    for a in rows:
        s = ((a.get("security_advisory") or {}).get("severity") or "unknown").lower()
        sev[s] = sev.get(s, 0) + 1
    order = {s: i for i, s in enumerate(SEVERITIES)}
    return {
        "read": True,
        "count": len(rows),
        "packages": sorted(
            {
                ((a.get("dependency") or {}).get("package") or {}).get("name") or "?"
                for a in rows
            }
        ),
        "by_severity": dict(sorted(sev.items(), key=lambda kv: order.get(kv[0], 9))),
        "error": None,
    }


def gh_version() -> str:
    """'gh X.Y.Z' from gh --version's first line, or 'this gh' when unread."""
    try:
        m = re.match(r"gh version (\S+)", gh(["--version"], "reading gh's version"))
    except Infra:
        m = None
    return f"gh {m.group(1)}" if m else "this gh"


def pr_closes(num: str, host: str, cache: dict, warnings: list[str]) -> list[str]:
    """The issues a PR closes, as keys; [] when num is an issue, not a PR.

    Only gh's own "not a PR" answer means that. A rate limit or an auth
    failure is a warning, not a silent "unattributed" (CR 273). A gh too old
    for the field is one warning per scan, and no PR is asked again (#412).
    """
    if cache.get(OLD_GH):
        return []
    if num not in cache:
        try:
            data = gh_json(
                ["pr", "view", num, "-R", host, "--json", "closingIssuesReferences"],
                f"reading what #{num} closes",
            )
        except Infra as e:
            if NO_CLOSING_FIELD in (e.stderr or ""):
                cache[OLD_GH] = True
                warnings.append(
                    f"{gh_version()} has no closingIssuesReferences field for"
                    " `gh pr view --json`, so this scan attributes no commit"
                    " through the issues a PR closes; a commit's own refs still"
                    " attribute it. A newer gh reads them"
                )
                return []
            if "Could not resolve to a PullRequest" not in str(e):
                warnings.append(f"#{num}'s closing issues unread: {gh_cause(e)}")
            cache[num] = []
        else:
            keys = []
            for it in data.get("closingIssuesReferences") or []:
                repo_obj = it.get("repository") or {}
                owner = (repo_obj.get("owner") or {}).get("login")
                if owner and repo_obj.get("name"):
                    repo = f"{owner}/{repo_obj['name']}"
                else:
                    u = GH_ISSUE_URL_RE.match(str(it.get("url", "")))
                    repo = u.group("repo") if u else None
                    if repo is None:
                        warnings.append(
                            f"#{num} closes #{it.get('number')} in an unnamed repo; skipped"
                        )
                        continue
                keys.append(key(repo, it["number"], host))
            cache[num] = keys
    return cache[num]


def commits(
    git_dir: str,
    from_sha: str,
    ref: str,
    host: str,
    epic: int,
    items: set[str],
    warnings: list[str],
) -> list[dict]:
    out = git(
        ["log", "--format=%H%x1f%an%x1f%s%x1f%b%x1e", f"{from_sha}..{ref}"],
        git_dir,
        "reading the commit range",
    )
    rows = []
    prs: dict = {}
    epic_key = key(None, epic, host)
    for rec in out.split("\x1e"):
        rec = rec.strip("\n")
        if not rec:
            continue
        sha, author, subject, body = (rec.split("\x1f") + ["", "", ""])[:4]
        # Code spans are read too: GitHub cross-references a #N between
        # backticks in a commit message (96d6183 on gregoryfoster/skills#41, #415).
        # Entities are read as written, for the same reason: a commit message
        # isn't rendered as Markdown, and its "&#183;" references #183
        # (608c8094 on gregoryfoster/skills#183, #671).
        refs = sorted(
            {
                key(m.group("repo"), m.group("num"), host)
                for m in REF_RE.finditer(
                    ref_text(subject + "\n" + body, entities=False)
                )
            }
        )
        children = [r for r in refs if r in items]
        via_pr = []
        if not children:
            # A squash merge's subject is "title (#PR)": the child is what the
            # PR closes, not the number the commit cites (CR 257).
            for r in refs:
                repo, num = r.rsplit("#", 1)
                if repo != host.lower() or r == epic_key:
                    continue
                closed = [c for c in pr_closes(num, host, prs, warnings) if c in items]
                if closed:
                    via_pr.append(r)
                    children.extend(c for c in closed if c not in children)
        if children:
            attribution = "child"
        elif epic_key in refs:
            attribution = "epic"
        elif author.endswith("[bot]"):
            attribution = "bot"
        else:
            attribution = "unattributed"
        rows.append(
            {
                "sha": sha,
                "author": author,
                "subject": subject,
                "refs": refs,
                "children": children,
                "via_pr": via_pr,
                "attribution": attribution,
            }
        )
    return rows


def run(argv: list[str]) -> int:
    p = Parser(
        prog="scan.sh",
        description="Report what changed around an epic since the last check-in (read-only).",
        epilog=(
            "cursors default to the epic's own header lines:\n"
            "  - **Last check-in:** 2026-10-14T18:03Z\n"
            "  - **Last issue seen:** #57\n"
            "  - **Last verified SHA:** 1a2b3c4\n"
            "A cursor that is neither given nor in the header is skipped, with a warning.\n\n"
            "max_number is the highest number seen by any cursor. An issue transferred in\n"
            "keeps its old creation date, so the newest-created row isn't always the\n"
            "highest number, and the watermark walk can stop before reaching it. Its\n"
            "transfer updates it, so updated-since still lists it. The epic itself is\n"
            "never a row, but its number counts toward max_number.\n\n"
            "updated-since reads from 30 minutes before since (cursors.queried_since):\n"
            "GitHub's listing has left out an issue updated 14 minutes earlier (#407).\n"
            "since, and the {checked} a write takes from now, keep their own times. A\n"
            "row or comment updated inside those 30 minutes carries in_overlap: true,\n"
            "a re-read the last scan should have seen, unless a listing left it out.\n"
            "Each of the epic's own items is also checked by its own updatedAt, in one\n"
            "GraphQL query per 100 items; one the listing left out is added with\n"
            "recovered: true and a warning. A failed cross-check is a warning too.\n\n"
            "The coordinator's own comments are dropped by their first line, never\n"
            "their author (#654): a log comment (**Check-in log, <date>**) from\n"
            "epic_comments, a record comment (**Coordinator record, OWNER/REPO#N**,\n"
            "naming this epic; one naming another epic is news) from a row's\n"
            "new_comments, where record_comments counts it. A row that record\n"
            "comments alone put there (no other new comment, no update more than 2 s\n"
            "after the latest record, no close in the window) is dropped: GitHub can\n"
            "stamp the issue a second after the comment (#666). own_comments gives the\n"
            "counts and the rows dropped, so nothing vanishes silently.\n\n"
            "--also OWNER/REPO (#400), for a cross-repo parent: that repo's number walk\n"
            "from its own '- **Last issue seen (OWNER/REPO):** OWNER/REPO#N' line, and\n"
            "its updates since Last check-in, under also[owner/repo] with their own\n"
            "cursors, max_number, own_comments and capped. Rows are kept when they are\n"
            "the epic's children there or mention the epic or a child; 'unrelated'\n"
            "counts the rest, which still move max_number. The top-level keys stay\n"
            "this repo's. A gh failure on an --also repo's listing is exit 2.\n\n"
            "--sibling OWNER/REPO#N (#660), for a child kept on two epics: that epic's\n"
            "body is read, and cross_epic lists each child that leads a checklist item\n"
            "both here and there (a line's subject, its leading refs: a pointer line has\n"
            "none), with both boxes and lines, the child's state, and drift: true when\n"
            "the boxes differ. A bare #N there is that epic's repo's. siblings gives each\n"
            "one's state, its children (each a checklist line leads) and how many are\n"
            "shared, or its error: a closed sibling's lines froze when it closed.\n"
            "Reporting only, so an unread sibling or state is a warning, and drift is\n"
            "one too.\n\n"
            "alerts (#690): the repo's open Dependabot alerts, which no cursor shows:\n"
            "read (bool), count, packages (names, sorted), by_severity. Read with the\n"
            "token --token-for maps for the repo, else the ambient one. A read that\n"
            "fails (a token without the scope, alerts turned off) is read: false with\n"
            "count null and gh's words in error, and a warning: not read is never 0.\n"
            "The epic's repo only, not an --also repo's: those each need a token with\n"
            "the scope, and the exit an alert bears on is this repo's. Reporting only:\n"
            "epic-edit.sh --account and --scan don't read it.\n\n"
            "exit codes: 0 report written; 1 usage; 2 gh failed on the epic, a listing\n"
            "or a comment read (its stderr shown). gh failing on one cross-repo ref, one\n"
            "PR's closing issues or the default branch costs only that: a warning with\n"
            "gh's whole stderr, and exit 0. A gh with no closingIssuesReferences field\n"
            "(2.45 has none) is one warning per scan, naming its version (#412).\n"
            "A cross-repo ref gh can't read says its updated_at is unknown, and names\n"
            "any set GH_TOKEN_<REPO> or GH_TOKEN_<OWNER>_<REPO> that may read it: map it\n"
            "with --token-for OWNER/REPO=VAR (#520).\n"
            "A git failure, or no tip for the range, costs the commit cursor only:\n"
            "commits is null, the reason (git's stderr included) is in commits_skipped\n"
            "and warnings, and the exit is 0. commits_skipped is null when the range\n"
            "was read, so a skip never reads as no commits. cursors.ref is the tip\n"
            "given or resolved, null when none resolved.\n\n"
            "No origin/HEAD in this clone? The tip falls back to origin/<the default\n"
            "branch GitHub names>. To skip that lookup, pass --ref origin/<default>,\n"
            "or run `git remote set-head origin -a` once. If neither resolves,\n"
            "commits_skipped names the fix that fits."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("--repo", required=True, help="owner/repo holding the epic")
    p.add_argument("--epic", required=True, type=int, help="the epic's issue number")
    p.add_argument("--since", help="ISO time (overrides the epic's Last check-in)")
    p.add_argument(
        "--watermark",
        type=int,
        help="highest number already seen (overrides Last issue seen)",
    )
    p.add_argument(
        "--from-sha", help="last verified commit (overrides Last verified SHA)"
    )
    p.add_argument(
        "--git-dir",
        default=".",
        help="local checkout for the commit range (default: .)",
    )
    p.add_argument(
        "--ref",
        help=(
            "tip of the range (default: origin/HEAD, else origin/<GitHub's default"
            " branch>, whichever resolves; with neither, the range is skipped)"
        ),
    )
    p.add_argument("--no-fetch", action="store_true", help="don't run git fetch first")
    p.add_argument(
        "--also",
        action="append",
        default=[],
        metavar="OWNER/REPO",
        help="also walk this repo's new numbers and updates, from its own"
        " '- **Last issue seen (OWNER/REPO):** OWNER/REPO#N' header line,"
        " keeping rows that are the epic's children there or mention the epic or"
        " a child; under report['also'] (#400). Repeatable",
    )
    p.add_argument(
        "--sibling",
        action="append",
        default=[],
        metavar="OWNER/REPO#N",
        help="also read this sibling epic's body, and list under cross_epic each"
        " child that leads a checklist item both here and there, with both boxes"
        " (#660). Repeatable",
    )
    add_token_flag(p)
    a = p.parse_args(argv)
    host = a.repo
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", host):
        p.error("--repo must be owner/repo")
    also: dict[str, str] = {}
    for r in a.also:
        # The form a "Last issue seen (owner/repo)" line can hold (CR 2235).
        if not re.fullmatch(OWNER_REPO, r):
            p.error(f"--also {r!r} must be owner/repo")
        if r.lower() == host.lower():
            p.error(f"--also {r} is the epic's own repo, which every scan reads")
        also.setdefault(r.lower(), r)
    siblings: dict[str, str] = {}
    for r in a.sibling:
        m = re.fullmatch(r"(" + OWNER_REPO + r")#([0-9]+)", r)
        if not m:
            p.error(f"--sibling {r!r} must be OWNER/REPO#N")
        if key(m.group(1), m.group(2), host) == key(None, a.epic, host):
            p.error(f"--sibling {r} is the epic itself")
        k = key(m.group(1), m.group(2), host)
        siblings.setdefault(k, k)
    try:
        load_tokens(a.token_for)
    except Usage as e:
        p.error(str(e))
    if a.since:
        try:
            a.since = utc_z(a.since)
        except ValueError as e:
            p.error(f"--since: {e}")
    warnings: list[str] = []
    CAPPED.clear()
    try:
        raw_body, now = fetch_epic(host, a.epic, warnings)
        lines = normalize(raw_body)
        cur = cursors_from_body(lines, warnings)
        if a.since:
            cur["since"] = a.since
        if a.watermark is not None:
            cur["watermark"] = a.watermark
        if a.from_sha:
            cur["from_sha"] = a.from_sha
        cur["ref"] = a.ref
        items = item_keys(lines, host)
        report: dict = {"repo": host, "epic": a.epic, "now": now, "cursors": cur}

        newest = gh_json(
            [
                "api",
                f"repos/{host}/issues?state=all&sort=created&direction=desc&per_page=1",
            ],
            "reading the repo's highest number",
        )
        report["max_number"] = newest[0]["number"] if newest else 0

        if cur["watermark"] is None:
            warnings.append("no watermark: new numbers not scanned")
            report["new_numbers"] = None
        else:
            wm = cur["watermark"]
            above = [
                it
                for it in pages(
                    f"repos/{host}/issues?state=all&sort=created&direction=desc",
                    "listing new numbers",
                    stop=lambda last: last["number"] <= wm,
                )
                if it["number"] > wm
            ]
            # The epic is no row of its own, as in updated-since: a body
            # drafted before it was filed can't name it as seen (#406). It
            # still counts toward max_number, so {last_seen} moves past it.
            rows = [
                issue_row(it, host, a.epic, items)
                for it in above
                if it["number"] != a.epic
            ]
            report["new_numbers"] = sorted(rows, key=lambda r: r["number"])
            report["max_number"] = max(
                [report["max_number"]] + [it["number"] for it in above]
            )

        if cur["since"] is None:
            warnings.append("no since: updates and comments not scanned")
            report["updated_since"] = None
            report["epic_comments"] = report["own_comments"] = None
        else:
            since = cur["since"]
            # The window opens OVERLAP early, while since and {checked} keep
            # their own times: a row the listing left out last time comes
            # back as a re-read, not a miss (#407).
            cur["queried_since"] = queried = overlapped(since)

            records: dict[int, list[dict]] = {}

            def update_row(it: dict) -> dict:
                row = issue_row(it, host, a.epic, items)
                row["in_overlap"] = in_overlap(it.get("updated_at"), since)
                if row["in_epic"]:
                    row["new_comments"], rec = new_comments(
                        host,
                        it["number"],
                        since,
                        "reading new comments",
                        "record",
                        a.epic,
                    )
                    if rec:
                        row["record_comments"] = len(rec)
                        records[it["number"]] = rec
                return row

            rows = []
            for it in pages(
                f"repos/{host}/issues?state=all&since={queried}", "listing updates"
            ):
                # The epic is skipped here and in the cross-check below, as
                # the number walk skips it (#406): separate checks, both kept.
                if it["number"] == a.epic:
                    continue
                rows.append(update_row(it))
            # The listing can leave out a row past any margin, so the epic's
            # own items, the rows that matter most, are each checked by their
            # own updatedAt (#407).
            prefix = host.lower() + "#"
            own = (
                {int(k[len(prefix) :]) for k in items if k.startswith(prefix)}
                - {a.epic}
                - {r["number"] for r in rows}
            )
            try:
                updated, missing, errors = (
                    item_updates(host, own) if own else ({}, [], [])
                )
            except Infra as e:
                warnings.append(
                    "the epic's items weren't cross-checked, so an update the"
                    f" listing left out goes unreported: {gh_cause(e)}"
                )
            else:
                if missing:
                    warnings.append(
                        "the cross-check read nothing for "
                        + ", ".join(f"#{n}" for n in missing)
                        + ": "
                        + ("; ".join(errors) or "GitHub gave no reason")
                    )
                for n, when in sorted(updated.items()):
                    if parse_ts(when) < parse_ts(queried):
                        continue
                    it = gh_json(["api", f"repos/{host}/issues/{n}"], f"reading #{n}")
                    row = update_row(it)
                    row["recovered"] = True
                    rows.append(row)
                    warnings.append(
                        f"#{n} was updated at {when}, but the updates listing left"
                        " it out; added from the epic's own items (#407)"
                    )
            # A record comment the coordinator posted on a child is no news;
            # a row it alone put here goes, and is named (#654).
            gone = [
                r["number"]
                for r in rows
                if record_only(r, records.get(r["number"], []), queried)
            ]
            report["updated_since"] = sorted(
                (r for r in rows if r["number"] not in gone),
                key=lambda r: r["number"],
            )
            # The epic is no row of its own, but a sibling coordinator or the
            # operator writes to it by comment (siblings.md) (CR 289). The
            # check-in's own log comments aren't news (#654).
            report["epic_comments"], logs = new_comments(
                host, a.epic, since, "reading the epic's new comments", "log"
            )
            report["own_comments"] = {
                "log": len(logs),
                "record": sum(len(v) for v in records.values()),
                "rows_dropped": sorted(gone),
            }
            report["max_number"] = max(
                [report["max_number"]] + [r["number"] for r in rows]
            )

        # A cursor the body keeps for a repo this scan wasn't asked to walk:
        # {checked} would move past that repo's window unread (CR 2227).
        for field in header_fields(lines):
            r = per_repo_cursor(field)
            if r and r not in also:
                warnings.append(
                    f"the epic keeps a Last issue seen for {r}, but this scan has no"
                    f" --also {r}: its new numbers and updates weren't read, and"
                    " epic-edit.sh refuses {checked} from this report"
                )
        if also:
            report["also"] = {}
        for low, r in also.items():
            try:
                report["also"][low] = scan_also(
                    r,
                    host,
                    a.epic,
                    items,
                    cur["since"],
                    also_watermark(lines, r, warnings),
                    warnings,
                )
            except Infra as e:
                # Exit 2, as the host's own listings: a warning would let
                # {checked} move past this repo's unread window (#400).
                hint = token_hint(r)
                raise Infra(
                    f"--also {r}: {e}" + (f"\n  {hint}" if hint else ""),
                    stderr=e.stderr,
                    code=e.code,
                ) from None

        # The host's only: see --help for why no --also repo's (#690).
        report["alerts"] = dependabot_alerts(host, warnings)

        # commits_skipped names why commits is null, at the top level, so a
        # skipped cursor can't pass for an empty range (#411).
        report["commits"] = report["commits_skipped"] = None
        if cur["from_sha"] is None:
            warnings.append("no from-sha: commit range not scanned")
            report["commits_skipped"] = "no from-sha"
        else:
            # A git failure costs this cursor only: the other two, and the
            # cross-repo states, are still worth having (CR 245).
            try:
                if not a.no_fetch:
                    git(["fetch", "--quiet", "origin"], a.git_dir, "fetching origin")
                tip = cur["ref"]  # an explicit --ref is used as given
                if tip is None:
                    tip, cur["ref"] = default_tip(a.git_dir, host, not a.no_fetch)
                report["commits"] = commits(
                    a.git_dir,
                    cur["from_sha"],
                    tip,
                    host,
                    a.epic,
                    items,
                    warnings,
                )
            except (Infra, NoTip) as e:
                report["commits_skipped"] = str(e)
                warnings.append(f"commit range not scanned: {e}")

        cross = []
        for ref in sorted(
            r for r in refs_in(lines, host) if not r.startswith(host.lower() + "#")
        ):
            repo, num = ref.rsplit("#", 1)
            row: dict = {"ref": ref}
            try:
                it = gh_json(["api", f"repos/{repo}/issues/{num}"], f"reading {ref}")
            except Infra as e:
                # A warning that read the same at every check-in got tuned
                # out, and a new comment behind it was missed: name the token
                # to try, and that the row's activity is unknown (#520).
                row["error"] = gh_cause(e)
                hint = token_hint(repo) or f"check which token reaches {repo}"
                warnings.append(
                    f"{ref} unreadable, so its updated_at is unknown; {hint}:"
                    f" {row['error']}"
                )
            else:
                row.update(
                    title=it.get("title"),
                    state=it.get("state"),
                    updated_at=it.get("updated_at"),
                    closed_at=it.get("closed_at"),
                    updated_since=bool(
                        cur["since"]
                        and it.get("updated_at")
                        and parse_ts(it["updated_at"]) >= parse_ts(cur["since"])
                    ),
                )
            cross.append(row)
        report["cross_repo"] = cross
        if siblings:
            report["cross_epic"], report["siblings"] = cross_epic(
                lines, host, siblings, warnings
            )
        # epic-edit.sh reads "capped": a {last_seen} past a cut-off walk
        # would skip what the walk never reached (CR 302).
        report["capped"] = list(dict.fromkeys(CAPPED))
        report["warnings"] = warnings + [
            f"{w}: stopped at {MAX_PAGES * 100} rows; the list is incomplete"
            for w in report["capped"]
        ]
        print(json.dumps(report, indent=2))
        return EXIT_OK
    except Infra as e:
        print(f"ERROR {e}", file=sys.stderr)
        return EXIT_INFRA


if __name__ == "__main__":
    sys.exit(run(sys.argv[1:]))
