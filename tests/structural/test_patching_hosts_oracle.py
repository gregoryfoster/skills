"""patching-hosts: the evidence redaction's oracle, committed (#739).

patching_hosts_oracle.py generates the corpora every patching-hosts set since
#726 has measured quote_line against. Each is pinned here by its digest, so
a later set measures against the same bytes, and a change to a generator is
a change to this file. The eighth set's four (726, 731, f96, f96b) are
byte-identical to the files it measured with.

Two corpora run here, through probe.sh as it stands: #726's, and the exec
form's (#739). In each, the records whose secret still shows are pinned as
accepted, by number, in patching_hosts_oracle_accepted.json (the module's
``pin`` command rewrites it). A record that shows a secret beyond those fails (shows
again); one that no longer shows one fails too, so the pin comes down with
the fix. The rest (731, f96, f96b, fl) take minutes of CPU, and a set runs
them from patching_hosts_oracle.py, against its base.
"""

from __future__ import annotations

import json

import pytest

from tests.structural import patching_hosts_oracle as oracle
from tests.structural.patching_hosts_rig import SKILL

DIGESTS = {
    "726": "4823e723ad518a7a589368293e1039eb81708ac95e3289788a799a70fbc76a49",
    "731": "db6026562760338d1201383d67680cc866a4a0164b5b4c8c9ff50b3878ceac3f",
    "f96": "9042eccefefd5051824a0dd462d03279477326a4a23e2d1f4baef04698771bdf",
    "f96b": "d7df50ddfd9685f6de577d7a79267ab9d9e2aeecefeeb64875beece3af257a58",
    "739": "9edf683f623b772ce63d7f8e85b9448205be2f481cba2dc9f8381b4aa1070df1",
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


@pytest.mark.parametrize("name", oracle.PINNED)
def test_only_the_accepted_records_show_a_secret(name):
    shown = _shown(name)
    accepted = oracle.ids(json.loads(oracle.ACCEPTED.read_text())[name])
    lines = oracle.corpus(name)
    again = {i: t for i, t in shown.items() if i not in accepted}
    hidden = {i: lines[i][1] for i in accepted - set(shown)}
    pin = "python -m tests.structural.patching_hosts_oracle pin ."
    assert not again, f"shows again: {again}"
    assert not hidden, f"now hidden, take them from the pin ({pin}): {hidden}"


def test_a_broken_tree_fails_rather_than_reads_as_a_result(tmp_path):
    # A library missing a function the last pass calls: the line read as
    # one with nothing to hide (CR 3514).
    scripts = tmp_path / "skills" / "patching-hosts" / "scripts"
    scripts.mkdir(parents=True)
    src = SKILL / "scripts"
    (scripts / "probe.sh").write_text((src / "probe.sh").read_text())
    lib = (src / "_probe-lib.sh").read_text()
    (scripts / "_probe-lib.sh").write_text(lib.replace("secret_named() {", "gone() {"))
    with pytest.raises(RuntimeError, match="command not found"):
        oracle.run_lines(tmp_path, ['command: ["redis-cli","--requirepass","x"]'])


def test_the_pin_s_ranges_read_back():
    assert oracle.ranges([5, 1, 2, 3, 9, 10]) == "1-3,5,9-10"
    assert oracle.ids("1-3,5,9-10") == {1, 2, 3, 5, 9, 10}
    assert oracle.ids("") == set()
