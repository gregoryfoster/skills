#!/usr/bin/env python3
"""Rebuild and score #444's set: does a process log's new finding repeat an old one?

usage: python3 mine.py build OUTDIR      write findings.jsonl and labels.tsv from
                                         the logs at COMMIT, through git
       python3 mine.py compare           print the figures #444 closed on
       python3 mine.py --help

Repo tooling; no skill ships it, and it calls no network. The set is
coordinating-epics' process log only. The full requests come to about 32 MB,
since each repeats its candidates, so they aren't committed: `requests` rebuilds
them from findings.jsonl, and each one's sha256 is its key in cache.jsonl.

  findings.jsonl  one finding a line, in log order: run, ids, text as sent
  labels.tsv      each cited finding: the rules that cite it, and its split
  cache.jsonl     each request's Nouls, in question order, for both passes
  blind.tsv       both methods' first three and a random finding, judged blind

Two findings match when one rule cites both and their runs' dates differ. A
finding is ranked against every finding from an earlier-dated run.
"""

from __future__ import annotations

import collections
import csv
import hashlib
import json
import math
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
COMMIT = "d7f5b898"
REFS = "skills/coordinating-epics/references/"
LAST_SEED = "2026-10-14"  # the runs whose entries landed with the first rules
MODEL = "jev-1.13.0"

QUESTION = (
    "`finding` is a lesson one coordinator run recorded. `earlier` is a lesson an "
    "earlier run recorded. Do the two teach the same lesson, so that `finding` is "
    "that lesson happening a second time?"
)
CRITERIA = {
    "true": "Both report the same underlying failure or practice, even in different "
    "words, tools or repos: one rule would cover both.",
    "false": "They only share a topic, a tool or vocabulary, or they are about "
    "different steps.",
}
CAP = 56_000  # estimated tokens a request, under Jev's 64k


# --- the committed files ------------------------------------------------------


def load(folder: Path = HERE):
    """(findings, matches by finding index, split by finding index)."""
    lines = (folder / "findings.jsonl").read_text().splitlines()
    finds = [json.loads(x) for x in lines]
    index = {name(f): i for i, f in enumerate(finds)}
    by_rule = collections.defaultdict(list)
    split = {}
    with open(folder / "labels.tsv", newline="") as fh:
        for r in csv.DictReader(fh, delimiter="\t"):
            i = index[r["finding"]]
            split[i] = r["split"]
            for rule in r["rules"].split(","):
                by_rule[rule].append(i)
    match = collections.defaultdict(set)
    for group in by_rule.values():
        for a in group:
            match[a] |= {b for b in group if day(finds[b]) < day(finds[a])}
    return finds, {a: m for a, m in match.items() if m}, split


def name(f: dict) -> str:
    return f"{f['run']}|{','.join(f['ids'])}"


def day(f: dict) -> str:
    return f["run"][:10]


def earlier(finds: list[dict], a: int) -> list[int]:
    return [i for i, f in enumerate(finds) if day(f) < day(finds[a])]


# --- the requests ---------------------------------------------------------------


def _size(x) -> int:
    return len(json.dumps(x, ensure_ascii=False).encode())


def requests(finds: list[dict], a: int):
    """Yield (candidate indexes, state, questions) for each request finding `a` needs."""
    state = {"finding": finds[a]["text"]}
    start = _size(state) / 3 + 300
    ids, questions, size = [], {}, start
    for n, i in enumerate(earlier(finds, a)):
        q = {
            "type": "noul",
            "instructions": {"earlier": finds[i]["text"], "question": QUESTION},
            "criteria": CRITERIA,
        }
        cost = _size(q) / 3 + 8
        if questions and size + cost > CAP:
            yield ids, state, questions
            ids, questions, size = [], {}, start
        ids.append(i)
        questions[f"c{n}"] = q
        size += cost
    yield ids, state, questions


def key(state: dict, questions: dict) -> str:
    text = json.dumps([state, questions], sort_keys=True)
    return hashlib.sha256(text.encode()).hexdigest()


def nouls(finds: list[dict], queries, folder: Path = HERE) -> dict:
    """{pass: {finding: {candidate: noul}}}, each request rebuilt and looked up."""
    cache = {}
    for line in (folder / "cache.jsonl").read_text().splitlines():
        r = json.loads(line)
        assert r["model"] == MODEL
        cache[r["pass"], r["key"]] = r["nouls"]
    out = {1: {}, 2: {}}
    used = set()
    for a in queries:
        for ids, state, questions in requests(finds, a):
            k = key(state, questions)
            for p, scores in out.items():
                values = cache[p, k]
                assert len(values) == len(ids)
                scores.setdefault(a, {}).update(zip(ids, values))
                used.add((p, k))
    assert used == set(cache), "a cached reply no request asks for"
    return out


# --- the free baselines -----------------------------------------------------------

STOP = set(
    "a an and are as at be been before but by can did do does for from had has have "
    "if in into is it its no not of on one only or so than that the their then there "
    "they this to two was were what when which while who with without would".split()
)


def _stem(w: str) -> str:
    for s in ("ings", "ing", "ied", "ies", "ed", "es", "s"):
        if w.endswith(s) and len(w) - len(s) > 3:
            return w[: -len(s)]
    return w


def words(text: str) -> list[str]:
    found = re.findall(r"[a-z][a-z0-9_-]+", text.lower())
    return [_stem(w) for w in found if w not in STOP]


def shared(toks: list, a: int, cands: list[int]) -> dict[int, float]:
    mine = set(toks[a])
    return {i: len(mine & set(toks[i])) for i in cands}


def tfidf(toks: list, a: int, cands: list[int]) -> dict[int, float]:
    df = collections.Counter(w for i in cands for w in sorted(set(toks[i])))

    def vec(ws):
        return {
            w: (1 + math.log(n)) * math.log((len(cands) + 1) / (df[w] + 0.5))
            for w, n in collections.Counter(ws).items()
        }

    def norm(v):
        return math.sqrt(sum(x * x for x in v.values())) or 1

    q = vec(toks[a])
    out = {}
    for i in cands:
        d = vec(toks[i])
        dot = sum(x * d.get(w, 0) for w, x in q.items())
        out[i] = dot / norm(q) / norm(d)
    return out


def bm25(toks: list, a: int, cands: list[int]) -> dict[int, float]:
    df = collections.Counter(w for i in cands for w in sorted(set(toks[i])))
    mean = sum(len(toks[i]) for i in cands) / len(cands)
    out = {}
    for i in cands:
        tf = collections.Counter(toks[i])
        out[i] = 0.0
        for w in sorted(set(toks[a])):  # sorted, so the float sum is the same each run
            if tf[w]:
                idf = math.log(1 + (len(cands) - df[w] + 0.5) / (df[w] + 0.5))
                long = 0.25 + 0.75 * len(toks[i]) / mean
                out[i] += idf * tf[w] * 2.2 / (tf[w] + 1.2 * long)
    return out


# --- the comparison -----------------------------------------------------------------


def rank(scores: dict[int, float], match: set[int]) -> float:
    """The best match's rank. A tie takes its average place."""
    best = max(scores[m] for m in match)
    above = sum(v > best for v in scores.values())
    return above + (sum(v == best for v in scores.values()) + 1) / 2


def sign(won: int, lost: int) -> float:
    n = won + lost
    tail = sum(math.comb(n, i) for i in range(min(won, lost) + 1))
    return min(1.0, 2 * tail / 2**n) if n else 1.0


def compare(folder: Path = HERE) -> dict:
    finds, match, split = load(folder)
    queries = sorted(match)
    toks = [words(f["text"]) for f in finds]
    asked = nouls(finds, queries, folder)
    ranks = collections.defaultdict(dict)
    for a in queries:
        cands = earlier(finds, a)
        plain = bm25(toks, a, cands)
        mean = {i: (asked[1][a][i] + asked[2][a][i]) / 2 for i in cands}
        first = set(sorted(plain, key=plain.get, reverse=True)[:50])
        arms = {
            "shared": shared(toks, a, cands),
            "tfidf": tfidf(toks, a, cands),
            "bm25": plain,
            "noul": mean,
            "pass 1": asked[1][a],
            "pass 2": asked[2][a],
            "noul on bm25's 50": {i: v if i in first else -1 for i, v in mean.items()},
        }
        for arm, scores in arms.items():
            ranks[arm][a] = rank(scores, match[a])
    out = {}
    groups = {
        "later": ("new", "existing"),
        "later, new rule": ("new",),
        "seed": ("seed",),
    }
    for label, kinds in groups.items():
        qs = [a for a in queries if split[a] in kinds]
        hit = {arm: {a for a in qs if r[a] <= 3} for arm, r in ranks.items()}
        won, lost = len(hit["noul"] - hit["bm25"]), len(hit["bm25"] - hit["noul"])
        chance = 0.0
        for a in qs:
            n = len(earlier(finds, a))
            chance += 1 - math.comb(n - len(match[a]), 3) / math.comb(n, 3)
        out[label] = {
            "findings": len(qs),
            "pairs": sum(len(match[a]) for a in qs),
            "chance": round(chance, 1),
            "first three": {arm: len(h) for arm, h in hit.items()},
            "noul only": won,
            "bm25 only": lost,
            "sign_p": round(sign(won, lost), 2),
        }
    moves = sorted(
        round(abs(v - asked[2][a][i]), 2)
        for a, scores in asked[1].items()
        for i, v in scores.items()
    )
    out["noise"] = {
        "asked twice": len(moves),
        "p90_move": moves[int(0.9 * len(moves))],
        "max_move": moves[-1],
    }
    return out


def blind(folder: Path = HERE) -> dict:
    """Findings with a match in each method's first three, by the blind judges' labels."""
    with open(folder / "blind.tsv", newline="") as fh:
        rows = list(csv.DictReader(fh, delimiter="\t"))

    def yes(col, val="1"):
        return [r["judged"] == "yes" for r in rows if r[col] == val]

    def hits(col, ok):
        return {r["finding"] for r in rows if r[col] == "1" and ok(r)}

    out = {
        "random": [sum(yes("random")), len(yes("random"))],
        "cited": [sum(yes("cited")), len(yes("cited"))],
    }
    tests = {
        "judged": lambda r: r["judged"] == "yes",
        "judged or cited": lambda r: r["judged"] == "yes" or r["cited"] == "1",
    }
    for label, ok in tests.items():
        b, n = hits("bm25", ok), hits("noul", ok)
        out[label] = {
            "bm25": len(b),
            "noul": len(n),
            "sign_p": round(sign(len(n - b), len(b - n)), 2),
        }
    return out


# --- mining: the logs at COMMIT --------------------------------------------------

CITE = re.compile(
    r"\(((?:(?:368-)?F?\d+[a-z]?)(?:(?:, | and |–)(?:F?\d+[a-z]?))*)((?:;|, )[^()]*)?\)"
)
ITEM = re.compile(r"^(?:- )?(?:\*\*)?(?:([A-Z]{0,2}\d+)[.:])\s*(.*)")
TOP = re.compile(r"^(- |\d+\. |\*\*[A-Z]?\d*\.?)")
RUN = (
    r"(?:replicator|broker|watcher|status|notifier|archiver|processor|private-library"
    r"|power-map|private-\w+)"
)
# Text that names the earlier finding outright, which would give the match away.
POINTER = re.compile(
    r"\((?:[^()]*\b(?:second run|repeated|extends)\b[^()]*)\)"
    r"|Per the same status run's S\d+, "
    r"|\b(?:Same pattern as|This is the second)[^.]*\."
    r"|" + RUN + r"'s (?:H|S|F)\d+(?: and " + RUN + r"'s (?:H|S|F)\d+)?"
    r"|\(?watcher F60\)?|\bbroker 154\b",
    re.I,
)


def _git(*args: str) -> str:
    top = HERE.parents[3]
    r = subprocess.run(["git", "-C", str(top), *args], capture_output=True, text=True)
    if r.returncode:
        raise SystemExit(f"git {args[0]} failed: {r.stderr.strip()}")
    return r.stdout


def _blocks(lines: list[str]) -> list[str]:
    """Each top-level list item or paragraph, joined with its continuation lines."""
    out = []
    for line in lines:
        if not line.strip():
            continue
        if not out or TOP.match(line) or not line.startswith(" "):
            out.append([])
        out[-1].append(line.strip())
    return [" ".join(b) for b in out]


def entry(text: str) -> dict[str, tuple[int, str]]:
    """{finding id: (0 from a findings section, else 1; its text)}."""
    found = {}
    for n, section in enumerate(re.split(r"^### ", text, flags=re.M)):
        head, *lines = section.split("\n")
        first = n == 0 or head.startswith(("Finding", "Addendum", "Afterwards"))
        pri = 0 if first else 1
        pre = "add-" if n and head.startswith("Addendum") else ""
        for b in _blocks(lines):
            if b.startswith("|"):
                continue
            m = ITEM.match(b)
            year = m and m[1].isdigit() and len(m[1]) == 4
            if m and not year and not (n and head.startswith("Rules this run")):
                k = pre + m[1]
                if k not in found or found[k][0] > pri:
                    found[k] = (pri, m[2])
                continue
            unnumbered = n and head.startswith("Finding") and b.startswith("- **")
            if unnumbered and not CITE.search(b):
                found[f"u{len(found)}"] = (0, b[2:])
                continue
            # Older entries cite the numbers after each sentence: "... (45, 61)".
            start = pos = 2 if b.startswith("- ") else 0
            for c in CITE.finditer(b):
                seg = b[pos : c.start()].strip(" .")
                if len(seg) < 15:
                    seg = b[start : c.start()].strip(" .")
                pos = c.end()
                if "–" in c[1]:
                    continue
                for k in re.findall(r"(?:368-)?F?\d+[a-z]?", c[1]):
                    old = found.get(k)
                    longer = old and old[0] == pri and pri and len(old[1]) < len(seg)
                    if not old or old[0] > pri or longer:
                        found[k] = (pri, seg)
                while pos < len(b) and b[pos] in ". ;,":
                    pos += 1
    return found


def rules(text: str) -> list[tuple[str, list]]:
    """[(headline, [(run, note)])] for each promoted rule."""
    body = text.split("## Rules promoted into the skill")[1]
    out = []
    for line in body.split("## Adding an entry")[0].split("\n"):
        if not line.startswith("- "):
            continue
        dated = r"(\d{4}-\d\d-\d\d) ([a-z][\w-]*)"
        noted = dated + r"(?: \(((?:[^()]|\([^()]*\))*)\))?"
        cites = [(f"{m[1]}-{m[2]}", m[3]) for m in re.finditer(noted, line)]
        after = re.finditer(r"after " + dated + r" (\d+)\)", line)
        cites += [(f"{m[1]}-{m[2]}", m[3]) for m in after]
        setup = re.finditer(r"watcher#368 set-up \(([^)]*)\)", line)
        cites += [("2026-10-11-watcher", m[1]) for m in setup]
        bold = re.match(r"- .*?\*\*(.*?)\*\*", line)
        head = re.sub(r"\W+", " ", (bold[1] if bold else line).lower())
        out.append((head[:45], cites))
    return out


def resolve(entries: dict, run: str, note: str | None) -> list[str]:
    """The finding ids a rule's citation names, those its entry holds."""
    if note is None or run not in entries:
        return []
    note = re.sub(r"#\d+|after \d{4}-\d\d-\d\d.*|from day 1", "", note)
    token = r"addendum \d+|368-F\d+|\b[A-Z]{1,2}\d+\b|\b\d+\b(?! ?h\b)"
    out = []
    for t in re.findall(token, note):
        if t.startswith("addendum"):
            t = "add-" + t.split()[1]
        elif t.startswith("368-F") and run == "2026-11-11-watcher":
            t = t[5:]
        out.append(t)
    return [t for t in out if t in entries[run]]


def _clean(text: str) -> str:
    text = re.sub(r"\*\*|`", "", text)
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"\*Note on landing.*", "", text)
    return POINTER.sub("", text.strip(" *"))


def build(out: Path) -> None:
    log = REFS + "process-log/2026/"
    names = _git("ls-tree", "--name-only", COMMIT, log).split()
    entries = {
        Path(n).stem: entry(_git("show", f"{COMMIT}:{n}"))
        for n in sorted(names)
        if Path(n).name.startswith("2")
    }
    units, where = {}, {}
    for run, found in entries.items():
        for k, (_pri, text) in found.items():
            unit = (run, _clean(text))
            units.setdefault(unit, []).append(k)
            where[run, k] = unit
    # When each rule, and each citation under it, first appeared.
    root = REFS + "process-log.md"
    shas = ["log", "--reverse", "--topo-order", "--no-merges", "--format=%H"]
    rule_at, cite_at = {}, {}
    for n, sha in enumerate(_git(*shas, COMMIT, "--", root).split()):
        text = _git("show", f"{sha}:{root}")
        if "## Rules promoted into the skill" not in text:
            continue
        for head, cites in rules(text):
            rule_at.setdefault(head, n)
            for run, note in cites:
                for k in resolve(entries, run, note):
                    cite_at.setdefault((head, where[run, k]), n)
    cited = collections.defaultdict(set)
    fresh = collections.defaultdict(bool)
    for n, (head, cites) in enumerate(rules(_git("show", f"{COMMIT}:{root}")), 1):
        group = {where[r, k] for r, note in cites for k in resolve(entries, r, note)}
        for u in group:
            cited[u].add(n)
            if any(v[0][:10] < u[0][:10] for v in group):
                fresh[u] |= cite_at[head, u] <= rule_at[head]
    out.mkdir(parents=True, exist_ok=True)
    with open(out / "findings.jsonl", "w") as fh:
        for (run, text), ids in units.items():
            row = {"run": run, "ids": ids, "text": text}
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    with open(out / "labels.tsv", "w") as fh:
        fh.write("finding\trules\tsplit\n")
        for u, ids in units.items():
            if u in cited:
                seed = u[0][:10] <= LAST_SEED
                split = "seed" if seed else "new" if fresh[u] else "existing"
                nums = ",".join(map(str, sorted(cited[u])))
                fh.write(f"{u[0]}|{','.join(ids)}\t{nums}\t{split}\n")


def main(argv: list[str]) -> int:
    if argv in (["--help"], ["-h"]):
        print(__doc__)
    elif len(argv) == 2 and argv[0] == "build":
        build(Path(argv[1]))
    elif argv == ["compare"]:
        print(json.dumps({**compare(), "blind": blind()}, indent=2))
    else:
        print("usage: mine.py build OUTDIR | compare | --help", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
