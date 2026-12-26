"""#444's committed set replays offline to the numbers it closed on.

The set asks which earlier process-log findings a new one repeats. Its requests
come to about 32 MB, so they aren't committed as a `set.jsonl` and
`typesafe-eval.py` doesn't replay it. `mine.py` rebuilds each request from
`findings.jsonl` instead, and its sha256 must be a key in the cache. So a
reworded question, an edited finding or a reordered candidate fails here.

Not pinned: the mining. `mine.py build` reads the logs at a named commit
through git, which a shallow clone may not hold.
"""

from __future__ import annotations

import collections
import hashlib
import importlib.util
import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
LR_DIR = REPO_ROOT / "tests" / "fixtures" / "typesafe-eval" / "log-recurrence"
sys.dont_write_bytecode = True


@pytest.fixture(scope="module")
def mine():
    spec = importlib.util.spec_from_file_location("lr_mine", LR_DIR / "mine.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def got(mine):
    return mine.compare()  # also asserts every cached reply is a rebuilt request


def test_the_committed_files_are_the_ones_measured():
    want = {
        "findings.jsonl": "c740c969a86a",
        "labels.tsv": "f6f07c6c1a42",
        "cache.jsonl": "662e29d19ad0",
        "blind.tsv": "c2f6bceb258c",
    }
    have = {n: hashlib.sha256((LR_DIR / n).read_bytes()).hexdigest() for n in want}
    assert {n: h[:12] for n, h in have.items()} == want


def test_every_request_was_answered_twice_by_the_pin(mine):
    lines = (LR_DIR / "cache.jsonl").read_text().splitlines()
    replies = [json.loads(x) for x in lines]
    assert len(replies) == 524 and {r["model"] for r in replies} == {mine.MODEL}
    passes = collections.defaultdict(set)
    for r in replies:
        passes[r["key"]].add(r["pass"])
    assert len(passes) == 262 and all(p == {1, 2} for p in passes.values())
    assert sum(r["input_tokens"] for r in replies) == 15_757_226


def test_the_noul_does_not_beat_bm25(got):
    """The rule fixed before asking: the later findings, first three, p < 0.05."""
    later = got["later"]
    assert (later["findings"], later["pairs"], later["chance"]) == (62, 182, 1.0)
    assert later["first three"] == {
        "shared": 20,
        "tfidf": 26,
        "bm25": 30,
        "noul": 25,
        "pass 1": 22,
        "pass 2": 24,
        "noul on bm25's 50": 28,
    }
    assert (later["noul only"], later["bm25 only"], later["sign_p"]) == (10, 15, 0.42)


def test_nor_on_the_new_rules_or_the_seed(got):
    pick = {
        k: (v["findings"], v["first three"]["bm25"], v["first three"]["noul"])
        for k, v in got.items()
        if k != "noise"
    }
    assert pick == {
        "later": (62, 30, 25),
        "later, new rule": (48, 22, 18),
        "seed": (79, 38, 27),
    }
    assert got["noise"] == {"asked twice": 48937, "p90_move": 0.03, "max_move": 0.2}


def test_the_blind_check_leans_to_the_noul_short_of_significance(mine):
    assert mine.blind() == {
        "random": [0, 62],
        "cited": [33, 53],
        "judged": {"bm25": 24, "noul": 33, "sign_p": 0.06},
        "judged or cited": {"bm25": 35, "noul": 39, "sign_p": 0.57},
    }


def test_a_tie_takes_its_average_place(mine):
    assert mine.rank({1: 0.9, 2: 0.5, 3: 0.5, 4: 0.1}, {3}) == 2.5
    assert mine.rank({1: 0.9, 2: 0.5}, {1, 2}) == 1


def test_an_older_entrys_numbers_are_read_after_each_sentence(mine):
    text = "## Run\n\n### Findings\n- State the call once, on its line (9). Write later calls there too (75, 76).\n"
    assert mine.entry(text) == {
        "9": (0, "State the call once, on its line"),
        "75": (0, "Write later calls there too"),
        "76": (0, "Write later calls there too"),
    }
