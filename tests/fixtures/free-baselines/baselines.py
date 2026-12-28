#!/usr/bin/env python3
"""The free baselines measured for #446 and #445. No model, no key.

    baselines.py decay-report             the #446 figures, from the files here
    baselines.py decay-score --clones DIR --issues DIR
                                          rebuild claims.jsonl (needs clones)
    baselines.py cross-report             the #445 recall, from the files here
    baselines.py cross-score --repo DIR   the #445 flags per commit (needs history)

--clones holds one bare clone per repo, <repo>.git. --issues holds one
<repo>_<n>.json per issue: its createdAt, body and userContentEdits, as
GitHub's GraphQL API answers them.
"""

from __future__ import annotations

import argparse
import collections
import csv
import hashlib
import json
import math
import re
import statistics
import subprocess
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "skills" / "curating-context" / "scripts"))
import _sentences  # noqa: E402

METHODS = ["path", "name", "either", "both", "gone"]


def git(repo, *args, stdin=None):
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        input=stdin,
        capture_output=True,
        text=True,
        errors="replace",
        check=True,
    ).stdout


def table(name):
    with open(HERE / name, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f, delimiter="\t", quoting=csv.QUOTE_NONE))


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()[:12]


# --- #446: which claims in an issue body went stale before its batch ---------

PATH = re.compile(
    r"[\w.\-/]*[\w\-]\.(?:py|sh|md|toml|yml|yaml|json|html|js|css|service|timer|sql|txt|cfg|conf|jinja2)\b"
    r"|(?:[\w.\-]+/){1,}[\w.\-]+"
)
TICK = re.compile(r"`([^`\n]+)`")
NUMBER = re.compile(r"(?<![#\w.:/\-])\d[\d,]*(?:\.\d+)*(?![\w/\-])")
LOCKS = [":(exclude)*.lock", ":(exclude)*package-lock.json", ":(exclude)*composer.lock"]


def body_at(issue, when):
    """The body as it stood at `when`. Each edit's `diff` is the whole body."""
    edits = sorted(
        (e for e in issue["userContentEdits"]["nodes"] if e["diff"]),
        key=lambda e: e["editedAt"],
    )
    body = edits[0]["diff"] if edits else issue["body"]
    for e in edits:
        if e["editedAt"] <= when:
            body = e["diff"]
    return body.replace("\r", "")


def cites(text):
    paths = {re.sub(r":\d.*$", "", p).strip("./") for p in PATH.findall(text)}
    names = {re.sub(r":\d+(-\d+)?$", "", t.strip()) for t in TICK.findall(text)}
    return (
        {p for p in paths if not p.startswith("http")},
        {n for n in names if len(n) >= 3},
        set(NUMBER.findall(text)),
    )


def files(paths, tree):
    return {f for p in paths for f in tree if f == p or f.endswith("/" + p)}


def on_line(token, line):
    return re.search(r"(?<!\w)" + re.escape(token) + r"(?!\w)", line) is not None


def words(text):
    return [w.lower() for w in re.findall(r"[A-Za-z_]\w+|\d+", text)]


def window(repo, issue, base, head):
    """Paths touched and lines removed by the window's commits, less the issue's own."""
    log = git(
        repo, "log", "--no-merges", "--format=%H%x1f%s", f"{base}..{head}"
    ).splitlines()
    own = re.compile(rf"(?<![\w/])#{issue}\b")
    ids = [h for h, s in (x.split("\x1f", 1) for x in log) if not own.search(s)]
    if not ids:
        return set(), []
    walk = ["log", "--no-walk", "--stdin", "--format="]
    stdin = "\n".join(ids) + "\n"
    touched = set(git(repo, *walk, "--name-only", stdin=stdin).splitlines()) - {""}
    removed, name = [], None
    diff = git(repo, *walk, "-p", "-U0", "--no-color", "--", *LOCKS, stdin=stdin)
    for line in diff.split("\n"):
        if line.startswith("--- "):
            name = line[6:] if line.startswith("--- a/") else None
        elif line.startswith("-") and name:
            removed.append((name, line[1:]))
    return touched, removed


def bm25(query, docs):
    n = max(1, len(docs))
    df = collections.Counter(w for d in docs for w in set(d))
    mean = sum(map(len, docs)) / n or 1
    best = 0.0
    for d in docs:
        tf = collections.Counter(d)
        norm = 1.2 * (0.25 + 0.75 * len(d) / mean)
        score = sum(
            math.log(1 + (n - df[w] + 0.5) / (df[w] + 0.5))
            * tf[w]
            * 2.2
            / (tf[w] + norm)
            for w in query
            if w in tf
        )
        best = max(best, score)
    return best


def score_issue(job):
    win, pairs, clones, issues = job
    repo, n = win["issue"].split("#")
    clone = Path(clones) / f"{repo}.git"
    body = body_at(
        json.loads((Path(issues) / f"{repo}_{n}.json").read_text()), win["as_of"]
    )
    touched, removed = window(clone, n, win["base"], win["head"])
    before, after = (
        set(git(clone, "ls-tree", "-r", "--name-only", win[r]).splitlines())
        for r in ("base", "head")
    )
    kind = {p["text"]: p["kind"] for p in pairs}
    docs = [words(line) for _, line in removed]
    counts = {}

    def holds(rev, name):
        if (rev, name) not in counts:
            run = subprocess.run(
                ["git", "-C", str(clone), "grep", "-qF", "-e", name, rev],
                capture_output=True,
            )
            counts[rev, name] = run.returncode == 0
        return counts[rev, name]

    out = []
    for text in dict.fromkeys(s.text for s in _sentences.sentences(body)):
        paths, ticks, numbers = cites(text)
        if not (paths or ticks or numbers):
            continue
        cited = files(paths, before | after | touched)
        names = {t for t in ticks if not files({t}, before | after)}
        path = bool(cited & touched)
        name = any(on_line(t, line) for t in names for _, line in removed)
        both = any(
            f in cited and on_line(t, line)
            for t in names | numbers
            for f, line in removed
        )
        gone = any(f in before and f not in after for f in cited) or any(
            holds(win["base"], t) and not holds(win["head"], t) for t in names
        )
        flags = [path, name, path or name, both, gone]
        out.append(
            {
                "issue": win["issue"],
                "sha": sha(text),
                "kind": kind.get(" ".join(text.split()), ""),
                "flags": "".join(str(int(x)) for x in flags),
                "bm25": round(bm25(set(words(text)), docs), 2),
            }
        )
    out.sort(key=lambda c: -c.pop("bm25"))
    return [{**c, "rank": i + 1} for i, c in enumerate(out)]


def decay_score(clones, issues):
    pairs = collections.defaultdict(list)
    for p in table("pairs.tsv"):
        pairs[p["issue"]].append(p)
    jobs = [(w, pairs[w["issue"]], clones, issues) for w in table("windows.tsv")]
    with ProcessPoolExecutor(6) as ex:
        claims = [c for part in ex.map(score_issue, jobs) for c in part]
    with open(HERE / "claims.jsonl", "w", encoding="utf-8") as f:
        f.writelines(json.dumps(c) + "\n" for c in claims)


def decay_report():
    pairs = table("pairs.tsv")
    facts = [p for p in pairs if p["kind"] == "fact"]
    claims = [json.loads(x) for x in (HERE / "claims.jsonl").read_text().splitlines()]
    # An issue whose window holds no commit can raise no false alarm: leave it out.
    issues = [w["issue"] for w in table("windows.tsv") if int(w["commits"])]
    tests = {m: (lambda c, i=i: c["flags"][i] == "1") for i, m in enumerate(METHODS)}
    tests |= {f"bm25 top {k}": (lambda c, k=k: c["rank"] <= k) for k in (5, 10, 20)}
    rows = {}
    for name, hit in tests.items():
        false = collections.Counter(
            c["issue"] for c in claims if not c["kind"] and hit(c)
        )
        rows[name] = (
            sum(c["kind"] == "fact" and hit(c) for c in claims),
            statistics.median(false[i] for i in issues),
            sum(false.values()),
        )
    return {
        "facts": (len(facts), len({p["issue"] for p in facts})),
        "lines": (
            sum(p["kind"] == "line" for p in pairs),
            len({p["issue"] for p in pairs if p["kind"] == "line"}),
        ),
        "other claims": sum(not c["kind"] for c in claims),
        "issues": len(issues),
        "shown": dict(collections.Counter(p["shown"] for p in facts)),
        "line tracking": dict(
            collections.Counter(p["shown"] for p in pairs if p["kind"] == "line")
        ),
        "methods": rows,
    }


# --- #445: a present-tense claim about another repo --------------------------

ROSTER = (
    "usa-wa cannabis.observer-wordpress observo cannobserv replicator watcher archiver power-map"
    " cli address-validator notifier wslcb-licensing-tracker processor broker provisioner index"
    " status wslcb wordpress"
).split()
NAME = re.compile(
    r"(?<![\w/#-])(?:CannObserv/)?(?:"
    + "|".join(sorted(map(re.escape, ROSTER), key=len, reverse=True))
    + r")(?![\w#-]|/)(?:'s)?"
)
GROUP = re.compile(
    r"(?:every|each|no|most|all|both|\w+ of the \w+) (?:other )?(?:cohort )?"
    r"(?:repos?|hosts?|services?|consumers?)|cohort (?:repos?|hosts?|services?|consumers?)"
    r"|\b(?:\d+|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen)"
    r" of the (?:\d+|\w+)",
    re.I,
)
PRESENT = re.compile(
    r"\b(?:is|are|has|have|runs?|uses?|keeps?|holds?|registers?|resolves?|links?|filters?|adopts?"
    r"|maps|pins?|vendors?|installs?|carr(?:y|ies)|ships?|does|do|adds?|reads?|sits?|needs?"
    r"|declares?|mints?|gets?|makes?)\b"
)
DATED = re.compile(r"\b20\d\d-\d\d(?:-\d\d)?\b|\bobserved\b|\bmeasured\b|\bas of\b")


def undated(text):
    """Names a cohort repo, or the cohort as a group, with no date."""
    return not DATED.search(text) and bool(NAME.search(text) or GROUP.search(text))


def undated_present(text):
    """The same, and with a present-tense verb anywhere in the sentence."""
    return undated(text) and bool(PRESENT.search(text))


def cross_report():
    """A row whose text is withheld (it describes a private repo) keeps its recorded score."""
    rows = table("cross-repo.tsv")

    def score(row, column, hit):
        return hit(row["text"]) if row["text"] else row[column] == "1"

    return {
        "positives": len(rows),
        "text withheld": sum(not r["text"] for r in rows),
        "undated": sum(score(r, "undated", undated) for r in rows),
        "undated, present verb": sum(
            score(r, "present", undated_present) for r in rows
        ),
    }


def cross_score(repo, head="066a15da", want=200):
    """Flags in the last `want` commits that add Markdown prose, process logs aside."""
    spec = ["docs/**.md", "docs/*.md", "skills/**.md"]
    flags = {"undated": 0, "undated, present verb": 0}
    per_commit, done = [], 0
    for c in git(repo, "log", "--no-merges", "--format=%H", head, "--", *spec).split():
        if done == want:
            break
        out = git(
            repo, "show", "-U0", "--format=", "-M", c, "--", "docs", "skills"
        ).split("\n")
        old = " ".join({x[1:].strip() for x in out if x.startswith("-")})
        added, name = collections.defaultdict(list), ""
        for line in out:
            if line.startswith("+++ "):
                name = line[6:]
            elif line.startswith("+") and name.endswith(".md"):
                added[name].append(line[1:])
        new = [
            (f, s.text)
            for f, lines in added.items()
            for s in _sentences.sentences("\n".join(lines))
            if s.text not in old
        ]
        if not new:
            continue
        done += 1
        kept = [t for f, t in new if "process-log" not in f]
        flags["undated"] += sum(map(undated, kept))
        flags["undated, present verb"] += sum(map(undated_present, kept))
        per_commit.append(sum(map(undated, kept)))
    return {"commits": done, **flags, "median": statistics.median(per_commit)}


def main():
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument(
        "what", choices=["decay-report", "decay-score", "cross-report", "cross-score"]
    )
    ap.add_argument("--clones", help="decay-score: directory of bare clones")
    ap.add_argument("--issues", help="decay-score: directory of issue JSON")
    ap.add_argument(
        "--repo", default=".", help="cross-score: a full clone of this repo"
    )
    a = ap.parse_args()
    if a.what == "decay-score":
        if not (a.clones and a.issues):
            ap.error("decay-score needs --clones and --issues")
        decay_score(a.clones, a.issues)
    report = {"cross-report": cross_report, "cross-score": lambda: cross_score(a.repo)}
    print(json.dumps(report.get(a.what, decay_report)(), indent=1))


if __name__ == "__main__":
    main()
