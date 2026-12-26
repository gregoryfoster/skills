"""Preflight names the install scripts allowScripts has not reviewed (#606,
#679), in the pin and in npx's cache tree the session's server runs from.

npm 11.20 added allowScripts. npm 11 still RUNS a dependency's install script
it has not reviewed — `npm install` warns after, `npm exec` says nothing — and
npm 12 BLOCKS it, npx again without a word (measured on 11.20.0, 11.21.3 and
12.2.3, 2026-12-03). At socraticode 1.16.2 that is 18 packages, every one
transitive: sixteen `@ast-grep/lang-*`, `@parcel/watcher` and
`tree-sitter-gdscript`. The parsers and the watcher load prebuilds where the
platform has one; a blocked script on a platform without one loses that
parser or the watcher with no error anywhere.

So preflight reads `npm install-scripts ls --json` in the pin and in the
session's npx tree, and names what is pending, as a warning: nothing is
approved, and no host that passes today fails. Measured on npm 11.20.0
(2026-11-17), the shapes these fakes copy:

- `ls` exits 0 whether or not anything is pending, so the JSON decides;
- `{"allowScripts": [{"name", "changes": [{"key", "change": "pending"}]}]}`,
  and `{"allowScripts": []}` when clean, or after `deny --all`;
- npm 11.5.2 answers `Unknown command: "install-scripts"` and exits 1.

The block is run alone, as `test_socraticode_session_pin.py` runs
launch-pins, with a fake `npm` on PATH and the real `node` that parses it.
"""

import hashlib
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

SKILL = Path(__file__).resolve().parents[2] / "skills" / "init-socraticode"
PREFLIGHT = SKILL / "scripts" / "preflight.sh"
HOST_MEMORY = SKILL / "references" / "host-memory.md"
PRODUCTION = SKILL / "references" / "production-memory.md"

BLOCK = "pin-install-scripts"

requires_node = pytest.mark.skipif(
    shutil.which("node") is None, reason="node is required to parse npm's JSON"
)

# The 1.16.2 pin's pending set, as `npm install-scripts ls` listed it.
AST_GREP = [
    "bash", "c", "cpp", "csharp", "dart", "elixir", "go", "java", "kotlin",
    "lua", "php", "python", "ruby", "rust", "scala", "swift",
]  # fmt: skip
PENDING = [f"@ast-grep/lang-{x}@0.0.7" for x in AST_GREP] + [
    "@parcel/watcher@2.6.0",
    "tree-sitter-gdscript@6.1.0",
]


def _listing(keys: list[str]) -> str:
    def name(key: str) -> str:
        return key.rsplit("@", 1)[0]

    return json.dumps(
        {
            "allowScripts": [
                {"name": name(k), "changes": [{"key": k, "change": "pending"}]}
                for k in keys
            ]
        },
        indent=2,
    )


def _block() -> str:
    body = PREFLIGHT.read_text()
    start = body.index(f"# >>> {BLOCK}\n")
    end = body.index(f"# <<< {BLOCK}\n")
    return body[start:end]


def _helpers() -> str:
    """pass/fail/warn/hint, and version_ge — what the block calls."""
    body = PREFLIGHT.read_text()
    lines = [
        ln for ln in body.splitlines() if re.match(r"^(pass|fail|warn|hint)\(\) \{", ln)
    ]
    m = re.search(r"^version_ge\(\) \{\n.*?^\}\n", body, re.S | re.M)
    assert m, "preflight.sh no longer defines version_ge()"
    return "\n".join(lines) + "\n" + m.group(0)


def _fake_npm(
    tmp_path: Path,
    version: str,
    stdout: str = "",
    rc: int = 0,
    stderr: str = "",
) -> Path:
    """An `npm` that logs its argv, prints `version` for --version, and answers
    `install-scripts ...` with `stdout`/`stderr`/`rc`; npm below 11.20 does not
    know the command, as the real 11.5.2 does not."""
    binv = tmp_path / "bin"
    binv.mkdir()
    (tmp_path / "out.json").write_text(stdout)
    (tmp_path / "err.txt").write_text(stderr)
    older = version.startswith(("10.", "11.5.", "11.19."))
    script = f"""#!/bin/sh
printf '%s\\n' "$*" >> "{tmp_path}/npm.log"
if [ "$1" = "--version" ]; then echo "{version}"; exit 0; fi
if [ "$1" = "config" ]; then
  [ ! -f "{tmp_path}/cache.txt" ] || cat "{tmp_path}/cache.txt"; exit 0
fi
if [ "$1" = "install-scripts" ]; then
  cat >/dev/null
  if [ {"1" if older else "0"} = 1 ]; then
    echo 'Unknown command: "install-scripts"' >&2; exit 1
  fi
  prefix=""; prev=""
  for a in "$@"; do [ "$prev" = "--prefix" ] && prefix="$a"; prev="$a"; done
  if [ -n "$prefix" ] && [ -f "$prefix/.fake-ls.json" ]; then
    cat "$prefix/.fake-ls.json"; exit 0
  fi
  cat "{tmp_path}/out.json"; cat "{tmp_path}/err.txt" >&2; exit {rc}
fi
exit 0
"""
    npm = binv / "npm"
    npm.write_text(script)
    npm.chmod(0o755)
    return binv


def _run(
    tmp_path: Path,
    binv: Path | None,
    pin_ver: str = "1.16.2",
    pin_name: str = "pin",
    session: dict[str, str] | None = None,
):
    """`session` sets what plugin-launch would have: SC_SEEN_SPEC,
    SC_PLUGIN_FIXED, SC_PLUGIN_FLOATS. Unset, the block sees none of them,
    as a host with no plugin definition does. HOME is a scratch directory,
    so the real ~/.npm/_npx is never read."""
    pin = tmp_path / pin_name
    program = (
        "set -euo pipefail\nFAIL=0\n"
        + _helpers()
        + f"SC_PIN_VER={json.dumps(pin_ver)}\nSC_PIN_DIR={json.dumps(str(pin))}\n"
        + "".join(f"{k}={json.dumps(v)}\n" for k, v in (session or {}).items())
        + _block()
        + 'echo "FAIL=$FAIL"\n'
    )
    env = {k: v for k, v in os.environ.items() if not k.startswith("npm_config_")}
    env["HOME"] = str(tmp_path / "home")
    if binv is not None:
        env["PATH"] = f"{binv}{os.pathsep}{env['PATH']}"
    result = subprocess.run(
        [shutil.which("bash") or "/bin/bash", "-c", program],
        capture_output=True,
        text=True,
        timeout=60,
        env=env,
        stdin=subprocess.DEVNULL,
    )
    assert result.returncode == 0, result.stderr
    lines = result.stdout.splitlines()
    assert lines[-1] == "FAIL=0", (
        f"the block set FAIL — a host that passes today must not fail: {lines}"
    )
    log = tmp_path / "npm.log"
    return lines[:-1], (log.read_text().splitlines() if log.exists() else [])


def _warnings(lines: list[str]) -> list[str]:
    return [ln for ln in lines if "•" in ln]


def _npx_tree(
    tmp_path: Path,
    spec: str,
    version: str = "1.16.2",
    listing: str | None = None,
    cache: Path | None = None,
) -> Path:
    """The tree npx installs `spec` into, as libnpmexec names it: the first
    16 hex digits of the spec's sha512, under <cache>/_npx (#332, #679).
    `listing` is what the fake npm's `install-scripts ls` answers for it."""
    cache = cache or tmp_path / "home" / ".npm"
    key = hashlib.sha512(spec.encode()).hexdigest()[:16]
    tree = cache / "_npx" / key
    pkg = tree / "node_modules" / "socraticode"
    pkg.mkdir(parents=True)
    (pkg / "package.json").write_text(json.dumps({"version": version}))
    if listing is not None:
        (tree / ".fake-ls.json").write_text(listing)
    return tree


def _reads(log: list[str]) -> list[str]:
    """The --prefix of each `install-scripts ls`, in order."""
    out = []
    for ln in log:
        argv = ln.split(" ")
        if argv[:2] == ["install-scripts", "ls"]:
            out.append(" ".join(argv[argv.index("--prefix") + 1 :]))
    return out


@requires_node
class TestPendingScriptsAreNamed:
    def test_the_measured_pin_gives_one_warning_naming_them(
        self, tmp_path: Path
    ) -> None:
        binv = _fake_npm(tmp_path, "11.20.0", _listing(PENDING))
        lines, _ = _run(tmp_path, binv)
        warns = _warnings(lines)
        assert len(warns) == 1, lines
        w = warns[0]
        assert "18 packages in the pin" in w, w
        assert "have install scripts allowScripts has not reviewed" in w, w
        assert "skipped" not in w, (
            "ls reflects the policy, not what ran: a pin built by an older npm "
            f"whose scripts did run lists the same way (CR 2478) — {w}"
        )
        for name in ("@ast-grep/lang-*", "@parcel/watcher", "tree-sitter-gdscript"):
            assert name in w, f"{name} not named: {w}"
        assert "16" in w, f"the grouped scope must carry its count: {w}"

    def test_it_reads_the_pin_offline_as_json(self, tmp_path: Path) -> None:
        binv = _fake_npm(tmp_path, "11.20.0", _listing(PENDING))
        _, log = _run(tmp_path, binv)
        reads = [ln for ln in log if ln.startswith("install-scripts")]
        assert len(reads) == 1, log
        argv = reads[0].split()
        assert argv[:2] == ["install-scripts", "ls"], argv
        assert "--json" in argv and "--offline" in argv, argv
        assert argv[argv.index("--prefix") + 1] == str(tmp_path / "pin"), argv

    def test_the_hints_record_a_review_and_never_approve(self, tmp_path: Path) -> None:
        binv = _fake_npm(tmp_path, "11.20.0", _listing(PENDING))
        lines, log = _run(tmp_path, binv)
        hints = [ln for ln in lines if "→" in ln]
        text = "\n".join(hints)
        pin = tmp_path / "pin"
        assert f'npm install-scripts deny --all --prefix "{pin}"' in text, hints
        assert "by name" in text and "later versions" in text, (
            f"deny --all records names, so it covers later versions (CR 2477): {hints}"
        )
        assert "re-pin" in text and "load" in text, (
            f"the load check is re-run after every re-pin (CR 2477): {hints}"
        )
        assert "prebuild" in text, hints
        assert "host-memory.md" in text, hints
        assert not any("approve" in ln for ln in log), (
            f"npm was asked to approve: {log}"
        )
        assert "install-scripts approve" not in text, (
            "the hint must not prescribe approving: that runs node-gyp builds "
            f"the skill would then own — {hints}"
        )

    def test_a_short_list_is_named_in_full(self, tmp_path: Path) -> None:
        binv = _fake_npm(
            tmp_path, "11.21.3", _listing(["@parcel/watcher@2.6.0", "x@1.0.0"])
        )
        lines, _ = _run(tmp_path, binv)
        (w,) = _warnings(lines)
        assert "@parcel/watcher" in w and " x" in w and "2 packages" in w, w

    def test_only_a_scoped_family_collapses(self, tmp_path: Path) -> None:
        """CR 2479: node-pty, node-sass and node-expat share a stem and
        nothing else; `@scope/prefix-*` is a family, `node-*` is not."""
        keys = ["node-pty@1", "node-sass@9", "node-expat@2"] + [
            f"@x/lang-{c}@1" for c in "abc"
        ]
        binv = _fake_npm(tmp_path, "11.20.0", _listing(keys))
        lines, _ = _run(tmp_path, binv)
        (w,) = _warnings(lines)
        assert "@x/lang-* (3)" in w, w
        assert "node-*" not in w, w
        for name in ("node-pty", "node-sass", "node-expat"):
            assert name in w, w

    def test_the_tail_is_counted_in_packages(self, tmp_path: Path) -> None:
        """CR 2479: "and N more" counts packages, not list entries. Nine
        singletons and a family of three sort as ten entries; the last two
        hold four packages."""
        keys = [f"@a{i}/x@1" for i in range(1, 10)] + [f"@b/lang-{c}@1" for c in "abc"]
        binv = _fake_npm(tmp_path, "11.20.0", _listing(keys))
        lines, _ = _run(tmp_path, binv)
        (w,) = _warnings(lines)
        assert "12 packages" in w and "and 4 more" in w, w

    def test_the_full_list_is_one_command_away(self, tmp_path: Path) -> None:
        binv = _fake_npm(tmp_path, "11.20.0", _listing(PENDING))
        lines, _ = _run(tmp_path, binv)
        pin = tmp_path / "pin"
        assert any(
            "→" in ln and f'npm install-scripts ls --prefix "{pin}"' in ln
            for ln in lines
        ), lines

    def test_every_listed_name_counts(self, tmp_path: Path) -> None:
        """CR 2474: `ls` lists only what allowScripts has not reviewed, so an
        entry is counted by its name, whatever its changes say."""
        out = json.dumps(
            {"allowScripts": [{"name": "a"}, {"name": "b", "changes": []}]}
        )
        binv = _fake_npm(tmp_path, "11.20.0", out)
        lines, _ = _run(tmp_path, binv)
        (w,) = _warnings(lines)
        assert "2 packages" in w and "a, b" in w, w

    def test_later_npm_majors_are_read_too(self, tmp_path: Path) -> None:
        binv = _fake_npm(tmp_path, "12.2.2", _listing(["@parcel/watcher@2.6.0"]))
        lines, _ = _run(tmp_path, binv)
        assert len(_warnings(lines)) == 1, lines


@requires_node
class TestNothingToSay:
    def test_a_reviewed_pin_is_silent(self, tmp_path: Path) -> None:
        """`{"allowScripts": []}` — clean, or after `deny --all`."""
        binv = _fake_npm(tmp_path, "11.20.0", json.dumps({"allowScripts": []}))
        lines, log = _run(tmp_path, binv)
        assert lines == [], lines
        assert any(ln.startswith("install-scripts") for ln in log), log

    def test_the_release_before_is_not_asked(self, tmp_path: Path) -> None:
        """CR 2481: 11.19.x is below the floor — no read, no warning."""
        binv = _fake_npm(tmp_path, "11.19.9", _listing(PENDING))
        lines, log = _run(tmp_path, binv)
        assert lines == [], lines
        assert not any(ln.startswith("install-scripts") for ln in log), log

    def test_older_npm_is_not_asked(self, tmp_path: Path) -> None:
        """npm 11.5.2 has no such command; it runs every install script."""
        binv = _fake_npm(tmp_path, "11.5.2")
        lines, log = _run(tmp_path, binv)
        assert lines == [], lines
        assert not any(ln.startswith("install-scripts") for ln in log), log

    def test_no_pin_runs_nothing(self, tmp_path: Path) -> None:
        binv = _fake_npm(tmp_path, "11.20.0", _listing(PENDING))
        lines, log = _run(tmp_path, binv, pin_ver="")
        assert lines == [] and log == [], (lines, log)

    def test_an_unreadable_npm_version_is_not_guessed(self, tmp_path: Path) -> None:
        binv = _fake_npm(tmp_path, "not-a-version", _listing(PENDING))
        lines, log = _run(tmp_path, binv)
        assert lines == [], lines
        assert not any(ln.startswith("install-scripts") for ln in log), log


@requires_node
class TestAFailedReadIsSaidNotGuessed:
    """npm >= 11.20 and a pin, but the listing could not be read: a warning
    that says nothing was measured, with npm's own words — never silence,
    which would read as a reviewed pin, and never a failure."""

    def test_npm_exiting_non_zero(self, tmp_path: Path) -> None:
        binv = _fake_npm(
            tmp_path, "11.20.0", "", rc=1, stderr="npm error code EBROKEN\nmore\n"
        )
        lines, _ = _run(tmp_path, binv)
        (w,) = _warnings(lines)
        assert "not measured" in w and "EBROKEN" in w, w

    def test_output_that_is_not_the_listing(self, tmp_path: Path) -> None:
        """Exit 0 with stdout that is not JSON (CR 2481)."""
        binv = _fake_npm(tmp_path, "11.20.0", "not json at all")
        lines, log = _run(tmp_path, binv)
        (w,) = _warnings(lines)
        assert "not measured" in w, w
        assert len([ln for ln in log if ln.startswith("install-scripts")]) == 1, log

    def test_a_listing_of_nothing_recognisable(self, tmp_path: Path) -> None:
        """CR 2474: entries with no name are not a clean pin."""
        out = json.dumps({"allowScripts": [{"package": "a"}, 7]})
        binv = _fake_npm(tmp_path, "11.20.0", out)
        lines, _ = _run(tmp_path, binv)
        (w,) = _warnings(lines)
        assert "not measured" in w, w

    def test_npm_json_error_is_quoted_not_its_warning(self, tmp_path: Path) -> None:
        """CR 2473: npm prints `npm warn` lines before its error — an
        always-auth .npmrc and EGLOBAL, reproduced on 11.20.0. The --json
        error on stdout names it; npm is read once."""
        err = {
            "error": {
                "code": "EGLOBAL",
                "summary": "`npm install-scripts` does not work for global installs",
                "detail": "",
            }
        }
        binv = _fake_npm(
            tmp_path,
            "11.20.0",
            json.dumps(err),
            rc=1,
            stderr='npm warn Unknown user config "always-auth".\n'
            "npm error code EGLOBAL\n"
            "npm error `npm install-scripts` does not work for global installs\n",
        )
        lines, log = _run(tmp_path, binv)
        (w,) = _warnings(lines)
        assert (
            "EGLOBAL: `npm install-scripts` does not work for global installs" in w
        ), w
        assert "always-auth" not in w, w
        assert len([ln for ln in log if ln.startswith("install-scripts")]) == 1, log

    def test_without_json_the_first_npm_error_line_is_quoted(
        self, tmp_path: Path
    ) -> None:
        """CR 2473: no JSON on stdout — stderr's first `npm error` line, past
        any `npm warn` ahead of it."""
        binv = _fake_npm(
            tmp_path,
            "11.20.0",
            "",
            rc=1,
            stderr="npm warn something first\nnpm error code EBROKEN\nmore\n",
        )
        lines, log = _run(tmp_path, binv)
        (w,) = _warnings(lines)
        assert "npm error code EBROKEN" in w and "something first" not in w, w
        assert len([ln for ln in log if ln.startswith("install-scripts")]) == 1, log


@requires_node
class TestCopyableCommandsQuoteThePin:
    """CR 2482: a hint is copied whole, and a pin path can hold a space."""

    def test_the_hints_quote_a_pin_with_a_space(self, tmp_path: Path) -> None:
        binv = _fake_npm(tmp_path, "11.20.0", _listing(PENDING))
        lines, _ = _run(tmp_path, binv, pin_name="pin with space")
        pin = tmp_path / "pin with space"
        hints = "\n".join(ln for ln in lines if "→" in ln)
        assert f'--prefix "{pin}"' in hints, hints
        assert f"--prefix {pin}" not in hints, hints

    def test_no_hint_in_preflight_leaves_the_pin_unquoted(self) -> None:
        body = PREFLIGHT.read_text()
        loose = [
            ln.strip()
            for ln in body.splitlines()
            if "--prefix $SC_PIN_DIR" in ln or "--prefix ${SC_PIN_DIR" in ln
        ]
        assert not loose, loose


@requires_node
class TestWhatEachNpmDoes:
    """#679: npm 11.20 and 11.21 RUN an unreviewed dependency's install
    script — `npm install` warns after, `npm exec` says nothing — and npm 12
    blocks it, npx without a word. Measured 2026-12-03 on 11.20.0, 11.21.3
    and 12.2.3. The warning must not say npm 11 skips them."""

    def test_the_warning_says_npm_12_blocks_and_npm_11_runs(
        self, tmp_path: Path
    ) -> None:
        binv = _fake_npm(tmp_path, "11.21.3", _listing(PENDING))
        lines, _ = _run(tmp_path, binv)
        (w,) = _warnings(lines)
        assert "npm 12 blocks them" in w, w
        assert "npm 11 runs them" in w, w
        assert "11.20 skips" not in w, w

    def test_preflight_no_longer_says_11_20_skips(self) -> None:
        # Comment markers stripped, so a claim wrapped across lines is seen.
        body = " ".join(
            re.sub(r"^\s*#+ ?", "", ln) for ln in PREFLIGHT.read_text().splitlines()
        )
        body = " ".join(body.split())
        for claim in (
            "which npm >= 11.20 skips",
            "npm >= 11.20 skips them",
            "npm 11.20 runs a dependency's install script only once",
            "which runs a dependency's install script only once the project's allowScripts approves it",
        ):
            assert claim not in body, f"preflight.sh still says {claim!r}"


@requires_node
class TestTheSessionsNpxTreeIsReadToo:
    """#679: the session's server always runs from npx's cache, pinned or
    not — SOCRATICODE_SPEC pins its version, not its path — so the install
    it runs is read the same way the pin is."""

    def test_with_no_pin_the_floating_sessions_tree_is_read(
        self, tmp_path: Path
    ) -> None:
        tree = _npx_tree(tmp_path, "socraticode@latest", listing=_listing(PENDING))
        binv = _fake_npm(tmp_path, "11.21.3")
        lines, log = _run(
            tmp_path,
            binv,
            pin_ver="",
            session={"SC_PLUGIN_FLOATS": "socraticode@latest"},
        )
        assert _reads(log) == [str(tree)], log
        read = next(ln for ln in log if ln.startswith("install-scripts"))
        assert "--json" in read and "--offline" in read, read
        (w,) = _warnings(lines)
        assert "18 packages in npx's cache tree" in w, w
        assert "socraticode@latest" in w and "1.16.2" in w, w
        assert "npm 12 blocks them" in w and "npx says nothing" in w, w
        for name in ("@ast-grep/lang-*", "@parcel/watcher", "tree-sitter-gdscript"):
            assert name in w, w

    def test_its_hints_name_the_tree_quoted_and_never_approve(
        self, tmp_path: Path
    ) -> None:
        tree = _npx_tree(tmp_path, "socraticode@latest", listing=_listing(PENDING))
        binv = _fake_npm(tmp_path, "11.21.3")
        lines, log = _run(
            tmp_path,
            binv,
            pin_ver="",
            session={"SC_PLUGIN_FLOATS": "socraticode@latest"},
        )
        hints = "\n".join(ln for ln in lines if "→" in ln)
        assert f'npm install-scripts ls --prefix "{tree}"' in hints, hints
        assert f'npm install-scripts deny --all --prefix "{tree}"' in hints, hints
        assert "new version" in hints and "load" in hints, hints
        assert "install-scripts approve" not in hints, hints
        assert not any("approve" in ln for ln in log), log

    def test_a_pin_and_the_sessions_tree_are_two_reads(self, tmp_path: Path) -> None:
        tree = _npx_tree(
            tmp_path, "socraticode@1.16.2", listing=_listing(["@parcel/watcher@2.6.0"])
        )
        binv = _fake_npm(tmp_path, "11.21.3", _listing(PENDING))
        lines, log = _run(tmp_path, binv, session={"SC_PLUGIN_FIXED": "1.16.2"})
        assert _reads(log) == [str(tmp_path / "pin"), str(tree)], log
        pin_w, tree_w = _warnings(lines)
        assert "18 packages in the pin" in pin_w, pin_w
        assert "1 package in npx's cache tree" in tree_w, tree_w
        assert "socraticode@1.16.2" in tree_w, tree_w

    def test_the_observed_launch_wins_over_the_definition(self, tmp_path: Path) -> None:
        """#332: what the session launched is the process table's answer."""
        seen = _npx_tree(tmp_path, "socraticode@latest", listing=_listing(PENDING))
        _npx_tree(tmp_path, "socraticode@1.16.2", listing=_listing(PENDING))
        binv = _fake_npm(tmp_path, "11.21.3")
        _, log = _run(
            tmp_path,
            binv,
            pin_ver="",
            session={"SC_SEEN_SPEC": "socraticode@latest", "SC_PLUGIN_FIXED": "1.16.2"},
        )
        assert _reads(log) == [str(seen)], log

    def test_each_observed_launch_is_read(self, tmp_path: Path) -> None:
        a = _npx_tree(tmp_path, "socraticode@latest", listing=_listing(PENDING))
        b = _npx_tree(tmp_path, "socraticode", listing=_listing(PENDING))
        binv = _fake_npm(tmp_path, "11.21.3")
        lines, log = _run(
            tmp_path,
            binv,
            pin_ver="",
            session={"SC_SEEN_SPEC": "socraticode@latest, socraticode"},
        )
        assert _reads(log) == [str(a), str(b)], log
        assert len(_warnings(lines)) == 2, lines

    def test_npm_config_cache_moves_the_tree(self, tmp_path: Path) -> None:
        cache = tmp_path / "elsewhere"
        tree = _npx_tree(
            tmp_path, "socraticode@latest", listing=_listing(PENDING), cache=cache
        )
        binv = _fake_npm(tmp_path, "11.21.3")
        _, log = _run(
            tmp_path,
            binv,
            pin_ver="",
            session={
                "SC_PLUGIN_FLOATS": "socraticode@latest",
                "npm_config_cache": str(cache),
            },
        )
        assert _reads(log) == [str(tree)], log

    def test_a_reviewed_tree_is_silent(self, tmp_path: Path) -> None:
        tree = _npx_tree(
            tmp_path, "socraticode@latest", listing=json.dumps({"allowScripts": []})
        )
        binv = _fake_npm(tmp_path, "11.21.3")
        lines, log = _run(
            tmp_path,
            binv,
            pin_ver="",
            session={"SC_PLUGIN_FLOATS": "socraticode@latest"},
        )
        assert lines == [] and _reads(log) == [str(tree)], (lines, log)

    def test_a_tree_npx_has_not_made_is_not_read(self, tmp_path: Path) -> None:
        """No tree is not a clean one, and #332 already names a missing
        fixed one; nothing is read and nothing said."""
        binv = _fake_npm(tmp_path, "11.21.3", _listing(PENDING))
        lines, log = _run(
            tmp_path,
            binv,
            pin_ver="",
            session={"SC_PLUGIN_FLOATS": "socraticode@latest"},
        )
        assert lines == [] and _reads(log) == [], (lines, log)

    def test_an_npm_without_the_command_reads_no_tree(self, tmp_path: Path) -> None:
        _npx_tree(tmp_path, "socraticode@latest", listing=_listing(PENDING))
        binv = _fake_npm(tmp_path, "11.5.2")
        lines, log = _run(
            tmp_path,
            binv,
            pin_ver="",
            session={"SC_PLUGIN_FLOATS": "socraticode@latest"},
        )
        assert lines == [] and _reads(log) == [], (lines, log)

    def test_a_spec_that_is_not_socraticode_is_not_followed(
        self, tmp_path: Path
    ) -> None:
        _npx_tree(tmp_path, "evil@1", listing=_listing(PENDING))
        binv = _fake_npm(tmp_path, "11.21.3")
        lines, log = _run(
            tmp_path, binv, pin_ver="", session={"SC_SEEN_SPEC": "evil@1"}
        )
        assert lines == [] and log == [], (lines, log)

    def test_an_observed_launch_with_no_tree_is_said_not_silent(
        self, tmp_path: Path
    ) -> None:
        """CR 3665: a server is running from a tree somewhere; not finding it
        is not a reviewed tree."""
        binv = _fake_npm(tmp_path, "11.21.3", _listing(PENDING))
        lines, log = _run(
            tmp_path, binv, pin_ver="", session={"SC_SEEN_SPEC": "socraticode@latest"}
        )
        assert _reads(log) == [], log
        (w,) = _warnings(lines)
        assert "not measured" in w and "no tree is at" in w, w
        assert "socraticode@latest" in w, w

    def test_npms_own_cache_setting_is_followed(self, tmp_path: Path) -> None:
        """CR 3665: a cache= in .npmrc moves npx's trees; npm config get
        cache answers it."""
        cache = tmp_path / "npmrc cache"
        tree = _npx_tree(
            tmp_path, "socraticode@latest", listing=_listing(PENDING), cache=cache
        )
        binv = _fake_npm(tmp_path, "11.21.3")
        (tmp_path / "cache.txt").write_text(f"{cache}\n")
        _, log = _run(
            tmp_path,
            binv,
            pin_ver="",
            session={"SC_PLUGIN_FLOATS": "socraticode@latest"},
        )
        assert _reads(log) == [str(tree)], log
        assert "config get cache" in log, log

    def test_a_fixed_specs_record_does_not_cover_a_re_pin(self, tmp_path: Path) -> None:
        """CR 3664: npx keys a tree on its spec, so socraticode@1.17.0 is a
        new tree with no record; only a floating spec's tree keeps one."""
        _npx_tree(tmp_path, "socraticode@1.16.2", listing=_listing(PENDING))
        binv = _fake_npm(tmp_path, "11.21.3")
        lines, _ = _run(
            tmp_path, binv, pin_ver="", session={"SC_SEEN_SPEC": "socraticode@1.16.2"}
        )
        hints = "\n".join(ln for ln in lines if "→" in ln)
        assert "tree of its own" in hints, hints
        assert "covers later versions" not in hints, hints

    def test_a_tree_read_off_the_definition_says_not_observed(
        self, tmp_path: Path
    ) -> None:
        """CR 3669: an unobserved launch is labelled so (#332)."""
        _npx_tree(tmp_path, "socraticode@latest", listing=_listing(PENDING))
        binv = _fake_npm(tmp_path, "11.21.3")
        lines, _ = _run(
            tmp_path,
            binv,
            pin_ver="",
            session={"SC_PLUGIN_FLOATS": "socraticode@latest"},
        )
        (w,) = _warnings(lines)
        assert "not observed" in w and "session's launch" not in w, w
        lines, _ = _run(
            tmp_path, binv, pin_ver="", session={"SC_SEEN_SPEC": "socraticode@latest"}
        )
        (w,) = _warnings(lines)
        assert "session's launch" in w and "not observed" not in w, w

    def test_a_failed_read_names_the_tree(self, tmp_path: Path) -> None:
        tree = _npx_tree(tmp_path, "socraticode@latest")
        binv = _fake_npm(
            tmp_path, "11.21.3", "", rc=1, stderr="npm error code EBROKEN\n"
        )
        lines, _ = _run(
            tmp_path,
            binv,
            pin_ver="",
            session={"SC_PLUGIN_FLOATS": "socraticode@latest"},
        )
        (w,) = _warnings(lines)
        assert "npx's cache tree" in w and "not measured" in w and "EBROKEN" in w, w
        assert any(
            "→" in ln and f'npm install-scripts ls --prefix "{tree}"' in ln
            for ln in lines
        ), lines


def _path_package(at: Path, *, deps: bool, listing: str | None = None) -> Path:
    """A socraticode package root a path definition launches (#742).
    `deps` gives it a node_modules of its own, as a global install's root
    has; `listing` is what the fake npm answers for a read at the root."""
    at.mkdir(parents=True)
    (at / "package.json").write_text(
        json.dumps({"name": "socraticode", "version": "1.16.2"})
    )
    if deps:
        (at / "node_modules").mkdir()
    if listing is not None:
        (at / ".fake-ls.json").write_text(listing)
    return at


def _project(at: Path, listing: str | None = None) -> Path:
    """A project with socraticode installed in it, deps hoisted beside it:
    measured, `ls` at the package's own root lists none of them (#742)."""
    at.mkdir(parents=True, exist_ok=True)
    (at / "package.json").write_text(
        json.dumps({"dependencies": {"socraticode": "1.16.2"}})
    )
    _path_package(at / "node_modules" / "socraticode", deps=False)
    if listing is not None:
        (at / ".fake-ls.json").write_text(listing)
    return at


@requires_node
class TestAPathDefinitionsInstallIsRead:
    """#742: a path definition's SC_PLUGIN_FIXED is its package's version,
    not an npx spec. The install it runs is read where it sits — the
    project around it when it sits in one, else its own root — and an
    unrelated npx tree for the same version is not."""

    def test_the_project_around_it_is_read_not_an_npx_tree(
        self, tmp_path: Path
    ) -> None:
        proj = _project(tmp_path / "srv", listing=_listing(PENDING))
        _npx_tree(tmp_path, "socraticode@1.16.2", listing=_listing(PENDING))
        binv = _fake_npm(tmp_path, "11.21.3")
        lines, log = _run(
            tmp_path,
            binv,
            pin_ver="",
            session={
                "SC_PLUGIN_FIXED": "1.16.2",
                "SC_PLUGIN_ROOT": str(proj / "node_modules" / "socraticode"),
            },
        )
        assert _reads(log) == [str(proj)], log
        (w,) = _warnings(lines)
        assert "18 packages in the definition's install" in w, w
        assert "npx" not in w, f"nobody installed this through npx: {w}"
        assert "npm 12 blocks them; npm 11 runs them" in w, w

    def test_a_global_installs_root_is_read(self, tmp_path: Path) -> None:
        """npm -g nests a package's dependencies under it, and the global
        lib/ has no package.json: the root is the install."""
        root = _path_package(
            tmp_path / "g" / "lib" / "node_modules" / "socraticode",
            deps=True,
            listing=_listing(PENDING),
        )
        binv = _fake_npm(tmp_path, "12.2.3")
        lines, log = _run(
            tmp_path,
            binv,
            pin_ver="",
            session={"SC_PLUGIN_FIXED": "1.16.2", "SC_PLUGIN_ROOT": str(root)},
        )
        assert _reads(log) == [str(root)], log
        hints = "\n".join(ln for ln in lines if "→" in ln)
        assert f'npm install-scripts deny --all --prefix "{root}"' in hints, hints
        assert "own package.json" in hints and "update" in hints, (
            f"measured: deny writes into the package's own package.json, which "
            f"its next update replaces — {hints}"
        )
        assert "new version" not in hints, hints

    @pytest.mark.parametrize("seen", ["4242", ""], ids=["observed", "not-observed"])
    def test_the_label_says_whether_the_launch_was_seen(
        self, tmp_path: Path, seen: str
    ) -> None:
        """#744: a path launch seen on the process table is the session's,
        and one not seen is labelled so, as #332 labels every other."""
        root = _path_package(
            tmp_path / "g" / "lib" / "node_modules" / "socraticode",
            deps=True,
            listing=_listing(PENDING),
        )
        binv = _fake_npm(tmp_path, "12.2.3")
        session = {"SC_PLUGIN_FIXED": "1.16.2", "SC_PLUGIN_ROOT": str(root)}
        if seen:
            session["SC_SEEN_PATH"] = seen
        lines, _ = _run(tmp_path, binv, pin_ver="", session=session)
        (w,) = _warnings(lines)
        if seen:
            assert "in the session's install (" in w, w
            assert "launched by path, observed)" in w, w
        else:
            assert "in the definition's install (" in w, w
            assert "launched by path, not observed)" in w, w

    def test_no_node_modules_anywhere_is_said_not_read(self, tmp_path: Path) -> None:
        """Measured: ls there lists 0 — silence that would read as reviewed."""
        root = _path_package(tmp_path / "checkout", deps=False)
        binv = _fake_npm(tmp_path, "11.21.3", _listing([]))
        lines, log = _run(
            tmp_path,
            binv,
            pin_ver="",
            session={"SC_PLUGIN_FIXED": "1.16.2", "SC_PLUGIN_ROOT": str(root)},
        )
        assert _reads(log) == [], log
        (w,) = _warnings(lines)
        assert "not measured" in w and str(root) in w, w
        assert any("→" in ln and "load" in ln for ln in lines), lines

    def test_a_definition_inside_the_pin_is_one_read(self, tmp_path: Path) -> None:
        pin = _project(tmp_path / "pin")
        binv = _fake_npm(tmp_path, "11.21.3", _listing(PENDING))
        lines, log = _run(
            tmp_path,
            binv,
            session={
                "SC_PLUGIN_FIXED": "1.16.2",
                "SC_PLUGIN_ROOT": str(pin / "node_modules" / "socraticode"),
            },
        )
        assert _reads(log) == [str(pin)], log
        (w,) = _warnings(lines)
        assert "in the pin" in w, w

    @pytest.mark.parametrize("spelling", ["slash", "symlink"])
    def test_the_pin_spelled_another_way_is_still_one_read(
        self, tmp_path: Path, spelling: str
    ) -> None:
        """CR 3766: SOCRATICODE_PIN_DIR is as the user wrote it, the root as
        node found it; one directory is one read."""
        pin = _project(tmp_path / "pin")
        root = pin / "node_modules" / "socraticode"
        session = {"SC_PLUGIN_FIXED": "1.16.2", "SC_PLUGIN_ROOT": str(root)}
        if spelling == "slash":
            session["SC_PIN_DIR"] = f"{pin}/"
        else:
            (tmp_path / "link").symlink_to(pin)
            session["SC_PLUGIN_ROOT"] = str(
                tmp_path / "link" / "node_modules" / "socraticode"
            )
        binv = _fake_npm(tmp_path, "11.21.3", _listing(PENDING))
        lines, log = _run(tmp_path, binv, session=session)
        assert len(_reads(log)) == 1, log
        (w,) = _warnings(lines)
        assert "in the pin" in w, w

    def test_a_node_modules_with_no_project_is_said_with_its_command(
        self, tmp_path: Path
    ) -> None:
        """CR 3767: dependencies hoisted into a node_modules no project owns
        (a global's lib/) are not read — that would list every package
        there — and the line says so, with the command to read it by hand."""
        lib = tmp_path / "g" / "lib"
        root = _path_package(lib / "node_modules" / "socraticode", deps=False)
        binv = _fake_npm(tmp_path, "11.21.3", _listing(PENDING))
        lines, log = _run(
            tmp_path,
            binv,
            pin_ver="",
            session={"SC_PLUGIN_FIXED": "1.16.2", "SC_PLUGIN_ROOT": str(root)},
        )
        assert _reads(log) == [], log
        (w,) = _warnings(lines)
        assert "not measured" in w and "no package.json" in w, w
        assert f"{lib}/node_modules" in w, w
        assert any(
            "→" in ln and f'npm install-scripts ls --prefix "{lib}"' in ln
            for ln in lines
        ), lines

    def test_an_observed_npx_server_beside_it_is_read_too(self, tmp_path: Path) -> None:
        """A second server, but a running one: its tree is read as before,
        and the definition's install as well."""
        proj = _project(tmp_path / "srv", listing=_listing(PENDING))
        seen = _npx_tree(tmp_path, "socraticode@latest", listing=_listing(PENDING))
        binv = _fake_npm(tmp_path, "11.21.3")
        _, log = _run(
            tmp_path,
            binv,
            pin_ver="",
            session={
                "SC_SEEN_SPEC": "socraticode@latest",
                "SC_PLUGIN_FIXED": "1.16.2",
                "SC_PLUGIN_ROOT": str(proj / "node_modules" / "socraticode"),
            },
        )
        assert _reads(log) == [str(seen), str(proj)], log


class TestTheDocSaysIt:
    def test_host_memory_names_the_default_and_the_review(self) -> None:
        doc = HOST_MEMORY.read_text()
        for needle in (
            "11.20",
            "npm 12",
            "npx",
            "_npx",
            "#679",
            "npm install-scripts ls --prefix",
            "npm install-scripts deny --all --prefix",
            "prebuild",
            "#606",
            "by name",
            "every re-pin",
        ):
            assert needle in doc, f"host-memory.md does not say {needle!r}"

    def test_host_memory_does_not_say_npm_11_skips(self) -> None:
        """#679: npm 11 runs unreviewed scripts; only npm 12 blocks them."""
        text = " ".join(HOST_MEMORY.read_text().split())
        for sentence in re.split(r"(?<=[.!?])\s", text):
            if "11.20" in sentence or "allowScripts" in sentence:
                assert "skip" not in sentence.lower(), sentence

    def test_the_swap_reading_keeps_its_date(self) -> None:
        """CR 2475: replicator's 4 G of swap was a reading at #331, and the
        date is what squares it with co-replicator's no swap (#330)."""
        text = " ".join(PRODUCTION.read_text().split())
        assert "4 G swap when #331 measured it" in text, (
            "production-memory.md lost when replicator's swap was measured"
        )
