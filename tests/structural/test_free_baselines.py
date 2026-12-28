"""#446's and #445's free baselines replay to the numbers they were decided on.

Not pinned: `decay-score` and `cross-score`, which read other repos' clones and
this repo's full history. A shallow clone holds neither.
"""

from __future__ import annotations

import hashlib
import importlib.util
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
FB_DIR = REPO_ROOT / "tests" / "fixtures" / "free-baselines"
sys.dont_write_bytecode = True


@pytest.fixture(scope="module")
def fb():
    spec = importlib.util.spec_from_file_location(
        "free_baselines", FB_DIR / "baselines.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_committed_files_are_the_ones_measured():
    want = {
        "claims.jsonl": "1256ebfc0deb",
        "cross-repo.tsv": "92f98655dc2b",
        "pairs.tsv": "018281cbeb60",
        "windows.tsv": "c29dc2483cee",
    }
    have = {n: hashlib.sha256((FB_DIR / n).read_bytes()).hexdigest()[:12] for n in want}
    assert have == want


def test_every_pair_is_a_scored_claim_or_cites_nothing(fb):
    claims = {c["sha"] for c in map(fb.json.loads, (FB_DIR / "claims.jsonl").open())}
    missing = [p for p in fb.table("pairs.tsv") if fb.sha(p["text"]) not in claims]
    assert [p["issue"] for p in missing if any(fb.cites(p["text"]))] == []


def test_no_plain_match_reaches_the_bar_446_set(fb):
    """At least 70% of the facts, fixed before scoring. (caught, median false, all false)"""
    got = fb.decay_report()
    assert (got["facts"], got["lines"], got["other claims"]) == (
        (62, 29),
        (20, 10),
        1011,
    )
    assert got["methods"] == {
        "path": (22, 2, 110),
        "name": (27, 3, 207),
        "either": (42, 5, 292),
        "both": (8, 0, 6),
        "gone": (8, 0, 7),
        "bm25 top 5": (27, 4, 229),
        "bm25 top 10": (40, 9, 459),
        # Past the bar only by flagging 784 of the 1,011 claims nobody reported.
        "bm25 top 20": (54, 16, 784),
    }


def test_the_hunks_show_the_break_for_about_half(fb):
    got = fb.decay_report()
    assert got["shown"] == {"yes": 33, "maybe": 3, "no": 26}
    assert got["line tracking"] == {"yes": 18, "no": 2}


def test_the_regex_without_a_verb_reaches_the_bar_445_set(fb):
    """At least three quarters of the positives, fixed before scoring."""
    assert fb.cross_report() == {
        "positives": 18,
        "text withheld": 6,
        "undated": 15,
        "undated, present verb": 13,
    }


def test_a_date_or_a_shape_is_not_flagged(fb):
    assert fb.undated("every cohort repo runs the hermetic gate")
    assert fb.undated("power-map's sensor keeps its own hold")
    assert not fb.undated(
        "observed 2026-09-24, not re-verified: two of thirteen kept one"
    )
    assert not fb.undated("a consumer may keep a one-file `scripts/` holding a wrapper")
