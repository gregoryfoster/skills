"""patching-hosts: the evidence redaction's oracle, committed (#739).

patching_hosts_oracle.py generates the corpora every patching-hosts set since
#726 has measured quote_line against. Each is pinned here by its digest, so
a later set measures against the same bytes, and a change to a generator is
a change to this file. The eighth set's four (726, 731, f96, f96b) are
byte-identical to the files it measured with.

Two corpora run here, through probe.sh as it stands: #726's, and the exec
form's (#739). In each, the records whose secret still shows are pinned as
accepted, by number, in patching_hosts_oracle_accepted.json
(PATCHING_HOSTS_REGEN_ORACLE=1 rewrites it; run it without -n). A record that shows a secret beyond those fails (shows
again); one that no longer shows one fails too, so the pin comes down with
the fix. The rest (731, f96, f96b, fl) take minutes of CPU, and a set runs
them from patching_hosts_oracle.py, against its base.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from tests.structural import patching_hosts_oracle as oracle
from tests.structural.patching_hosts_rig import SKILL

DIGESTS = {
    "726": "4823e723ad518a7a589368293e1039eb81708ac95e3289788a799a70fbc76a49",
    "731": "db6026562760338d1201383d67680cc866a4a0164b5b4c8c9ff50b3878ceac3f",
    "f96": "9042eccefefd5051824a0dd462d03279477326a4a23e2d1f4baef04698771bdf",
    "f96b": "d7df50ddfd9685f6de577d7a79267ab9d9e2aeecefeeb64875beece3af257a58",
    "739": "88ac75f245eacabc70a09909f213937e8dd0fcb6618e359969a5d59bbfbf7576",
    "fl": "32e5ca81c5682d0844474b4db63ce59902f845ef028cf0073c4344fbe52b782b",
}


@pytest.mark.parametrize("name", oracle.CORPORA)
def test_each_corpus_is_the_bytes_its_digest_pins(name):
    assert oracle.digest(name) == DIGESTS[name]


def test_the_corpora_s_sizes_are_the_eighth_set_s():
    assert [len(oracle.corpus(n)) for n in ("726", "731", "f96", "f96b")] == [
        2297,
        53352,
        96000,
        96000,
    ]


def _shown(name: str) -> dict[int, str]:
    recs = oracle.corpus(name)
    out = oracle.run_lines(SKILL.parents[1], [t for _, t in recs], jobs=2)
    return {
        i: t for i, ((k, t), q) in enumerate(zip(recs, out)) if +oracle._shown(k, q)
    }


ACCEPTED = Path(__file__).with_name("patching_hosts_oracle_accepted.json")
REGEN = "PATCHING_HOSTS_REGEN_ORACLE"


def _ranges(ids: list[int]) -> str:
    """1,2,3,5 -> "1-3,5"."""
    runs: list[list[int]] = []
    for i in sorted(ids):
        if runs and i == runs[-1][1] + 1:
            runs[-1][1] = i
        else:
            runs.append([i, i])
    return ",".join(f"{a}-{b}" if a != b else str(a) for a, b in runs)


def _ids(ranges: str) -> set[int]:
    out: set[int] = set()
    for r in filter(None, ranges.split(",")):
        a, _, b = r.partition("-")
        out.update(range(int(a), int(b or a) + 1))
    return out


@pytest.mark.parametrize("name", ["726", "739"])
def test_only_the_accepted_records_show_a_secret(name):
    shown = _shown(name)
    pinned = json.loads(ACCEPTED.read_text())
    if os.environ.get(REGEN) == "1":
        pinned[name] = _ranges(list(shown))
        ACCEPTED.write_text(json.dumps(pinned, indent=1, sort_keys=True) + "\n")
    accepted = _ids(pinned[name])
    lines = oracle.corpus(name)
    again = {i: t for i, t in shown.items() if i not in accepted}
    hidden = {i: lines[i][1] for i in accepted - set(shown)}
    assert not again, f"shows again: {again}"
    assert not hidden, f"now hidden, take them from the pin ({REGEN}=1): {hidden}"
