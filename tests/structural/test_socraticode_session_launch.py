"""The session's pin is observed on the process table, not inferred (#332).

#327 made the plugin session pinnable with `SOCRATICODE_SPEC`, and every check
that said it WAS pinned worked the answer out rather than reading it: preflight
and `health-check` expanded the plugin's definition against their own
environment. A settings `env` block reaches every child of a session — the
Bash tool, hooks, the driver — whether or not it reached the plugin's launch,
and on CannObserv/watcher, notifier and address-validator (Claude Code 2.1.280,
VS Code) it did not:

    $ ps -eo pid,ppid,args | grep '[n]pm exec socraticode'
     971250  971194 npm exec socraticode@latest     # 971194 = the session's claude
    $ tr '\\0' '\\n' </proc/971250/environ | grep SOCRATICODE_SPEC
    SOCRATICODE_SPEC=socraticode@1.14.0

preflight printed "✓ Plugin session launches socraticode 1.14.0 … no launch
installs", and `health-check` skipped the pin drift because "the plugin's spec
is fixed". Both now read the session's server off the process table: the
npx-style child of the nearest `claude` above the check.

These tests build that tree for real. A stand-in `claude` — a script, so its
argv names it the way an npm-installed one's does — launches a child whose
argv reads `npm exec <spec>`, waits until the table shows it, then runs the
check beneath itself. Nothing is mocked between the check and `ps`.
"""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from .test_socraticode_graph_yield import (
    DRIVER,
    HEALTH_OK,
    STATUS_CLEAN,
    STUB_SERVER,
    _clean_env,
    _graph_built_by,
    _plugin_config,
)
from .test_socraticode_session_pin import (
    PATH_DEF,
    _block,
    _helpers,
    _npx_key,
    _package,
    _path_plugin,
)
from .test_socraticode_session_pin import _report as _launch_pins

requires_tree = pytest.mark.skipif(
    shutil.which("node") is None
    or shutil.which("ps") is None
    or shutil.which("bash") is None,
    reason="node, ps and bash are needed to build and read a session's tree",
)

LIVE = {
    "command": "npx",
    "args": ["-y", "--prefer-online", "${SOCRATICODE_SPEC:-socraticode@latest}"],
}
PINNED = "socraticode@1.14.0"
REPLIES = {
    "codebase_health": HEALTH_OK,
    "codebase_status": STATUS_CLEAN,
    "codebase_graph_status": _graph_built_by("1.14.0"),
}

# The stand-in session. `exec -a` gives each child the argv the plugin's
# launch gives it, so the table reads exactly as it did on the hosts: an npx
# server reads `npm exec <spec>` (FAKE_SERVER_SPEC), and FAKE_SECOND_SPEC adds
# a second one beside it, as a standalone entry does. FAKE_PATH_ARGS is a
# path definition's launch, `node <root>/dist/index.js` (#744), and
# FAKE_OTHER_ARGS one unrelated `node` child. Each child is waited for by its
# own argv, and FAKE_PIDS, when set, receives `<argv>\t<pid>` per child.
FAKE_CLAUDE = """#!/bin/bash
kids=() want=()
for argv in "${FAKE_SERVER_SPEC:+npm exec $FAKE_SERVER_SPEC}" \\
  "${FAKE_SECOND_SPEC:+npm exec $FAKE_SECOND_SPEC}" \\
  "${FAKE_PATH_ARGS:-}" "${FAKE_OTHER_ARGS:-}"; do
  [ -n "$argv" ] || continue
  bash -c 'exec -a "$0" sleep 60' "$argv" &
  kids+=("$!") want+=("$argv")
  [ -z "${FAKE_PIDS:-}" ] || printf '%s\\t%s\\n' "$argv" "$!" >> "$FAKE_PIDS"
done
i=0
for pid in ${kids[@]+"${kids[@]}"}; do
  for _ in $(seq 200); do
    case "$(ps -o args= -p "$pid" 2>/dev/null)" in "${want[$i]}"*) break ;; esac
    sleep 0.05
  done
  i=$((i + 1))
done
"$@"
rc=$?
[ "${#kids[@]}" -eq 0 ] || kill "${kids[@]}" 2>/dev/null
exit "$rc"
"""


def _claude(tmp_path: Path) -> Path:
    """A script named `claude`, so the table shows `/bin/bash …/claude …`."""
    path = tmp_path / "session" / "claude"
    path.parent.mkdir()
    path.write_text(FAKE_CLAUDE)
    path.chmod(0o755)
    return path


def _npm_stub(tmp_path: Path, latest: str) -> str:
    """A PATH whose `npm view socraticode version` answers `latest`, offline."""
    bindir = tmp_path / "npm-stub"
    bindir.mkdir()
    (bindir / "npm").write_text(f"#!/bin/sh\necho {latest}\n")
    (bindir / "npm").chmod(0o755)
    return f"{bindir}{os.pathsep}{os.environ.get('PATH', '')}"


def _pin(tmp_path: Path, version: str) -> Path:
    """A pinned pre-install whose server is the scripted stub."""
    pkg = tmp_path / "pin" / "node_modules" / "socraticode"
    (pkg / "dist").mkdir(parents=True)
    (pkg / "dist" / "index.js").write_text(STUB_SERVER)
    (pkg / "package.json").write_text(
        json.dumps({"name": "socraticode", "version": version, "type": "module"})
    )
    return tmp_path / "pin"


def _health_check(
    tmp_path: Path, *, server_spec: str | None, pinned: str | None = None, **env: str
) -> dict:
    """health-check under a session whose server launched as `server_spec`.

    `server_spec=None` runs it outside any session. `pinned` launches the check
    from a pinned pre-install at that version rather than SOCRATICODE_ENTRY.
    """
    project = tmp_path / "repo"
    project.mkdir()
    replies = tmp_path / "replies.json"
    replies.write_text(json.dumps(REPLIES))
    launch = {"SOCRATICODE_PIN_DIR": str(tmp_path / "no-pin")}
    if pinned:
        launch = {"SOCRATICODE_PIN_DIR": str(_pin(tmp_path, pinned))}
    else:
        stub = tmp_path / "stub-server.mjs"
        stub.write_text(STUB_SERVER)
        launch["SOCRATICODE_ENTRY"] = str(stub)
    command = ["node", str(DRIVER), "health-check", str(project)]
    extra = {
        "STUB_REPLIES": str(replies),
        "HEALTH_TIMEOUT_MS": "30000",
        "CLAUDE_CONFIG_DIR": str(_plugin_config(tmp_path, LIVE, "1.14.0")),
        **launch,
        **env,
    }
    if server_spec is not None:
        command = [str(_claude(tmp_path)), *command]
        extra.update(CLAUDECODE="1", FAKE_SERVER_SPEC=server_spec)
    result = subprocess.run(
        command, capture_output=True, text=True, timeout=90, env=_clean_env(**extra)
    )
    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError:
        pytest.fail(f"health-check produced no JSON\n{result.stdout}\n{result.stderr}")


class TestHealthCheckReadsTheLaunch:
    @requires_tree
    def test_the_variable_that_missed_the_launch_is_a_defect(
        self, tmp_path: Path
    ) -> None:
        """watcher's session, rebuilt: the variable here, @latest at the launch."""
        report = _health_check(
            tmp_path, server_spec="socraticode@latest", SOCRATICODE_SPEC=PINNED
        )
        session = report["sessionServer"]
        assert session["basis"].startswith("observed:"), session
        assert session["version"] is None, (
            "the session's server was seen launched as socraticode@latest, which "
            f"fixes no version — reading 1.14.0 off the definition is #332\n{session}"
        )
        missed = [f for f in report["findings"] if "reached this process" in f]
        assert missed and not missed[0].startswith("note: "), report["findings"]
        assert "socraticode@latest" in missed[0], missed
        assert report["healthy"] is False, report

    @requires_tree
    def test_a_launch_carrying_the_pin_is_read_as_pinned(self, tmp_path: Path) -> None:
        report = _health_check(tmp_path, server_spec=PINNED, SOCRATICODE_SPEC=PINNED)
        session = report["sessionServer"]
        assert session["version"] == "1.14.0", session
        assert session["basis"].startswith("observed:"), session
        assert not [f for f in report["findings"] if "reached this process" in f]

    @requires_tree
    def test_outside_a_session_the_version_is_said_to_be_inferred(
        self, tmp_path: Path
    ) -> None:
        report = _health_check(tmp_path, server_spec=None, SOCRATICODE_SPEC=PINNED)
        session = report["sessionServer"]
        assert session["inferred"] is True, session
        assert session["basis"].startswith(
            "inferred from this process's environment"
        ), f"a version expanded from the check's own environment must say so\n{session}"

    @requires_tree
    def test_an_inferred_fix_does_not_skip_the_pin_drift(self, tmp_path: Path) -> None:
        """Item 3: "with the variable set to the pin's version … nothing to measure"."""
        report = _health_check(
            tmp_path,
            server_spec=None,
            pinned="1.13.2",
            SOCRATICODE_SPEC="socraticode@1.13.2",
            PATH=_npm_stub(tmp_path, "1.14.0"),
        )
        drift = report["pinDrift"]
        assert drift is not None, (
            "a pinned driver beside a session pinned only by this process's "
            "environment was not measured — the skip #332 removes"
        )
        assert (
            drift["observed"] is False and drift["floatingSpec"] == "socraticode@latest"
        ), drift
        note = [f for f in report["findings"] if "NOT observed" in f]
        assert note and note[0].startswith("note: "), report["findings"]

    @requires_tree
    def test_an_observed_floating_launch_is_measured_against_the_pin(
        self, tmp_path: Path
    ) -> None:
        report = _health_check(
            tmp_path,
            server_spec="socraticode@latest",
            pinned="1.13.2",
            SOCRATICODE_SPEC="socraticode@1.13.2",
            PATH=_npm_stub(tmp_path, "1.14.0"),
        )
        drift = report["pinDrift"]
        assert drift == {
            "pinned": "1.13.2",
            "floatingSpec": "socraticode@latest",
            "resolves": "1.14.0",
            "observed": True,
        }, drift
        assert any("two different feature releases" in f for f in report["findings"]), (
            report["findings"]
        )

    @requires_tree
    def test_a_second_server_beside_the_pinned_one_is_named_as_such(
        self, tmp_path: Path
    ) -> None:
        """CR 9: the pin reached a launch, and a duplicate floats beside it."""
        report = _health_check(
            tmp_path,
            server_spec=PINNED,
            pinned="1.14.0",
            SOCRATICODE_SPEC=PINNED,
            FAKE_SECOND_SPEC="socraticode@latest",
            PATH=_npm_stub(tmp_path, "1.15.0"),
        )
        findings = report["findings"]
        assert not [f for f in findings if "reached this process" in f], (
            f"the pin reached a launch, and was reported missed\n{findings}"
        )
        second = [f for f in findings if "second socraticode server" in f]
        assert second and not second[0].startswith("note: "), findings
        assert "'socraticode@latest'" in second[0], second
        assert report["pinDrift"]["floatingSpec"] == "socraticode@latest", (
            "the drift is the unpinned server's, not a joined list of both\n"
            f"{report['pinDrift']}"
        )

    @requires_tree
    def test_two_servers_on_one_spec_are_a_defect(self, tmp_path: Path) -> None:
        """#746: one spec, two pids, two processes writing one store.

        Every pin agrees, so no other finding fires: before #746 the report
        read healthy, naming both pids in a basis nobody judged.
        """
        report = _health_check(
            tmp_path,
            server_spec=PINNED,
            pinned="1.14.0",
            SOCRATICODE_SPEC=PINNED,
            FAKE_SECOND_SPEC=PINNED,
        )
        assert report["sessionServer"]["version"] == "1.14.0", report["sessionServer"]
        two = [f for f in report["findings"] if "two servers writing one store" in f]
        assert two and not two[0].startswith("note: "), report["findings"]
        assert f"'{PINNED}'" in two[0] and two[0].count("pid ") == 2, two
        assert "claude mcp remove socraticode" in two[0], two
        assert report["healthy"] is False, report
        assert report["pinDrift"] is None, report["pinDrift"]

    @requires_tree
    def test_two_floating_servers_drift_as_one_spec(self, tmp_path: Path) -> None:
        """#746: the pin drift reads the one spec, never a joined list."""
        report = _health_check(
            tmp_path,
            server_spec="socraticode@latest",
            pinned="1.13.2",
            SOCRATICODE_SPEC="socraticode@1.13.2",
            FAKE_SECOND_SPEC="socraticode@latest",
            PATH=_npm_stub(tmp_path, "1.14.0"),
        )
        assert report["pinDrift"] == {
            "pinned": "1.13.2",
            "floatingSpec": "socraticode@latest",
            "resolves": "1.14.0",
            "observed": True,
        }, report["pinDrift"]
        assert any("two servers writing one store" in f for f in report["findings"]), (
            report["findings"]
        )


def _plugin_launch(tmp_path: Path, *, server_spec: str | None, spec: str) -> dict:
    """preflight's plugin-launch block, run under a session or outside one."""
    program = (
        "set -euo pipefail\n"
        + _helpers()
        + '\nresolve() { R_VAL="${!1:-}" R_SRC="the environment"; }\n'
        + f"ROOT={json.dumps(str(tmp_path))}\n"
        + f"SC_DRIVER_PATH={json.dumps(str(DRIVER))}\n"
        + _block("plugin-launch")
        + 'printf "%s|%s|%s|%s" "$SC_PLUGIN_FIXED" "$SC_SEEN_SPEC" "$SC_SEEN_FIXED" "$SC_SEEN_WHY"\n'
    )
    command = ["bash", "-c", program]
    env = {
        k: v
        for k, v in os.environ.items()
        if k not in ("SOCRATICODE_SPEC", "CLAUDECODE") and not k.startswith("GIT_")
    }
    env.update(
        CLAUDE_CONFIG_DIR=str(_plugin_config(tmp_path, LIVE, "1.14.0")),
        SOCRATICODE_SPEC=spec,
    )
    if server_spec is not None:
        command = [str(_claude(tmp_path)), *command]
        env.update(CLAUDECODE="1", FAKE_SERVER_SPEC=server_spec)
    result = subprocess.run(
        command, capture_output=True, text=True, timeout=60, env=env
    )
    assert result.returncode == 0, result.stderr
    fixed, seen, seen_fixed, why = result.stdout.split("|")
    return {"fixed": fixed, "seen": seen, "seen_fixed": seen_fixed, "why": why}


def _npx_session(
    tmp_path: Path, *, first: str, second: str
) -> tuple[dict, list[str], list[str]]:
    """plugin-launch, then launch-pins, under a stand-in session whose npx
    definition is pinned by the variable, with two npx children.

    Returns plugin-launch's fields, launch-pins' lines, and the children's
    pids in launch order.
    """
    pids_file = tmp_path / "pids.tsv"
    program = (
        "set -euo pipefail\n"
        + _helpers()
        + '\nresolve() { R_VAL="${!1:-}" R_SRC="the environment"; }\n'
        + f"ROOT={json.dumps(str(tmp_path))}\n"
        + f"SC_DRIVER_PATH={json.dumps(str(DRIVER))}\n"
        + _block("plugin-launch")
        + 'printf "%s\\t%s\\n" "$SC_SEEN_SPEC" "$SC_SEEN_PIDS"\n'
        + 'SC_PIN_VER="" SC_PIN_DIR=/nonexistent MEM_KB=37748736\n'
        + _block("launch-pins")
    )
    env = {
        k: v
        for k, v in os.environ.items()
        if k not in ("SOCRATICODE_SPEC", "CLAUDECODE", "FAKE_PATH_ARGS")
        and not k.startswith("GIT_")
    }
    env.update(
        CLAUDE_CONFIG_DIR=str(_plugin_config(tmp_path, LIVE, "1.14.0")),
        CLAUDECODE="1",
        SOCRATICODE_SPEC=PINNED,
        FAKE_SERVER_SPEC=first,
        FAKE_SECOND_SPEC=second,
        FAKE_PIDS=str(pids_file),
        npm_config_cache=str(tmp_path / "npm-cache"),
    )
    result = subprocess.run(
        [str(_claude(tmp_path)), "bash", "-c", program],
        capture_output=True,
        text=True,
        timeout=60,
        env=env,
    )
    assert result.returncode == 0, result.stderr
    head, *lines = result.stdout.splitlines()
    seen, pids = head.split("\t")
    launched = [row.split("\t")[1] for row in pids_file.read_text().splitlines()]
    return {"seen": seen, "pids": pids}, lines, launched


class TestPreflightReadsTheLaunch:
    @requires_tree
    def test_two_npx_children_on_one_spec_are_two_servers(self, tmp_path: Path) -> None:
        """#746's red test: a standalone entry pinned beside the plugin's."""
        got, lines, launched = _npx_session(tmp_path, first=PINNED, second=PINNED)
        assert got["seen"] == PINNED and got["pids"] == " ".join(launched), (
            f"one spec, every pid: {got} {launched}"
        )
        assert not any("✓" in ln for ln in lines), (
            f"two servers on one spec passed as one\n{lines}"
        )
        assert "two servers writing one store" in lines[0], lines
        assert all(pid in lines[0] for pid in launched), lines
        assert "claude mcp remove socraticode" in lines[1], lines

    @requires_tree
    def test_one_npx_child_still_passes(self, tmp_path: Path) -> None:
        """The harness's control: the same session with one server passes."""
        got, lines, launched = _npx_session(tmp_path, first=PINNED, second="")
        assert got["pids"] == launched[0], got
        assert "✓" in lines[0], lines

    @requires_tree
    def test_the_launch_is_read_not_the_expansion(self, tmp_path: Path) -> None:
        got = _plugin_launch(tmp_path, server_spec="socraticode@latest", spec=PINNED)
        assert got["fixed"] == "1.14.0", got
        assert got["seen"] == "socraticode@latest" and got["seen_fixed"] == "", (
            "the definition expanded to 1.14.0 in this shell; the session's "
            f"server launched @latest, and that is what must be read\n{got}"
        )

    @requires_tree
    def test_a_pinned_launch_reads_its_version(self, tmp_path: Path) -> None:
        got = _plugin_launch(tmp_path, server_spec=PINNED, spec=PINNED)
        assert got["seen"] == PINNED and got["seen_fixed"] == "1.14.0", got

    @requires_tree
    def test_outside_a_session_nothing_is_seen_and_it_says_why(
        self, tmp_path: Path
    ) -> None:
        got = _plugin_launch(tmp_path, server_spec=None, spec=PINNED)
        assert got["seen"] == "" and got["why"] == "outside a Claude Code session", got


PINNED_STATE = {
    "SC_PLUGIN_FIXED": "1.14.0",
    "SC_SPEC_VAR": "SOCRATICODE_SPEC",
    "SC_SPEC": PINNED,
    "SC_SPEC_SRC": ".claude/settings.json",
}


class TestPreflightNeverPassesAnUnobservedPin:
    def test_the_missed_launch_is_named_with_the_channel_that_reaches_it(
        self,
    ) -> None:
        lines = _launch_pins(
            **PINNED_STATE,
            SC_SEEN_SPEC="socraticode@latest",
            SC_SEEN_PIDS="42284",
            session={"CLAUDECODE": "1", "SOCRATICODE_SPEC": PINNED},
        )
        assert "✓" not in "\n".join(lines), lines
        assert "'socraticode@latest' (pid 42284)" in lines[0], lines
        assert "reached this shell but not the launch" in lines[0], lines
        assert "claudeCode.environmentVariables" in lines[1], lines
        assert "restart" in lines[2], lines

    def test_a_missed_launch_outranks_a_pin_disagreement(self) -> None:
        """CR 1: the disagreement branch ran first and named the inferred version.

        A driver pinned at 1.13.2 beside a variable naming 1.14.0 read as a
        1.13.2-vs-1.14.0 disagreement, with a remedy re-pinning the driver to
        1.14.0 — while the session had launched @latest.
        """
        lines = _launch_pins(
            **PINNED_STATE,
            SC_PIN_VER="1.13.2",
            SC_SEEN_SPEC="socraticode@latest",
            SC_SEEN_PIDS="42284",
            session={"CLAUDECODE": "1", "SOCRATICODE_SPEC": PINNED},
        )
        assert "'socraticode@latest' (pid 42284)" in lines[0], lines
        assert not any("disagree" in ln for ln in lines), lines

    def test_a_pinned_launch_beside_a_second_server_is_not_a_missed_pin(
        self,
    ) -> None:
        """CR 9: the variable reached a launch; the other server is a duplicate.

        Naming it missed sent the reader to set a variable already set, and
        left the floating server beside it, installing at launch, unnamed.
        """
        lines = _launch_pins(
            **PINNED_STATE,
            SC_SEEN_SPEC=f"socraticode@latest, {PINNED}",
            SC_SEEN_PIDS="42284 42290",
            session={"CLAUDECODE": "1", "SOCRATICODE_SPEC": PINNED},
        )
        assert "✓" not in "\n".join(lines), lines
        assert not any("reached this shell" in ln for ln in lines), lines
        assert "second socraticode server beside the pinned" in lines[0], lines
        assert "claude mcp remove socraticode" in lines[1], lines

    def test_two_servers_on_one_spec_are_never_a_pass(self) -> None:
        """#746: plugin-launch dedupes the specs and keeps every pid."""
        lines = _launch_pins(
            **PINNED_STATE,
            SC_SEEN_SPEC=PINNED,
            SC_SEEN_PIDS="42284 42290",
            session={"CLAUDECODE": "1", "SOCRATICODE_SPEC": PINNED},
        )
        assert "✓" not in "\n".join(lines), lines
        assert "more than once (pids 42284 42290)" in lines[0], lines
        assert "two servers writing one store" in lines[0], lines
        assert "claude mcp remove socraticode" in lines[1], lines

    def test_two_servers_under_a_floating_definition_are_named(self) -> None:
        """CR 4516: a standalone `npx -y socraticode@latest` beside a floating
        plugin, the likeliest duplicate, printed nothing at all."""
        lines = _launch_pins(
            SC_PLUGIN_FLOATS="socraticode@latest",
            SC_SPEC_VAR="SOCRATICODE_SPEC",
            SC_SEEN_SPEC="socraticode@latest",
            SC_SEEN_PIDS="11 12",
            SC_SEEN_WHY="",
        )
        assert lines, "a floating session with two servers printed nothing"
        assert "'socraticode@latest' more than once (pids 11 12)" in lines[0], lines
        assert "claude mcp remove socraticode" in lines[1], lines

    @pytest.mark.parametrize(
        ("state", "also"),
        [
            ({"SC_PIN_VER": "1.13.2", "SC_SEEN_SPEC": PINNED}, "disagree"),
            ({"SC_SEEN_SPEC": "socraticode@latest"}, "reached this shell"),
        ],
        ids=["pin-disagreement", "missed-pin"],
    )
    def test_a_duplicate_is_named_beside_what_the_pins_say(
        self, state: dict, also: str
    ) -> None:
        """CR 4517: re-pinning, or setting the variable, leaves both running."""
        lines = _launch_pins(
            **{**PINNED_STATE, **state},
            SC_SEEN_PIDS="11 12",
            session={"CLAUDECODE": "1", "SOCRATICODE_SPEC": PINNED},
        )
        assert "more than once (pids 11 12)" in lines[0], lines
        assert any(also in ln for ln in lines[2:]), lines
        assert "✓" not in "\n".join(lines), lines

    def test_npx_twice_beside_a_path_launch_is_said_once(self) -> None:
        """#744's line names every pid with the same remedy: no second line."""
        lines = _launch_pins(
            SC_SEEN_SPEC="socraticode@latest",
            SC_SEEN_PIDS="11 12",
            SC_SEEN_PATH="13",
            SC_SEEN_WHY="",
            **PATH_DEF,
        )
        assert "beside the definition's path launch" in lines[0], lines
        assert not any("more than once" in ln for ln in lines), lines

    def test_an_unobserved_disagreement_says_so(self) -> None:
        lines = _launch_pins(**PINNED_STATE, SC_PIN_VER="1.13.2")
        assert "disagree" in lines[0], lines
        assert "not observed: outside a Claude Code session" in lines[0], lines

    def test_an_unobserved_pin_is_never_a_pass(self) -> None:
        lines = _launch_pins(**PINNED_STATE)
        assert len(lines) == 1 and "✓" not in lines[0], lines
        assert (
            "A session carrying SOCRATICODE_SPEC launches socraticode 1.14.0"
            in lines[0]
        )
        assert "not observed: outside a Claude Code session" in lines[0], lines

    def test_a_cold_npx_tree_is_named_with_a_capped_warm_up(self) -> None:
        """The first launch of a new exact spec installs (address-validator)."""
        lines = _launch_pins(
            **PINNED_STATE,
            SC_SEEN_SPEC=PINNED,
            SC_SEEN_PIDS="42284",
            warmed=("socraticode@latest", "socraticode"),
        )
        assert "✓" in lines[0], lines
        assert "No npx cache tree" in lines[1] and "socraticode@1.14.0" in lines[1], (
            lines
        )
        assert "choom -n 500 -- npm exec" in lines[2], lines
        assert "--package=socraticode@1.14.0" in lines[2], lines

    def test_a_warm_tree_is_silent(self) -> None:
        """CR 10: npm 10's tree records no spec, and is warm all the same.

        The check grepped package.json for the `_npx.packages` only npm 11.3+
        writes, so on stock Node 20 or 22 it called every tree cold, the day
        after the warm-up it recommends included.
        """
        lines = _launch_pins(**PINNED_STATE, SC_SEEN_SPEC=PINNED, SC_SEEN_PIDS="1")
        assert len(lines) == 1 and "✓" in lines[0], lines

    def test_the_key_is_the_directory_npm_made(self) -> None:
        """The plugin's `@latest` tree on this repo's macOS host (npm 11.5.2).

        libnpmexec derives the directory from the spec alone, the same from
        7.0.0 through 10.1.5, so this one observed name pins the scheme.
        """
        assert _npx_key("socraticode@latest") == "e467c9db50cb633b"


def _session_version(tmp_path: Path, **variables: str) -> str:
    """The Node 26 gate's choice of which build the session runs (CR 3).

    Lifted between its sentinels, with an `npm` on PATH that answers the
    registry lookup as 9.9.9, so which branch ran is visible in the answer.
    """
    state = {"SC_SEEN_FIXED": "", "SC_SEEN_SPEC": "", "SC_PLUGIN_FIXED": ""}
    state.update(variables)
    program = (
        "set -euo pipefail\n"
        + "".join(f"{k}={json.dumps(v)}\n" for k, v in state.items())
        + _block("session-version")
        + 'printf "%s" "$SC_LATEST"\n'
    )
    env = {**os.environ, "PATH": _npm_stub(tmp_path, "9.9.9")}
    result = subprocess.run(
        ["bash", "-c", program], capture_output=True, text=True, timeout=30, env=env
    )
    assert result.returncode == 0, result.stderr
    return result.stdout


class TestTheNodeGateJudgesTheObservedBuild:
    """Which build the Node 26 gate judges: the one seen, else the one inferred."""

    def test_an_observed_exact_launch_is_judged(self, tmp_path: Path) -> None:
        got = _session_version(
            tmp_path,
            SC_SEEN_FIXED="1.12.0",
            SC_SEEN_SPEC="socraticode@1.12.0",
            SC_PLUGIN_FIXED="1.14.0",
        )
        assert got == "1.12.0", got

    def test_an_observed_floating_launch_asks_the_registry(
        self, tmp_path: Path
    ) -> None:
        """The variable said 1.14.0; the session launched @latest (#332)."""
        got = _session_version(
            tmp_path, SC_SEEN_SPEC="socraticode@latest", SC_PLUGIN_FIXED="1.14.0"
        )
        assert got == "9.9.9", (
            "a session seen on @latest runs what the registry resolves, not the "
            f"version this shell's variable names: {got}"
        )

    def test_unobserved_the_definition_is_judged(self, tmp_path: Path) -> None:
        assert _session_version(tmp_path, SC_PLUGIN_FIXED="1.14.0") == "1.14.0"

    def test_nothing_fixed_asks_the_registry(self, tmp_path: Path) -> None:
        assert _session_version(tmp_path) == "9.9.9"


# ── #744: a path definition's launch is observed too ────────────────────────
# #742 gave preflight the definition's package root (SC_PLUGIN_ROOT), but the
# table was read for npx-launched servers only, so launch-pins could never pass
# a path definition and could not tell an npx server beside one apart.

NODE = shutil.which("node") or "node"


def _path_session(
    tmp_path: Path,
    *,
    path: bool = True,
    npx: str | None = None,
    other: str | None = None,
    at: str = "opt",
) -> tuple[dict, list[str], dict]:
    """plugin-launch, then launch-pins, under a stand-in session whose plugin
    definition runs a package by interpreter and path.

    Its children: the definition's own launch when `path`, an npx server
    launched as `npx` when given, and one unrelated child whose argv is
    `other`. Returns plugin-launch's fields, launch-pins' lines, and each
    child's pid by role. `at` is the directory the package sits in.
    """
    pkg = _package(tmp_path / at / "socraticode")
    launch = f"{NODE} {pkg / 'dist' / 'index.js'}"
    pids_file = tmp_path / "pids.tsv"
    fields = ("seen", "pids", "why", "path", "root")
    program = (
        "set -euo pipefail\n"
        + _helpers()
        + '\nresolve() { R_VAL="${!1:-}" R_SRC="the environment"; }\n'
        + f"ROOT={json.dumps(str(tmp_path))}\n"
        + f"SC_DRIVER_PATH={json.dumps(str(DRIVER))}\n"
        + _block("plugin-launch")
        + 'printf "%s\\t%s\\t%s\\t%s\\t%s\\n" "$SC_SEEN_SPEC" "$SC_SEEN_PIDS" '
        + '"$SC_SEEN_WHY" "${SC_SEEN_PATH-<unset>}" "$SC_PLUGIN_ROOT"\n'
        + 'SC_PIN_VER="" SC_PIN_DIR=/nonexistent MEM_KB=37748736\n'
        + _block("launch-pins")
    )
    env = {
        k: v
        for k, v in os.environ.items()
        if k not in ("SOCRATICODE_SPEC", "CLAUDECODE") and not k.startswith("GIT_")
    }
    env.update(
        CLAUDE_CONFIG_DIR=str(_path_plugin(tmp_path, pkg / "dist" / "index.js")),
        CLAUDECODE="1",
        FAKE_PIDS=str(pids_file),
        npm_config_cache=str(tmp_path / "npm-cache"),
    )
    for key in ("FAKE_SERVER_SPEC", "FAKE_SECOND_SPEC"):
        env.pop(key, None)
    if path:
        env["FAKE_PATH_ARGS"] = launch
    if npx:
        env["FAKE_SERVER_SPEC"] = npx
    if other:
        env["FAKE_OTHER_ARGS"] = other.format(root=pkg, node=NODE, tmp=tmp_path)
    result = subprocess.run(
        [str(_claude(tmp_path)), "bash", "-c", program],
        capture_output=True,
        text=True,
        timeout=60,
        env=env,
    )
    assert result.returncode == 0, result.stderr
    first, *lines = result.stdout.splitlines()
    got = dict(zip(fields, first.split("\t"), strict=True))
    roles = {}
    rows = pids_file.read_text().splitlines() if pids_file.exists() else []
    for row in rows:
        argv, pid = row.split("\t")
        role = (
            "npx"
            if argv.startswith("npm exec ")
            else ("path" if argv == launch else "other")
        )
        roles[role] = pid
    assert got["root"] == str(pkg), got
    return got, lines, roles


@requires_tree
class TestAPathLaunchIsObserved:
    """#744's red tests, in the fake-claude harness: the table is real."""

    def test_a_path_launched_child_is_observed(self, tmp_path: Path) -> None:
        got, lines, pids = _path_session(tmp_path)
        assert got["path"] == pids["path"], got
        assert got["seen"] == "" and got["pids"] == "", (
            f"SC_SEEN_SPEC and SC_SEEN_PIDS keep their npx meaning: {got}"
        )
        assert got["why"] == "", got
        assert len(lines) == 1 and "✓" in lines[0], lines
        assert "observed" in lines[0] and f"pid {pids['path']}" in lines[0], lines
        assert got["root"] in lines[0], lines

    @pytest.mark.parametrize(
        "other",
        [
            "{node} {tmp}/elsewhere/dist/index.js",
            "{node} {root}-fork/dist/index.js",
            "{node} --inspect {tmp}/tool.js {root}/dist/index.js",
        ],
        ids=["elsewhere", "prefix-sibling", "root-as-an-argument"],
    )
    def test_an_unrelated_node_child_is_not(self, tmp_path: Path, other: str) -> None:
        got, lines, _ = _path_session(tmp_path, path=False, other=other)
        assert got["path"] == "" and got["seen"] == "", got
        assert "npx" in got["why"] and got["root"] in got["why"], (
            f"the reason names both shapes it looked for: {got}"
        )
        assert not any("✓" in ln for ln in lines), lines
        assert "not observed" in lines[0], lines

    def test_an_npx_child_beside_a_path_child_is_a_second_server(
        self, tmp_path: Path
    ) -> None:
        got, lines, pids = _path_session(tmp_path, npx="socraticode@latest")
        assert got["seen"] == "socraticode@latest", got
        assert got["pids"] == pids["npx"] and got["path"] == pids["path"], (
            f"each shape keeps its own pids: {got} {pids}"
        )
        assert (
            "second socraticode server beside the definition's path launch"
            in (lines[0])
        ), lines
        assert "two builds writing one store" in lines[0], lines
        assert pids["npx"] in lines[0] and pids["path"] in lines[0], lines
        assert "claude mcp remove socraticode" in lines[1], lines
        assert not any("✓" in ln for ln in lines), lines

    @pytest.mark.parametrize("path", [False, True], ids=["unseen", "seen"])
    def test_a_bar_in_the_root_is_never_a_false_pass(
        self, tmp_path: Path, path: bool
    ) -> None:
        """CR 3867: the reason names the root, and the fields are |-split.

        With the path pids last, a root holding a | spilled into them and
        read as observed: a pass naming a pid that was a path.
        """
        got, lines, pids = _path_session(tmp_path, path=path, at="a|b")
        assert got["path"] == (pids["path"] if path else ""), got
        if path:
            assert len(lines) == 1 and "✓" in lines[0], lines
        else:
            assert not any("✓" in ln for ln in lines), lines
            assert "not observed" in lines[0], lines

    def test_npx_with_no_path_launch_means_restart(self, tmp_path: Path) -> None:
        got, lines, pids = _path_session(tmp_path, path=False, npx="socraticode@latest")
        assert got["path"] == "" and got["pids"] == pids["npx"], got
        assert "changed after this session started" in lines[0], lines
        assert lines[1].lstrip().startswith("→ Restart the session"), lines
        assert "two builds" not in lines[0], lines


class TestLaunchPinsReadsAnObservedPathLaunch:
    """The launch-pins half, over resolved state alone."""

    def test_a_disagreeing_pin_is_against_the_observed_launch(self) -> None:
        lines = _launch_pins(
            SC_PIN_VER="1.15.0", SC_SEEN_PATH="4242", SC_SEEN_WHY="", **PATH_DEF
        )
        assert "disagree" in lines[0] and "(observed)" in lines[0], lines
        assert "not observed" not in lines[0], lines

    def test_two_path_launches_are_two_servers(self) -> None:
        """CR 3871: one root, two children, two servers writing one store."""
        lines = _launch_pins(SC_SEEN_PATH="4242 4243", SC_SEEN_WHY="", **PATH_DEF)
        assert not any("✓" in ln for ln in lines), lines
        assert "more than once (pids 4242 4243)" in lines[0], lines
        assert "two servers writing one store" in lines[0], lines
        assert "claude mcp remove socraticode" in lines[1], lines

    def test_an_unset_path_field_is_the_old_reading(self) -> None:
        """A state built before #744 carries no SC_SEEN_PATH: never a pass."""
        lines = _launch_pins(**PATH_DEF)
        assert not any("✓" in ln for ln in lines), lines
        assert "not observed" in lines[0], lines
