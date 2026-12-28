"""deploying-releases' copied drift test follows what a counted script sources (#894).

``assets/drift/test_deploy_drift.py`` read the units and never opened the shell
scripts they run. replicator's unit runs ``check_redis_floor.sh``, which sources
``rcli.sh``. With ``rcli.sh`` declared as not run, every test passed, and a
merged change to it would never have alerted (CannObserv/replicator#438).

What this file pins:

- each shell script ``runtime_paths`` counts is read, and every file it sources
  from the release must count too, through the chain. A file at the release's
  root is one of them;
- a ``source`` is read only where a command starts, and never in a comment line
  or a heredoc, where a usage text names one. Prose in a string can still match
  (power-map's failed replicator's own version of this test), so a match counts
  only when it names a file in the release. A scan that followed the shell's
  quoting lost its place in 3 of this repo's scripts and missed every source;
- a line whose file can't be worked out is silent, as ``drift.md`` says. A
  warning would fail a repo whose pytest makes warnings errors, as usa-wa's does.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

from tests.structural.deploying_releases_rig import SKILL
from tests.structural.test_deploying_releases_drift import (
    TEST_DEST,
    _count,
    _declare,
    consumer,
    run_tests,
)
from tests.structural.test_deploying_releases_drift_dirs import (
    DIRECTORIES,
    ENTRIES,
    _edit,
    _write,
    failed,
    passes,
)

SOURCED = "test_every_script_a_counted_script_sources_counts"
FLOOR = """#!/usr/bin/env bash
set -euo pipefail
HERE="${BASH_SOURCE[0]%/*}"
if ! . "${HERE}/rcli.sh"; then
  exit 0
fi
"""


@pytest.fixture
def acme(tmp_path) -> Path:
    return consumer(tmp_path)


@pytest.fixture(scope="module")
def copied(tmp_path_factory):
    """The copied test as a module, loaded from a consumer that holds it."""
    repo = consumer(tmp_path_factory.mktemp("copied"))
    spec = importlib.util.spec_from_file_location("copied_drift", repo / TEST_DEST)
    module = importlib.util.module_from_spec(spec)
    before = sys.dont_write_bytecode, sys.modules.get("deploy_drift")
    try:
        spec.loader.exec_module(module)
    finally:
        # The copy registers its own deploy_drift, and turns bytecode off.
        sys.dont_write_bytecode = before[0]
        if before[1] is not None:
            sys.modules["deploy_drift"] = before[1]
    return module


# --- the consumer's run ------------------------------------------------------


def test_a_sourced_script_declared_as_not_run_fails_until_it_counts(acme):
    """The issue's fixture: the directory test takes not_run's word for it."""
    _write(acme, "scripts/check_redis_floor.sh", FLOOR)
    _write(acme, "scripts/rcli.sh", "rcli() { :; }\n")
    _count(acme, "scripts/check_redis_floor.sh")
    _declare(acme, "scripts/rcli.sh", "a dev shell helper")
    result = run_tests(acme)
    assert failed(result) == {SOURCED}, result.stdout
    assert "scripts/rcli.sh" in result.stdout
    assert "scripts/check_redis_floor.sh" in result.stdout, "names who sources it"
    _count(acme, "scripts/rcli.sh")
    assert failed(run_tests(acme)) == {ENTRIES}, "its entry now excuses nothing"
    _edit(acme / "pyproject.toml", '"scripts/rcli.sh" = "a dev shell helper"\n', "")
    passes(acme)


def test_the_chain_is_followed_past_a_script_that_does_not_count(acme):
    """One run names every link, a library with no suffix or shebang too."""
    _write(acme, "bin/start", "#!/bin/sh\n. lib/env\n")
    _write(acme, "lib/env", '. "$(dirname "$0")/../lib/log.sh"\n')
    _write(acme, "lib/log.sh", "log() { :; }\n")
    _count(acme, "bin/*")
    _declare(acme, "lib", "wrongly")
    result = run_tests(acme)
    assert failed(result) == {SOURCED}, result.stdout
    assert "'lib/env':" in result.stdout and "'lib/log.sh'" in result.stdout
    _count(acme, "lib/env")
    result = run_tests(acme)
    assert failed(result) == {SOURCED}, result.stdout
    assert "'lib/env':" not in result.stdout and "'lib/log.sh'" in result.stdout


def test_a_sourced_file_at_the_root_must_count(acme):
    """The directory test never asks about a file there."""
    _write(acme, "bin/start.sh", '. "$(dirname "$0")/../defaults.env"\n')
    _write(acme, "defaults.env", "A=1\n")
    _count(acme, "bin/*")
    result = run_tests(acme)
    assert failed(result) == {SOURCED}, result.stdout
    assert "'defaults.env'" in result.stdout
    _count(acme, "defaults.env")
    passes(acme)


def test_a_line_that_names_no_file_in_the_release_passes_in_silence(acme):
    """A path in a variable, one built at run time, one outside the release, an
    untracked .env, and a script that isn't counted."""
    _write(
        acme,
        "scripts/run.sh",
        '#!/bin/bash\n. "$HOOKS"\n. "$HERE/$name.sh"\n. /etc/os-release\n'
        'source ../../outside.sh\n[ -f .env ] && . "$ROOT/.env"\n'
        "cat <<EOF\n  source scripts/dev.sh\nEOF\n",
    )
    _write(acme, "scripts/dev.sh", ". scripts/other.sh\n")
    _write(acme, "scripts/other.sh")
    _write(acme, ".gitignore", ".env\n")
    _write(acme, ".env", "A=1\n")
    _count(acme, "scripts/run.sh")
    _declare(acme, "scripts/dev.sh", "a developer's")
    _declare(acme, "scripts/other.sh", "a developer's")
    result = run_tests(acme, "-W", "error::UserWarning")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "warning" not in result.stdout


def test_a_file_sourced_by_its_path_on_the_host_must_count(acme):
    _write(acme, "bin/start.sh", ". /srv/acme/live/lib/env.sh\n")
    _write(acme, "lib/env.sh")
    _count(acme, "bin/*")
    _declare(acme, "lib", "wrongly")
    assert failed(run_tests(acme)) == {SOURCED}


def test_a_directory_nobody_decided_on_is_asked_about_once_by_each_rule(acme):
    _write(acme, "bin/start.sh", ". lib/env.sh\n")
    _write(acme, "lib/env.sh")
    _count(acme, "bin/*")
    assert failed(run_tests(acme)) == {SOURCED, DIRECTORIES}


# --- what is read as a source ------------------------------------------------


@pytest.mark.parametrize(
    ("text", "want"),
    [
        # replicator's cases, from its own test.
        ('. "${HERE}/rcli.sh"', ["${HERE}/rcli.sh"]),
        ('if ! . "${HERE}/rcli.sh"; then', ["${HERE}/rcli.sh"]),
        ("source scripts/rcli.sh", ["scripts/rcli.sh"]),
        ("  . a.sh; . b.sh && source c.sh", ["a.sh", "b.sh", "c.sh"]),
        ("(. a.sh)", ["a.sh"]),
        ("case $x in y) . a.sh ;; esac", ["a.sh"]),
        ("x=`. a.sh`", ["a.sh"]),
        ("command . a.sh || builtin source b.sh", ["a.sh", "b.sh"]),
        ('. "$(dirname "$0")/a.sh"', ["$(dirname $0)/a.sh"]),
        ('. "$HERE"/a.sh', ["$HERE/a.sh"]),
        ("#   . scripts/rcli.sh", []),
        ("find . -name x", []),
        ('echo "see the source of it"', []),
        # Where a command starts.
        ("f() { . a.sh; }", ["a.sh"]),
        ("for x in 1; do . a.sh; done", ["a.sh"]),
        ("[ -r a.sh ] && . a.sh arg # . b.sh", ["a.sh"]),
        ("echo source a.sh", []),
        (". `dirname $0`/a.sh", ["`dirname $0`/a.sh"]),
        # Inside a substitution, quoted or not.
        ('x="$(. a.sh && echo "$X")"', ["a.sh"]),
        (
            '. "$(cd "$(dirname "$0")" && pwd)/a.sh"',
            ["$(cd $(dirname $0) && pwd)/a.sh"],
        ),
        # Prose in a string: matched, and it names no file in a release.
        ('die "no such file\nsource Leave it\n"', ["Leave"]),
        ("jq 'map(select(. as $s | $s))' x", ["as"]),
        # A usage text, and what follows it.
        ("cat <<EOF\n. a.sh\nEOF\n. b.sh", ["b.sh"]),
        ("cat <<-'EOF' >&2\n\t. a.sh\n\tEOF\n. b.sh", ["b.sh"]),
        ("cat <<EOF\nit's\nEOF\n. b.sh", ["b.sh"]),
        # Not a heredoc, so the rest of the file is still read (CR 6466).
        ("# cat <<EOF\n. a.sh\ncat <<EOF\n. b.sh\nEOF", ["a.sh"]),
        ("grep x <<<word\n. a.sh", ["a.sh"]),
        ("((n = 1 << bits))\n. a.sh", ["a.sh"]),
        # Quoting that a scan following it gets wrong: nested, and a # in a word.
        ('a "${x:+"${x}"}" "it\'s"\n. "$D/a.sh"', ["$D/a.sh"]),
        ('n=${#a[@]}; . a.sh; echo a#b; . "${0%/*}/b.sh"', ["a.sh", "${0%/*}/b.sh"]),
    ],
)
def test_a_source_is_read_only_where_a_command_starts(copied, text, want):
    assert copied.sourced(text) == want


def test_an_unclosed_quote_is_read_in_a_moment(copied):
    """A pattern that backtracks would take minutes over a long script."""
    assert copied.sourced('echo "' + "$(a) $(b " * 2000) == []


# --- which file it is --------------------------------------------------------


@pytest.mark.parametrize(
    ("word", "want"),
    [
        ("${HERE}/env.sh", "scripts/env.sh"),
        ("$(dirname $0)/env.sh", "scripts/env.sh"),
        ("`dirname $0`/env.sh", "scripts/env.sh"),
        ("$(cd $(dirname $0) && pwd)/env.sh", "scripts/env.sh"),
        ("$ROOT/scripts/env.sh", "scripts/env.sh"),
        ("$ROOT/lib/log.sh", "lib/log.sh"),
        ("$HERE/../lib/log.sh", "lib/log.sh"),
        ("scripts/env.sh", "scripts/env.sh"),
        ("./env.sh", "scripts/env.sh"),  # after a cd to its own directory
        ("lib/log.sh", "lib/log.sh"),
        ("/srv/acme/live/lib/log.sh", "lib/log.sh"),
        ("$HOOKS", None),
        ("$HERE/$name.sh", None),
        ("${HERE}env.sh", None),
        ("/etc/os-release", None),
        ("/scripts/env.sh", None),
        ("$HERE/gone.sh", None),
        ("../../env.sh", None),
        ("~/env.sh", None),
    ],
)
def test_the_file_is_looked_up_beside_the_script_and_up_to_the_root(copied, word, want):
    files = {"scripts/run.sh", "scripts/env.sh", "lib/log.sh"}
    assert copied.source_file("scripts/run.sh", word, files) == want


def test_a_literal_path_is_the_roots_first_and_a_variables_the_scripts(copied):
    """A unit starts a script in the release's root; ${HERE} is its directory."""
    files = {"scripts/run.sh", "scripts/env.sh", "env.sh"}
    assert copied.source_file("scripts/run.sh", "env.sh", files) == "env.sh"
    assert copied.source_file("scripts/run.sh", "$D/env.sh", files) == "scripts/env.sh"


# --- what the docs say -------------------------------------------------------


def test_drift_md_names_what_is_still_left_to_do_by_hand():
    text = (SKILL / "references" / "drift.md").read_text()
    for said in ("bash x.sh", "imports", "passes in silence", "#894"):
        assert said in text, said
