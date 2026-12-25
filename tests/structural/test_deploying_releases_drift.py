"""deploying-releases' drift check: does live lag origin/main in code that runs (#641)?

The module is ``assets/drift/deploy_drift.py``, which ``install.sh --drift``
copies into a consumer as ``scripts/deploy_drift.py``. Its tests are ported
from CannObserv/broker's ``tests/test_drift.py`` at ``ed8d138eb627`` (from
processor's and status's, their CR numbers kept), with the inputs moved to
``pyproject.toml`` (C1) and the credential rule of C3. GitHub's answers are
built here in the shapes its REST API returns; the getter and the command run
against local HTTP stubs, never the network.

Then ``install.sh --drift`` and its ``--check``, and a rendered consumer whose
copied ``tests/deploy/test_deploy_drift.py`` passes, and fails for each
invariant broken, archiver's two units tests among them (``tests/core/
test_drift.py:142`` and ``:155`` at ``764f391a515e``). Portable: no host tools
beyond bash and git.
"""

from __future__ import annotations

import importlib.util
import json
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests.structural.deploying_releases_rig import INSTALL, SKILL, clean_env
from tests.utils.nested_pytest import nested_pytest_env

DRIFT = SKILL / "assets" / "drift" / "deploy_drift.py"
CONSUMER_TEST = SKILL / "assets" / "drift" / "test_deploy_drift.py"
UNITS = SKILL / "assets" / "units"
MARK_SHA = "# deploying-releases-drift-sha256: "
#: The module's version, as its marker line names it and install.sh reports it.
VERSION = "4"


def _load():
    # Never a __pycache__ under assets/: a consumer copies that tree.
    sys.dont_write_bytecode = True
    spec = importlib.util.spec_from_file_location("deploy_drift", DRIFT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # a dataclass looks its module up
    spec.loader.exec_module(module)
    return module


try:
    drift = _load()
except FileNotFoundError:
    drift = None


@pytest.fixture(autouse=True)
def _the_module_exists():
    if drift is None:
        pytest.fail(
            f"{DRIFT.relative_to(SKILL)} is missing: the drift check isn't built"
        )


NOW = datetime(2026, 10, 20, 22, 0, tzinfo=UTC)
LIVE = "7fe8f445cc31"
REPO = "CannObserv/acme"
TABLE = {
    "repo": REPO,
    "runtime_paths": ["src/*", "deploy/acme-*", "scripts/deploy_drift.py"],
}


def config(**overrides):
    return drift.parse_config({**TABLE, **overrides})


def sha(n: int) -> str:
    """A distinct full-length commit id."""
    return f"{n:040x}"


def commit(n: int, committed: datetime = NOW) -> dict:
    return {"sha": sha(n), "commit": {"committer": {"date": committed.isoformat()}}}


def compare(*shas: int, files=("src/acme/api.py",), status="ahead", total=None) -> dict:
    """GitHub's ``compare/<live>...main``: *shas* oldest first, the last one main's."""
    answer = {
        "status": status,
        "total_commits": len(shas) if total is None else total,
        "commits": [commit(n) for n in shas],
    }
    if files is not None:
        answer["files"] = [{"filename": f} for f in files]
    return answer


def run(
    n, created, *, event="push", branch="main", status="completed", conclusion="success"
):
    return {
        "head_sha": sha(n),
        "event": event,
        "head_branch": branch,
        "created_at": created.isoformat().replace("+00:00", "Z"),
        "status": status,
        "conclusion": conclusion if status == "completed" else None,
    }


def runs(*items: dict) -> dict:
    return {"workflow_runs": list(items)}


RUNS_PATH = "actions/workflows/ci.yml/runs?event=push&branch=main&per_page=100"


# --- the inputs (C1) ---------------------------------------------------------


class TestTheTable:
    def test_the_defaults(self):
        c = config()
        assert (c.repo, c.grace, c.monitor, c.auth, c.workflow) == (
            REPO,
            timedelta(hours=8),
            "",
            "anonymous",
            "ci.yml",
        )
        assert c.checkin_url == "http://status:9000/api/v1/monitors"
        assert c.runs_path == RUNS_PATH

    @pytest.mark.parametrize(
        ("grace", "want"), [("8h", 8 * 60), ("90m", 90), ("1h", 60)]
    )
    def test_grace_is_hours_or_minutes(self, grace, want):
        assert config(grace=grace).grace == timedelta(minutes=want)

    def test_the_workflow_names_the_runs(self):
        assert config(workflow="test.yaml").runs_path.startswith(
            "actions/workflows/test.yaml/runs?"
        )

    @pytest.mark.parametrize(
        ("value", "want"), [(".", ""), ("service", "service"), ("a/b/", "a/b")]
    )
    def test_service_dir_is_normalized(self, value, want):
        assert config(service_dir=value).service_dir == want

    @pytest.mark.parametrize("value", ["../x", "a/../b", "", "./a", 3])
    def test_a_service_dir_outside_the_repo_is_refused(self, value):
        with pytest.raises(drift.ConfigError, match="service_dir"):
            config(service_dir=value)

    def test_no_ci_is_an_empty_workflow(self):
        assert config(workflow="").workflow == ""

    def test_a_trailing_slash_on_the_base_is_dropped(self):
        assert config(checkin_url="https://status.example/api/").checkin_url == (
            "https://status.example/api"
        )

    @pytest.mark.parametrize(
        ("key", "value", "says"),
        [
            ("repo", "acme", "repo"),
            ("repo", "CannObserv/acme/x", "repo"),
            ("runtime_paths", [], "runtime_paths"),
            ("runtime_paths", "src/*", "runtime_paths"),
            ("runtime_paths", ["/srv/acme/live/src"], "runtime_paths"),
            ("grace", "8", "grace"),
            ("grace", "0h", "grace"),
            ("grace", 8, "grace"),
            ("monitor", "../../admin", "monitor"),
            ("monitor", "01m5cvmefpkrgp2y48f7qttp7d", "monitor"),
            ("checkin_url", "status:9000", "checkin_url"),
            ("auth", "gh", "auth"),
            ("workflow", "../ci.yml", "workflow"),
            ("runtime-paths", ["src/*"], "unknown key 'runtime-paths'"),
        ],
    )
    def test_a_wrong_value_is_named(self, key, value, says):
        with pytest.raises(drift.ConfigError, match=re.escape(says)):
            drift.parse_config({**TABLE, key: value})

    def test_every_wrong_value_is_named_at_once(self):
        with pytest.raises(drift.ConfigError, match="repo.*; grace"):
            drift.parse_config({"runtime_paths": ["src/*"], "grace": "soon"})

    def test_no_table_is_named(self, tmp_path):
        (tmp_path / "pyproject.toml").write_text('[project]\nname = "acme"\n')
        with pytest.raises(
            drift.ConfigError, match=r"no \[tool.deploying-releases.drift\]"
        ):
            drift.load_config(tmp_path / "pyproject.toml")

    def test_the_table_is_read_from_pyproject(self, tmp_path):
        (tmp_path / "pyproject.toml").write_text(
            '[tool.deploying-releases.drift]\nrepo = "CannObserv/acme"\n'
            'runtime_paths = ["src/*"]\ngrace = "2h"\n'
        )
        assert drift.load_config(tmp_path / "pyproject.toml").grace == timedelta(
            hours=2
        )

    def test_toml_that_does_not_parse_is_named(self, tmp_path):
        (tmp_path / "pyproject.toml").write_text("[tool\n")
        with pytest.raises(drift.ConfigError, match="cannot read pyproject.toml"):
            drift.load_config(tmp_path / "pyproject.toml")


class TestCounts:
    """What runs is an allowlist, the repo's own; the venv's inputs always count."""

    @pytest.mark.parametrize(
        "path",
        [
            "src/acme/api.py",
            "src/acme/sub/x.py",
            "deploy/acme-api.service",
            "deploy/acme-drift.timer",
            "scripts/deploy_drift.py",
            "pyproject.toml",
            "uv.lock",
        ],
    )
    def test_what_runs_counts(self, path):
        assert config().counts(path)

    @pytest.mark.parametrize(
        "path",
        [
            "deploy/sysctl.d/60-acme.conf",
            "deploy/README.md",
            "docs/plans/x.md",
            "AGENTS.md",
            "tests/test_drift.py",
            ".github/workflows/ci.yml",
            "skills-vendor/gregoryfoster-skills",
            "scripts/deploy.sh",
            "scripts/co-pypi.sh",
            "srcery/x.py",
            "deploy/acmeish.service",
            "",
        ],
    )
    def test_what_never_runs_does_not(self, path):
        assert not config().counts(path)


class TestARepoWhoseReleaseIsASubtree:
    """CR 3714: GitHub names files from the repo's root; with SERVICE_DIR=service
    (provisioner) the release is ``service/``, and nothing outside it runs."""

    @pytest.mark.parametrize(
        ("path", "counts"),
        [
            ("service/src/acme/api.py", True),
            ("service/uv.lock", True),
            ("service/pyproject.toml", True),
            ("service/deploy/acme-api.service", True),
            ("src/acme/api.py", False),
            ("uv.lock", False),
            ("service/docs/a.md", False),
            ("servicex/src/a.py", False),
        ],
    )
    def test_a_path_counts_only_under_the_release(self, path, counts):
        assert config(service_dir="service").counts_in_repo(path) is counts

    def test_code_under_the_release_is_drift(self):
        answer = compare(1, files=["service/src/acme/api.py"])
        assert drift.diff_counts(answer, config(service_dir="service"))

    def test_code_outside_it_is_not(self):
        answer = compare(1, files=["src/acme/api.py", "docs/a.md"])
        assert not drift.diff_counts(answer, config(service_dir="service"))

    def test_a_file_moved_out_of_the_release_counts(self):
        answer = compare(1, files=[])
        answer["files"] = [
            {"filename": "old/x.py", "previous_filename": "service/src/x.py"}
        ]
        assert drift.diff_counts(answer, config(service_dir="service"))


class TestDiffCounts:
    def test_docs_alone_do_not_count(self):
        assert not drift.diff_counts(
            compare(1, files=["docs/a.md", "tests/a.py"]), config()
        )

    def test_one_path_that_runs_is_enough(self):
        assert drift.diff_counts(
            compare(1, files=["docs/a.md", "src/acme/x.py"]), config()
        )

    def test_a_file_moved_out_of_a_runtime_path_counts(self):
        """Its old path left the release (status#26)."""
        answer = compare(1, files=[])
        answer["files"] = [
            {"filename": "docs/old.py", "previous_filename": "src/acme/x.py"}
        ]
        assert drift.diff_counts(answer, config())

    def test_a_null_previous_filename_is_no_rename(self):
        answer = compare(1, files=[])
        answer["files"] = [{"filename": "docs/a.md", "previous_filename": None}]
        assert not drift.diff_counts(answer, config())

    def test_no_file_list_counts(self):
        assert drift.diff_counts(compare(1, files=None), config())

    def test_a_file_list_at_githubs_limit_counts(self):
        files = ["docs/a.md"] * drift.COMPARE_FILES_LIMIT
        assert drift.diff_counts(compare(1, files=files), config())

    def test_a_commit_list_cut_short_counts(self):
        assert drift.diff_counts(compare(1, files=["docs/a.md"], total=300), config())


class TestVerdict:
    @pytest.mark.parametrize(
        ("kind", "status"),
        [
            ("ok", "ok"),
            ("lag", "alert"),
            ("off_main", "alert"),
            ("unstamped", "alert"),
            ("unit", "alert"),
            ("host_config", "alert"),
            ("test", "alert"),
            ("silent", None),
        ],
    )
    def test_the_check_in_each_kind_sends(self, kind, status):
        assert drift.Verdict(kind, "b", LIVE).status == status

    def test_every_check_in_carries_every_variable(self):
        """The monitor's templates render under StrictUndefined (CannObserv/status#51)."""
        assert drift.Verdict("off_main", "b", LIVE).variables() == {
            "kind": "off_main",
            "live": LIVE,
            "main": "unknown",
            "body": "b",
            "host": "",
            "clock": "",
        }

    @pytest.mark.parametrize(
        "kind", ["lag", "off_main", "unstamped", "unit", "host_config", "test"]
    )
    def test_every_alerts_fault_is_its_kind(self, kind):
        assert drift.Verdict(kind, "b", LIVE).metadata() == {"fault": kind}

    def test_an_ok_carries_no_metadata(self):
        assert drift.Verdict("ok", "b", LIVE).metadata() is None


class TestFirstLook:
    @pytest.mark.parametrize(
        ("revision", "says"),
        [
            ("dev", "dev: its release has no REVISION"),
            ("unknown", "unknown: its REVISION is unreadable or empty"),
            ("not-a-sha", "'not-a-sha': its REVISION is not a commit id"),
        ],
    )
    def test_unstamped_alerts_and_says_which(self, revision, says):
        verdict = drift.first_look(revision, compare(), config())
        assert (verdict.kind, verdict.status) == ("unstamped", "alert")
        assert verdict.body == f"live is unstamped ({says})"
        assert (verdict.live, verdict.main) == ("unknown", "unknown"), (
            "status#51's contract"
        )

    def test_identical_is_ok(self):
        verdict = drift.first_look(
            LIVE, compare(status="identical", files=[]), config()
        )
        assert verdict == drift.Verdict("ok", f"live {LIVE} is main", LIVE, LIVE)

    @pytest.mark.parametrize("status", ["diverged", "behind"])
    def test_live_not_on_main_alerts(self, status):
        verdict = drift.first_look(LIVE, compare(1, status=status), config())
        assert verdict.kind == "off_main"
        assert f"live {LIVE} is not on main (GitHub: {status})" == verdict.body
        assert verdict.main == sha(1)[:12]

    def test_ahead_in_docs_alone_is_ok(self):
        verdict = drift.first_look(
            LIVE, compare(1, 2, files=["docs/plans/x.md"]), config()
        )
        assert verdict.kind == "ok"
        assert "2 commits ahead, none that runs" in verdict.body
        assert verdict.main == sha(2)[:12]

    def test_ahead_in_code_needs_the_clock(self):
        assert drift.first_look(LIVE, compare(1), config()) is None


class TestPushes:
    def test_each_push_is_its_runs_creation_oldest_first(self):
        found = drift.pushes(
            compare(1, 2, 3),
            runs(run(3, NOW - timedelta(hours=1)), run(1, NOW - timedelta(hours=5))),
        )
        assert found == [
            drift.Push(sha(1), NOW - timedelta(hours=5)),
            drift.Push(sha(3), NOW - timedelta(hours=1)),
        ]

    def test_runs_of_deployed_commits_are_not_pushes_since(self):
        found = drift.pushes(
            compare(2), runs(run(1, NOW - timedelta(days=2)), run(2, NOW))
        )
        assert found == [drift.Push(sha(2), NOW)]

    def test_only_push_runs_on_main(self):
        found = drift.pushes(
            compare(1, 2),
            runs(
                run(1, NOW - timedelta(hours=9), event="workflow_dispatch"),
                run(1, NOW - timedelta(hours=8), event="pull_request", branch="x"),
                run(2, NOW),
            ),
        )
        assert found == [drift.Push(sha(2), NOW)]

    def test_a_commit_with_two_push_runs_was_pushed_at_the_first(self):
        found = drift.pushes(
            compare(1), runs(run(1, NOW), run(1, NOW - timedelta(hours=2)))
        )
        assert found == [drift.Push(sha(1), NOW - timedelta(hours=2))]

    def test_a_tip_with_no_run_falls_back_to_its_commit_date(self):
        answer = compare(1, 2)
        answer["commits"][1] = commit(2, NOW - timedelta(hours=3))
        found = drift.pushes(answer, runs(run(1, NOW - timedelta(hours=4))))
        assert found == [
            drift.Push(sha(1), NOW - timedelta(hours=4)),
            drift.Push(sha(2), NOW - timedelta(hours=3)),
        ]

    def test_no_runs_at_all_is_the_tips_commit_date(self):
        answer = compare(1)
        answer["commits"][0] = commit(1, NOW - timedelta(hours=3))
        assert drift.pushes(answer, runs()) == [
            drift.Push(sha(1), NOW - timedelta(hours=3))
        ]

    def test_a_tip_with_no_run_landed_no_earlier_than_the_pushes_under_it(self):
        """An old commit pushed on top with no run: never before main's pushes (CR 10)."""
        answer = compare(1, 2)
        answer["commits"][1] = commit(2, NOW - timedelta(days=3))
        found = drift.pushes(answer, runs(run(1, NOW - timedelta(hours=2))))
        assert found[-1] == drift.Push(sha(2), NOW - timedelta(hours=2)), (
            "the walk relies on it"
        )


class TestNoCi:
    """CR 3716: a repo with no CI (``workflow = ""``) has no runs to ask for, so
    each commit is dated by its own commit date: an alert sooner, never later."""

    def test_each_commit_is_a_push_at_its_commit_date(self):
        answer = compare(1, 2)
        answer["commits"][0] = commit(1, NOW - timedelta(hours=5))
        answer["commits"][1] = commit(2, NOW - timedelta(hours=1))
        assert drift.pushes(answer, None) == [
            drift.Push(sha(1), NOW - timedelta(hours=5)),
            drift.Push(sha(2), NOW - timedelta(hours=1)),
        ]

    def test_an_older_commit_on_top_is_never_sorted_first(self):
        answer = compare(1, 2)
        answer["commits"][0] = commit(1, NOW - timedelta(hours=5))
        answer["commits"][1] = commit(2, NOW - timedelta(days=3))
        assert drift.pushes(answer, None)[-1] == drift.Push(
            sha(2), NOW - timedelta(hours=5)
        )

    def test_no_runs_are_asked_for(self, github):
        answer = compare(1)
        answer["commits"][0] = commit(1, NOW - timedelta(hours=1))
        _route_compare(github, "main", answer)
        assert assess(github, workflow="").kind == "ok"
        assert github.calls == [f"compare/{LIVE}...main"]

    def test_past_the_grace_it_says_deploy(self, github):
        answer = compare(1)
        answer["commits"][0] = commit(1, NOW - timedelta(hours=9))
        _route_compare(github, "main", answer)
        verdict = assess(github, workflow="")
        assert verdict.kind == "lag"
        assert verdict.body.endswith("main's CI: no CI - scripts/deploy.sh")

    def test_the_walk_dates_by_commit_too(self, github):
        answer = compare(1, 2)
        answer["commits"][0] = commit(1, NOW - timedelta(days=2))
        answer["commits"][1] = commit(2, NOW - timedelta(hours=1))
        _route_compare(github, "main", answer)
        _route_compare(github, sha(1), compare(1, files=["docs/a.md"]))
        verdict = assess(github, workflow="")
        assert verdict.kind == "ok"
        assert "1.0 h ago" in verdict.body


class TestTipCi:
    def test_the_newest_push_runs_conclusion(self):
        answer = runs(
            run(2, NOW - timedelta(hours=2), conclusion="failure"),
            run(2, NOW - timedelta(hours=1), conclusion="success"),
            run(1, NOW, conclusion="cancelled"),
        )
        assert drift.tip_ci(answer, sha(2)) == "success"

    def test_unfinished_is_its_status(self):
        assert (
            drift.tip_ci(runs(run(2, NOW, status="in_progress")), sha(2))
            == "in_progress"
        )

    def test_no_run(self):
        assert drift.tip_ci(runs(run(1, NOW)), sha(2)) == "no run"


class TestLagging:
    def lag(
        self,
        since,
        ci="success",
        grace=timedelta(hours=8),
        shas=(1,),
        clock="measured",
    ):
        return drift.lagging(
            LIVE, compare(*shas), since, ci=ci, now=NOW, grace=grace, clock=clock
        )

    def test_within_grace_is_ok(self):
        """The clock's push, never "in code since": unwalked, it may be docs only (CR 4)."""
        since = drift.Push(sha(1), NOW - timedelta(hours=8) + timedelta(minutes=1))
        assert self.lag(since, shas=(1, 2), clock="within_grace") == drift.Verdict(
            "ok",
            f"live {LIVE}, main {sha(2)[:12]}: 2 commits ahead, the clock started at the push "
            "of 2026-10-20T14:01:00Z (8.0 h ago; grace 8 h)",
            LIVE,
            sha(2)[:12],
            clock="within_grace",
        )

    def test_a_measured_clock_reads_as_before(self):
        """Within the walk limit the body is version 2's, byte for byte (#787)."""
        verdict = self.lag(drift.Push(sha(1), NOW - timedelta(hours=9)), shas=(1, 2))
        assert verdict.body == (
            f"live {LIVE}, main {sha(2)[:12]}: 2 commits ahead, the clock started at the push "
            "of 2026-10-20T13:00:00Z (9.0 h ago; grace 8 h). "
            "main's CI: success - scripts/deploy.sh"
        )
        assert verdict.clock == "measured"
        assert verdict.variables()["clock"] == "measured"

    def test_past_the_walk_limit_the_clock_is_a_bound(self):
        """The push the walk gave up at, or a later one, brought the code: so says the
        body, and ``clock`` says it without the prose (#787)."""
        verdict = self.lag(
            drift.Push(sha(9), NOW - timedelta(hours=25, minutes=12)),
            shas=tuple(range(1, 18)),
            clock="walk_limit",
        )
        assert (verdict.kind, verdict.clock) == ("lag", "walk_limit")
        assert verdict.body == (
            f"live {LIVE}, main {sha(17)[:12]}: 17 commits ahead, the clock started at the "
            "push of 2026-10-19T20:48:00Z or later (25.2 h ago; grace 8 h; walk limit 8 "
            "reached). main's CI: success - scripts/deploy.sh"
        )
        assert verdict.variables()["clock"] == "walk_limit"
        assert verdict.metadata() == {"fault": "lag"}, "the fault key is version 2's"

    def test_a_monitor_matching_version_2s_prefix_still_matches(self):
        """Up to the push's time, the walk-limit body is the measured one's."""
        since = drift.Push(sha(1), NOW - timedelta(hours=9))
        measured, bound = (
            self.lag(since, clock=c).body for c in ("measured", "walk_limit")
        )
        stamp = "the clock started at the push of 2026-10-20T13:00:00Z"
        assert measured.split(stamp)[0] == bound.split(stamp)[0]
        assert stamp in measured and stamp in bound

    def test_past_grace_is_a_lag_naming_mains_ci(self):
        verdict = self.lag(
            drift.Push(sha(1), NOW - timedelta(hours=8, minutes=30)), "failure"
        )
        assert (verdict.kind, verdict.status) == ("lag", "alert")
        assert verdict.body.endswith(
            "(8.5 h ago; grace 8 h). main's CI: failure - deploy.sh refuses it until CI passes"
        )

    def test_the_repos_own_grace_is_named(self):
        since = drift.Push(sha(1), NOW - timedelta(hours=2))
        verdict = self.lag(since, grace=timedelta(minutes=90))
        assert verdict.kind == "lag"
        assert "(2.0 h ago; grace 1.5 h)" in verdict.body

    def test_past_grace_with_green_ci_says_deploy(self):
        verdict = self.lag(drift.Push(sha(1), NOW - timedelta(days=2)))
        assert verdict.body.endswith("main's CI: success - scripts/deploy.sh")

    def test_past_grace_with_no_run_says_deploy_the_newest_green_commit(self):
        verdict = self.lag(drift.Push(sha(1), NOW - timedelta(days=2)), "no run")
        assert verdict.body.endswith(
            "main's CI: no run - scripts/deploy.sh <sha12>, the newest commit with a green run"
        )

    def test_one_commit_is_singular(self):
        assert "1 commit ahead," in self.lag(drift.Push(sha(1), NOW)).body


class Unrouted(Exception):
    """A path the test did not expect asked; assess must not swallow it."""


class FakeGitHub:
    """``get`` for :func:`assess`: answers by path, records each call."""

    def __init__(self) -> None:
        self.answers: dict[str, object] = {}
        self.calls: list[str] = []

    def route(self, path: str, answer: object) -> None:
        self.answers[path] = answer

    def __call__(self, path: str):
        self.calls.append(path)
        if path not in self.answers:
            raise Unrouted(path)
        answer = self.answers[path]
        if isinstance(answer, Exception):
            raise answer
        return answer


@pytest.fixture
def github() -> FakeGitHub:
    return FakeGitHub()


def assess(github, live=LIVE, **overrides):
    return drift.assess(live, now=NOW, get=github, config=config(**overrides))


def _route_compare(github: FakeGitHub, head: str, answer) -> None:
    github.route(f"compare/{LIVE}...{head}", answer)


class TestAssess:
    @pytest.mark.parametrize("revision", ["dev", "unknown", "../../x"])
    def test_unstamped_asks_github_nothing(self, github, revision):
        assert assess(github, revision).kind == "unstamped"
        assert not github.calls

    def test_in_sync_is_one_call(self, github):
        _route_compare(github, "main", compare(status="identical", files=[]))
        assert assess(github).kind == "ok"
        assert len(github.calls) == 1

    def test_docs_alone_never_ask_for_runs(self, github):
        _route_compare(github, "main", compare(1, files=["docs/a.md"]))
        assert assess(github).kind == "ok"
        assert len(github.calls) == 1

    def test_a_workflow_pushed_docs_commit_is_ok_at_any_age(self, github):
        answer = compare(1, files=[".skills/context-loss-ok", "docs/CONTEXT.md"])
        answer["commits"][0] = commit(1, NOW - timedelta(days=6))
        _route_compare(github, "main", answer)
        assert assess(github).kind == "ok"

    def test_code_within_grace_is_two_calls(self, github):
        _route_compare(github, "main", compare(1))
        github.route(RUNS_PATH, runs(run(1, NOW - timedelta(hours=1))))
        verdict = assess(github)
        assert verdict.kind == "ok"
        assert "1.0 h ago" in verdict.body
        assert verdict.clock == "measured", "main's own push, which counts (CR 4767)"
        assert len(github.calls) == 2

    def test_an_older_push_within_grace_is_not_shown_to_count(self, github):
        """Unwalked, the oldest push may be docs only: ok either way (CR 4)."""
        _route_compare(github, "main", compare(1, 2))
        github.route(
            RUNS_PATH,
            runs(run(1, NOW - timedelta(hours=2)), run(2, NOW - timedelta(hours=1))),
        )
        verdict = assess(github)
        assert (verdict.kind, verdict.clock) == ("ok", "within_grace")
        assert "2.0 h ago" in verdict.body
        assert len(github.calls) == 2

    def test_code_past_grace_is_a_lag(self, github):
        _route_compare(github, "main", compare(1))
        github.route(RUNS_PATH, runs(run(1, NOW - timedelta(hours=9))))
        verdict = assess(github)
        assert verdict.kind == "lag"
        assert verdict.clock == "measured", "main's own push, which counts"
        assert "main's CI: success" in verdict.body
        assert len(github.calls) == 2

    def test_the_repos_workflow_is_the_one_asked(self, github):
        _route_compare(github, "main", compare(1))
        path = RUNS_PATH.replace("ci.yml", "test.yml")
        github.route(path, runs(run(1, NOW - timedelta(hours=1))))
        assert assess(github, workflow="test.yml").kind == "ok"
        assert github.calls[-1] == path

    def test_the_repos_grace_is_the_one_used(self, github):
        _route_compare(github, "main", compare(1))
        github.route(RUNS_PATH, runs(run(1, NOW - timedelta(hours=1))))
        assert assess(github, grace="30m").kind == "lag"

    def test_old_docs_then_new_code_starts_the_clock_at_the_code(self, github):
        _route_compare(github, "main", compare(1, 2))
        github.route(
            RUNS_PATH,
            runs(run(1, NOW - timedelta(days=2)), run(2, NOW - timedelta(hours=1))),
        )
        _route_compare(github, sha(1), compare(1, files=["docs/a.md"]))
        verdict = assess(github)
        assert verdict.kind == "ok"
        assert "1.0 h ago" in verdict.body

    def test_old_code_then_new_docs_is_late(self, github):
        _route_compare(github, "main", compare(1, 2))
        github.route(
            RUNS_PATH,
            runs(run(1, NOW - timedelta(days=2)), run(2, NOW - timedelta(hours=1))),
        )
        _route_compare(github, sha(1), compare(1))
        verdict = assess(github)
        assert verdict.kind == "lag"
        assert "48.0 h ago" in verdict.body
        assert verdict.clock == "measured", "the walk found the push that counts"
        assert "or later" not in verdict.body

    @staticmethod
    def _docs_pushes_then_code(github: FakeGitHub, third: timedelta) -> None:
        """Pushes 4 and 3 days ago, docs only; a third *third* ago; main now."""
        _route_compare(github, "main", compare(1, 2, 3, 4))
        github.route(
            RUNS_PATH,
            runs(
                run(1, NOW - timedelta(days=4)),
                run(2, NOW - timedelta(days=3)),
                run(3, NOW - third),
                run(4, NOW),
            ),
        )
        for n in (1, 2, 3):
            _route_compare(github, sha(n), compare(n, files=["docs/a.md"]))

    def test_an_old_tip_with_no_run_on_new_code_is_not_late(self, github):
        """Code pushed 2 h ago under a no-run commit written 3 days ago (CR 10)."""
        answer = compare(1, 2)
        answer["commits"][1] = commit(2, NOW - timedelta(days=3))
        _route_compare(github, "main", answer)
        github.route(RUNS_PATH, runs(run(1, NOW - timedelta(hours=2))))
        verdict = assess(github)
        assert verdict.kind == "ok"
        assert "2.0 h ago" in verdict.body

    def test_the_walk_stops_at_the_first_push_inside_the_grace(self, github):
        """It, or a newer push, brought the code: ok either way (CR 14)."""
        _route_compare(github, "main", compare(1, 2, 3))
        github.route(
            RUNS_PATH,
            runs(
                run(1, NOW - timedelta(days=2)),
                run(2, NOW - timedelta(hours=1)),
                run(3, NOW),
            ),
        )
        _route_compare(github, sha(1), compare(1, files=["docs/a.md"]))
        verdict = assess(github)
        assert verdict.kind == "ok"
        assert "1.0 h ago" in verdict.body
        assert verdict.clock == "within_grace", "push 2 was never asked about"
        assert f"compare/{LIVE}...{sha(2)}" not in github.calls

    def test_the_walk_stops_at_its_limit_at_the_first_push_unchecked(
        self, github, monkeypatch
    ):
        """Pushes 1 and 2 are known not to count: the code came with 3 at the earliest."""
        monkeypatch.setattr(drift, "WALK_LIMIT", 2)
        self._docs_pushes_then_code(github, timedelta(days=2))
        verdict = assess(github)
        assert verdict.kind == "lag", "the code may be as old as push 3"
        assert "48.0 h ago" in verdict.body
        assert verdict.clock == "walk_limit"
        assert "the push of 2026-10-18T22:00:00Z or later (48.0 h ago" in verdict.body
        assert "; walk limit 2 reached)" in verdict.body
        assert len(github.calls) == 2 + 2

    def test_past_the_limit_recent_code_is_not_late(self, github, monkeypatch):
        monkeypatch.setattr(drift, "WALK_LIMIT", 2)
        self._docs_pushes_then_code(github, timedelta(hours=1))
        verdict = assess(github)
        assert (verdict.kind, verdict.clock) == ("ok", "walk_limit")
        assert "or later (1.0 h ago; grace 8 h; walk limit 2 reached)" in verdict.body

    def test_a_walk_that_reaches_mains_push_is_measured(self, github, monkeypatch):
        """As many pushes before main's as the limit: every one is asked about, and
        main's own push counts, so the clock is no bound (#787)."""
        monkeypatch.setattr(drift, "WALK_LIMIT", 3)
        self._docs_pushes_then_code(github, timedelta(days=2))
        verdict = assess(github)
        assert verdict.clock == "measured"
        assert "or later" not in verdict.body and "walk limit" not in verdict.body
        assert len(github.calls) == 2 + 3

    @pytest.mark.parametrize(
        ("answer", "kind"),
        [
            (compare(status="identical", files=[]), "ok"),
            (compare(1, files=["docs/a.md"]), "ok"),
            (compare(1, status="diverged"), "off_main"),
        ],
    )
    def test_a_verdict_with_no_clock_names_none(self, github, answer, kind):
        _route_compare(github, "main", answer)
        verdict = assess(github)
        assert (verdict.kind, verdict.clock) == (kind, "")

    def test_the_most_a_run_asks_is_two_plus_the_walk(self, github):
        """The budget C3 sized: 60 anonymous calls an hour, shared with deploy.sh."""
        assert drift.WALK_LIMIT == 8
        _route_compare(github, "main", compare(*range(1, 12)))
        github.route(
            RUNS_PATH,
            runs(*(run(n, NOW - timedelta(days=12 - n)) for n in range(1, 12))),
        )
        for n in range(1, 11):
            _route_compare(github, sha(n), compare(n, files=["docs/a.md"]))
        verdict = assess(github)
        assert len(github.calls) == 2 + drift.WALK_LIMIT
        # The shipped limit's own wording, as replicator met it (#787, CR 4768).
        assert verdict.clock == "walk_limit"
        assert "or later (" in verdict.body
        assert "; walk limit 8 reached). main's CI:" in verdict.body


class TestAssessWhenGitHubCannotSay:
    """Silent: no check-in at all, so a long outage ends in co-status's ``missing``."""

    def test_a_refusal_is_silent_with_githubs_message(self, github):
        _route_compare(
            github, "main", drift.GitHubSilent("403 API rate limit exceeded.")
        )
        verdict = assess(github)
        assert verdict == drift.Verdict(
            "silent", "GitHub did not answer: 403 API rate limit exceeded.", LIVE
        )
        assert verdict.status is None

    def test_live_unknown_to_github_is_off_main(self, github):
        """A base GitHub does not know, in a repo it shows: not on main (CR 2)."""
        _route_compare(github, "main", drift.GitHubNotFound("404 Not Found"))
        github.route("", {"full_name": REPO})
        verdict = assess(github)
        assert verdict.kind == "off_main"
        assert verdict.body.startswith(
            f"GitHub does not know live {LIVE} (404 Not Found)"
        )

    def test_a_repo_github_does_not_show_is_silent_never_off_main(self, github):
        """A private repo read anonymously, or by a token without access, is a 404
        everywhere: silence, never an alert an hour (C3)."""
        _route_compare(github, "main", drift.GitHubNotFound("404 Not Found"))
        github.route("", drift.GitHubNotFound("404 Not Found"))
        verdict = assess(github)
        assert verdict.kind == "silent"
        assert f"GitHub does not show {REPO}" in verdict.body
        assert github.calls == [f"compare/{LIVE}...main", ""]

    def test_a_404_on_anything_else_is_silent(self, github):
        _route_compare(github, "main", compare(1))
        github.route(RUNS_PATH, drift.GitHubNotFound("404 Not Found"))
        verdict = assess(github)
        assert verdict == drift.Verdict(
            "silent", "GitHub did not answer: 404 Not Found", LIVE
        )

    @pytest.mark.parametrize(
        "answer", [{"status": "ahead"}, {"status": "ahead", "commits": 3}]
    )
    def test_unexpected_json_is_silent(self, github, answer, capsys):
        _route_compare(github, "main", answer)
        verdict = assess(github)
        assert verdict.kind == "silent"
        assert "not the JSON expected" in verdict.body

    def test_unexpected_json_leaves_its_traceback_in_the_journal(self, github, capsys):
        """A bug here would read as GitHub's fault without it (CR 3)."""
        _route_compare(github, "main", {"status": "ahead"})
        assess(github)
        (line,) = capsys.readouterr().out.splitlines()
        logged = json.loads(line)
        assert logged["level"] == "WARNING"
        assert "KeyError" in logged["traceback"]


# --- HTTP, against local stubs -----------------------------------------------


class HttpStub:
    """A local HTTP server answering by (method, path); records each request."""

    def __init__(self) -> None:
        self.routes: dict[tuple[str, str], tuple[int, object, float]] = {}
        self.requests: list[dict] = []
        stub = self

        class Handler(BaseHTTPRequestHandler):
            def _serve(self) -> None:
                length = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(length) if length else b""
                stub.requests.append(
                    {
                        "method": self.command,
                        "path": self.path,
                        "headers": self.headers,
                        "body": body,
                    }
                )
                code, answer, delay = stub.routes.get(
                    (self.command, self.path), (404, {"message": "Not Found"}, 0)
                )
                if delay:
                    time.sleep(delay)
                raw = (
                    answer if isinstance(answer, bytes) else json.dumps(answer).encode()
                )
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            do_GET = do_POST = _serve

            def log_message(self, *args) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def route(self, method, path, code=200, body=None, delay=0.0) -> None:
        self.routes[(method, path)] = (code, {} if body is None else body, delay)

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def http_stub():
    stub = HttpStub()
    yield stub
    stub.close()


@pytest.fixture
def status_stub():
    stub = HttpStub()
    yield stub
    stub.close()


@pytest.fixture
def garbled_http():
    """A server that answers anything with a line that is not HTTP."""
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen()

    def serve() -> None:
        while True:
            try:
                conn, _ = listener.accept()
            except OSError:
                return
            with conn:
                conn.recv(65536)
                conn.sendall(b"garbage\r\n\r\n")

    threading.Thread(target=serve, daemon=True).start()
    yield f"http://127.0.0.1:{listener.getsockname()[1]}"
    listener.close()


BASE = f"/repos/{REPO}"


class TestTheGetter:
    """``github()``: the repo's REST API, anonymous or by token, bounded."""

    def test_an_answer_is_its_json_object(self, http_stub):
        http_stub.route("GET", f"{BASE}/compare/a...main", body={"status": "identical"})
        get = drift.github(config(), api=http_stub.url)
        assert get("compare/a...main") == {"status": "identical"}
        (request,) = http_stub.requests
        assert request["headers"]["Accept"] == "application/vnd.github+json"
        assert "Authorization" not in request["headers"]

    def test_the_empty_path_is_the_repo_itself(self, http_stub):
        http_stub.route("GET", BASE, body={"full_name": REPO})
        assert drift.github(config(), api=http_stub.url)("") == {"full_name": REPO}

    def test_a_token_is_a_bearer_header(self, http_stub):
        http_stub.route("GET", f"{BASE}/x", body={})
        drift.github(config(auth="token"), token="ghp_t0ken", api=http_stub.url)("x")
        (request,) = http_stub.requests
        assert request["headers"]["Authorization"] == "Bearer ghp_t0ken"

    def test_the_default_is_github(self):
        assert drift.GITHUB_API == "https://api.github.com"

    def test_a_refusal_names_githubs_message(self, http_stub):
        http_stub.route(
            "GET", f"{BASE}/x", 403, {"message": "API rate limit exceeded."}
        )
        with pytest.raises(
            drift.GitHubSilent, match=r"^403 API rate limit exceeded\.$"
        ):
            drift.github(config(), api=http_stub.url)("x")

    def test_a_404_is_its_own_kind(self, http_stub):
        http_stub.route("GET", f"{BASE}/x", 404, {"message": "Not Found"})
        with pytest.raises(drift.GitHubNotFound, match="^404 Not Found$"):
            drift.github(config(), api=http_stub.url)("x")

    def test_an_error_page_that_is_not_json_is_its_status(self, http_stub):
        http_stub.route("GET", f"{BASE}/x", 502, b"<html>Bad gateway</html>")
        with pytest.raises(drift.GitHubSilent, match="^502$"):
            drift.github(config(), api=http_stub.url)("x")

    @pytest.mark.parametrize("body", [b"<html>", b"[]", b""], ids=repr)
    def test_an_answer_that_is_not_a_json_object_is_refused(self, http_stub, body):
        http_stub.route("GET", f"{BASE}/x", 200, body)
        with pytest.raises(drift.GitHubSilent, match="not a JSON object"):
            drift.github(config(), api=http_stub.url)("x")

    def test_unreachable_is_silent(self):
        with pytest.raises(drift.GitHubSilent, match="^URLError"):
            drift.github(config(), api="http://127.0.0.1:9")("x")

    def test_an_answer_that_is_not_http_is_silent(self, garbled_http):
        with pytest.raises(drift.GitHubSilent, match="^BadStatusLine"):
            drift.github(config(), api=garbled_http)("x")

    def test_every_call_shares_one_deadline(self, http_stub, monkeypatch):
        """Bounded inside the unit's TimeoutStartSec, however many calls the walk makes."""
        now = [0.0]
        monkeypatch.setattr(drift, "time", SimpleNamespace(monotonic=lambda: now[0]))
        monkeypatch.setattr(drift, "CHECK_TIMEOUT_SECONDS", 10)
        http_stub.route("GET", f"{BASE}/x", body={})
        http_stub.route("GET", f"{BASE}/y", body={}, delay=0.5)
        get = drift.github(config(), api=http_stub.url)
        get("x")
        now[0] = 9.875  # this call gets the 0.125 s left, not 10 s
        with pytest.raises(
            drift.GitHubSilent, match=r"^TimeoutError: .*\(timeout 0\.125 s\)$"
        ):
            get("y")

    def test_past_the_deadline_no_call_starts(self, http_stub, monkeypatch):
        monkeypatch.setattr(drift, "CHECK_TIMEOUT_SECONDS", 0)
        with pytest.raises(
            drift.GitHubSilent, match="^Timeout: no GitHub call starts past 0 s$"
        ):
            drift.github(config(), api=http_stub.url)("x")
        assert http_stub.requests == []


# --- the command, end to end -------------------------------------------------

MONITOR = "01M46EXP45TVCVAMQXK043N1Q7"
KEY = "sk-test-0123456789abcdef"
TOKEN = "github_pat_0123456789"
CHECKIN = f"/api/v1/monitors/{MONITOR}/checkin"


def pyproject(checkin_url: str, **table) -> str:
    values = {**TABLE, "monitor": MONITOR, "checkin_url": checkin_url, **table}
    lines = ['[project]\nname = "acme"\n\n[tool.deploying-releases.drift]']
    lines += [f"{k} = {json.dumps(v)}" for k, v in values.items() if v is not None]
    return "\n".join(lines) + "\n"


class World:
    """GitHub and co-status as local stubs; a release whose REVISION is ``LIVE``."""

    def __init__(self, tmp: Path, github, status, monkeypatch) -> None:
        self.github, self.status = github, status
        self.release = tmp / "release"
        self.release.mkdir()
        self.revision = self.release / "REVISION"
        self.revision.write_text(f"{LIVE}\n")
        self.table()
        # Version 2's host half: the drift unit in the release, installed as is.
        self.host = tmp / "host"
        self.unit_dir = self.host / "etc" / "systemd" / "system"
        self.unit_dir.mkdir(parents=True)
        (self.release / "deploy").mkdir()
        self.ship(
            "acme-drift.service",
            "[Service]\nWorkingDirectory=/srv/acme/live\n"
            "ExecStart=/usr/bin/python3 scripts/deploy_drift.py\n",
        )
        monkeypatch.setattr(drift, "HOST", self.host)
        self.credentials = tmp / "credentials"
        self.credentials.mkdir()
        (self.credentials / "status-checkin-key").write_text(f"{KEY}\n")
        monkeypatch.setattr(drift, "RELEASE", self.release)
        monkeypatch.setattr(drift, "GITHUB_API", github.url)
        monkeypatch.setenv("CREDENTIALS_DIRECTORY", str(self.credentials))
        status.route("POST", CHECKIN, 202, {"monitor_id": MONITOR, "state": "ok"})

    def table(self, **table) -> None:
        base = table.pop("checkin_url", f"{self.status.url}/api/v1/monitors")
        text = pyproject(base, **table)
        (self.release / "pyproject.toml").write_text(text)

    def ship(self, name: str, text: str, installed: str | None = None) -> None:
        """A unit or host config in the release; on the host as *installed*, or as is."""
        (self.release / "deploy" / name).write_text(text)
        (self.unit_dir / name).write_text(text if installed is None else installed)

    def lag(self, *, hours: float, files=("src/acme/api.py",)) -> None:
        """main one push ahead of live, *hours* ago, touching *files*."""
        self.github.route(
            "GET", f"{BASE}/compare/{LIVE}...main", body=compare(1, files=files)
        )
        at = datetime.now(UTC) - timedelta(hours=hours)
        self.github.route("GET", f"{BASE}/{RUNS_PATH}", body=runs(run(1, at)))

    def checkins(self) -> list[dict]:
        return [json.loads(r["body"]) for r in self.status.requests]


@pytest.fixture
def world(tmp_path, http_stub, status_stub, monkeypatch) -> World:
    return World(tmp_path, http_stub, status_stub, monkeypatch)


def records(capsys) -> list[dict]:
    return [json.loads(line) for line in capsys.readouterr().out.splitlines() if line]


def outcome(capsys) -> dict:
    (found,) = [r for r in records(capsys) if r["message"].startswith("drift check")]
    return found


class TestTheCommand:
    def test_in_sync_is_an_ok_with_every_variable_and_no_metadata(self, world, capsys):
        world.github.route(
            "GET",
            f"{BASE}/compare/{LIVE}...main",
            body=compare(status="identical", files=[]),
        )
        assert drift.main([]) == 0
        (checkin_body,) = world.checkins()
        assert checkin_body == {
            "status": "ok",
            "variables": {
                "kind": "ok",
                "live": LIVE,
                "main": LIVE,
                "body": f"live {LIVE} is main",
                "host": "",
                "clock": "",
            },
        }
        logged = outcome(capsys)
        assert logged["level"] == "INFO"
        assert (logged["revision"], logged["kind"], logged["checkin"]) == (
            LIVE,
            "ok",
            202,
        )
        assert logged["clock"] == ""
        assert logged["message"] == "drift check", "verify_next_tick's message"

    def test_a_runtime_lag_past_the_grace_alerts_with_its_fault(self, world, capsys):
        world.lag(hours=9)
        assert drift.main([]) == 0
        (checkin_body,) = world.checkins()
        assert checkin_body["status"] == "alert"
        assert checkin_body["metadata"] == {"fault": "lag"}
        assert checkin_body["variables"]["main"] == sha(1)[:12]
        assert (
            "main's CI: success - scripts/deploy.sh"
            in checkin_body["variables"]["body"]
        )
        logged = outcome(capsys)
        assert (logged["level"], logged["kind"], logged["checkin"]) == (
            "WARNING",
            "lag",
            202,
        )
        assert logged["clock"] == checkin_body["variables"]["clock"] == "measured"

    def test_a_lag_past_the_walk_limit_says_its_clock_is_a_bound(
        self, world, capsys, monkeypatch
    ):
        """CannObserv/replicator, 2026-12-16: nine docs pushes, then code (#787)."""
        monkeypatch.setattr(drift, "WALK_LIMIT", 1)
        world.github.route(
            "GET", f"{BASE}/compare/{LIVE}...main", body=compare(1, 2, 3)
        )
        now = datetime.now(UTC)
        world.github.route(
            "GET",
            f"{BASE}/{RUNS_PATH}",
            body=runs(*(run(n, now - timedelta(days=4 - n)) for n in (1, 2, 3))),
        )
        world.github.route(
            "GET",
            f"{BASE}/compare/{LIVE}...{sha(1)}",
            body=compare(1, files=["docs/a.md"]),
        )
        assert drift.main([]) == 0
        (checkin_body,) = world.checkins()
        assert checkin_body["metadata"] == {"fault": "lag"}
        assert checkin_body["variables"]["clock"] == "walk_limit"
        assert (
            " or later (48.0 h ago; grace 8 h; walk limit 1 reached). "
            in (checkin_body["variables"]["body"])
        )
        logged = outcome(capsys)
        assert (logged["kind"], logged["clock"]) == ("lag", "walk_limit")

    def test_a_docs_only_lag_is_ok_however_old(self, world):
        world.lag(hours=72, files=["docs/x.md", "deploy/sysctl.d/60-acme.conf"])
        assert drift.main([]) == 0
        (checkin_body,) = world.checkins()
        assert checkin_body["status"] == "ok"
        assert "metadata" not in checkin_body

    def test_a_runtime_lag_within_the_grace_is_ok(self, world):
        world.lag(hours=1)
        assert drift.main([]) == 0
        assert world.checkins()[0]["status"] == "ok"

    @pytest.mark.parametrize(("content", "which"), [(None, "dev"), ("", "unknown")])
    def test_an_unstamped_release_alerts_asking_github_nothing(
        self, world, content, which
    ):
        if content is None:
            world.revision.unlink()
        else:
            world.revision.write_text(content)
        assert drift.main([]) == 0
        assert world.github.requests == []
        (checkin_body,) = world.checkins()
        assert checkin_body["metadata"] == {"fault": "unstamped"}
        assert checkin_body["variables"]["live"] == "unknown"
        assert f"({which}" in checkin_body["variables"]["body"]

    def test_the_check_in_is_one_post_with_the_key_in_its_header_only(
        self, world, capsys
    ):
        world.lag(hours=1)
        drift.main([])
        (request,) = world.status.requests
        assert (request["method"], request["path"]) == ("POST", CHECKIN)
        assert request["headers"]["X-API-Key"] == KEY
        assert KEY not in request["body"].decode()
        assert KEY not in capsys.readouterr().out

    def test_the_check_in_goes_to_the_tables_base(self, world):
        """co-status is the table's, committed and reviewed: never a host's setting."""
        world.lag(hours=1)
        drift.main([])
        assert world.status.requests, "the stub's base came from pyproject.toml"

    def test_github_silent_sends_nothing_and_fails(self, world, capsys):
        """Never a false ok: silence, which co-status's grace turns into missing."""
        world.github.route(
            "GET", f"{BASE}/compare/{LIVE}...main", 403, {"message": "limited"}
        )
        assert drift.main([]) == 1
        assert world.status.requests == []
        logged = outcome(capsys)
        assert (logged["level"], logged["kind"], logged["checkin"]) == (
            "WARNING",
            "silent",
            None,
        )
        assert "limited" in logged["body"]

    @pytest.mark.parametrize(
        ("code", "body", "reason"),
        [
            (500, b"oops", "500"),
            (401, {"detail": "invalid API key"}, "401 invalid API key"),
            (422, {"detail": {"section": "title", "message": "undefined"}}, "422"),
            (200, {}, "200"),
        ],
    )
    def test_status_refusing_fails_once_with_no_retry(
        self, world, capsys, code, body, reason
    ):
        world.lag(hours=9)
        world.status.route("POST", CHECKIN, code, body)
        assert drift.main([]) == 1
        assert len(world.status.requests) == 1
        logged = outcome(capsys)
        assert logged["level"] == "ERROR"
        assert logged["checkin"].startswith(f"failed: {reason}")

    def test_status_unreachable_fails(self, world, capsys):
        world.lag(hours=1)
        world.table(checkin_url="http://127.0.0.1:9/api/v1/monitors")
        assert drift.main([]) == 1
        assert outcome(capsys)["checkin"].startswith("failed: URLError")

    def test_no_key_fails_without_asking_status(self, world, capsys):
        (world.credentials / "status-checkin-key").write_text(
            "\n"
        )  # SetCredential's fallback
        world.lag(hours=1)
        assert drift.main([]) == 1
        assert world.status.requests == []
        assert "status-checkin-key" in outcome(capsys)["checkin"]

    def test_a_malformed_key_never_reaches_the_journal(self, world, capsys):
        """A key pasted with a line break in it (processor CR 1)."""
        (world.credentials / "status-checkin-key").write_text(f"{KEY}\n{KEY}\n")
        world.lag(hours=1)
        assert drift.main([]) == 1
        assert world.status.requests == []
        out = capsys.readouterr().out
        assert KEY not in out
        assert '"message": "drift check"' in out

    def test_no_monitor_runs_the_check_and_sends_nothing(self, world, capsys):
        """The unit may ship before its monitor exists."""
        world.table(monitor=None)
        world.lag(hours=1)
        assert drift.main([]) == 1
        assert world.status.requests == []
        assert world.github.requests, "the check ran"
        assert outcome(capsys)["checkin"] == "not sent: missing monitor"

    def test_both_missing_are_named_in_one_line(self, world, capsys):
        world.table(monitor=None)
        (world.credentials / "status-checkin-key").write_text("\n")
        world.lag(hours=1)
        assert drift.main([]) == 1
        assert outcome(capsys)["checkin"] == (
            "not sent: missing monitor, the status-checkin-key credential"
        )

    @pytest.mark.parametrize(
        "bad", [{"monitor": "../../admin"}, {"grace": "soon"}, {"x": 1}]
    )
    def test_a_wrong_table_is_refused_unasked(self, world, capsys, bad):
        world.table(**bad)
        assert drift.main([]) == 2
        assert world.status.requests == [] and world.github.requests == []
        (logged,) = records(capsys)
        assert (logged["message"], logged["level"]) == ("drift check refused", "ERROR")

    def test_no_table_is_refused_unasked(self, world, capsys):
        (world.release / "pyproject.toml").write_text('[project]\nname = "acme"\n')
        assert drift.main([]) == 2
        assert world.github.requests == []
        assert "[tool.deploying-releases.drift]" in outcome(capsys)["errors"]

    def test_test_alert_sends_one_alert_and_asks_github_nothing(self, world, capsys):
        assert drift.main(["--test-alert"]) == 0
        assert world.github.requests == []
        (checkin_body,) = world.checkins()
        assert checkin_body["status"] == "alert"
        assert checkin_body["metadata"] == {"fault": "test"}
        assert set(checkin_body["variables"]) == {
            "kind",
            "live",
            "main",
            "body",
            "host",
            "clock",
        }, "every variable a template may name, so the test alert proves it renders"
        assert checkin_body["variables"]["live"] == LIVE
        assert "sent by hand" in checkin_body["variables"]["body"]
        assert outcome(capsys)["kind"] == "test"


class TestAPrivateRepo:
    """C3: anonymous for a public repo; a private one supplies ``LoadCredential=
    github-token``, or the check refuses to start, never alerts."""

    @pytest.mark.parametrize("token", [None, "\n", f"{TOKEN}\n{TOKEN}\n"], ids=repr)
    def test_no_usable_token_exits_2_before_any_request(self, world, capsys, token):
        world.table(auth="token")
        if token is not None:
            (world.credentials / "github-token").write_text(token)
        world.lag(hours=9)
        assert drift.main([]) == 2
        assert world.github.requests == [], "never anonymous instead"
        assert world.status.requests == [], "never an alert"
        logged = outcome(capsys)
        assert logged["message"] == "drift check refused"
        assert "github-token" in logged["errors"]
        assert TOKEN not in json.dumps(logged)

    def test_a_test_alert_needs_no_token(self, world):
        """CR 3718: it asks GitHub nothing, so proving the channel never waits on one."""
        world.table(auth="token")
        assert drift.main(["--test-alert"]) == 0
        assert world.github.requests == []
        assert world.checkins()[0]["metadata"] == {"fault": "test"}

    def test_the_token_reaches_github_and_nothing_else(self, world, capsys):
        world.table(auth="token")
        (world.credentials / "github-token").write_text(f"{TOKEN}\n")
        world.lag(hours=1)
        assert drift.main([]) == 0
        assert {r["headers"]["Authorization"] for r in world.github.requests} == {
            f"Bearer {TOKEN}"
        }
        (request,) = world.status.requests
        assert TOKEN not in request["body"].decode()
        assert "Authorization" not in request["headers"]
        assert TOKEN not in capsys.readouterr().out

    def test_anonymous_sends_no_token_even_when_one_is_there(self, world):
        (world.credentials / "github-token").write_text(f"{TOKEN}\n")
        world.lag(hours=1)
        assert drift.main([]) == 0
        assert all("Authorization" not in r["headers"] for r in world.github.requests)

    def test_anonymous_on_a_repo_github_does_not_show_is_silent(self, world, capsys):
        """The hazard C3 named: every copy read this 404 as off main, an alert an hour."""
        world.github.route(
            "GET", f"{BASE}/compare/{LIVE}...main", 404, {"message": "Not Found"}
        )
        world.github.route("GET", BASE, 404, {"message": "Not Found"})
        assert drift.main([]) == 1
        assert world.status.requests == []
        assert outcome(capsys)["kind"] == "silent"


class TestTheHostHalf:
    """#741: one run, one check-in, the host's finding by precedence (decision 2)."""

    def in_sync(self, world) -> None:
        world.github.route(
            "GET",
            f"{BASE}/compare/{LIVE}...main",
            body=compare(status="identical", files=[]),
        )

    def test_a_unit_differing_from_live_alerts_while_github_is_in_sync(
        self, world, capsys
    ):
        self.in_sync(world)
        world.ship("acme-api.service", "[Service]\n", installed="[Service]\nNice=5\n")
        assert drift.main([]) == 0
        (checkin_body,) = world.checkins()
        assert checkin_body["metadata"] == {"fault": "unit"}
        assert checkin_body["variables"]["body"].startswith(
            "installed acme-api.service differs"
        )
        assert checkin_body["variables"]["main"] == LIVE
        logged = outcome(capsys)
        assert (logged["kind"], logged["checkin"]) == ("unit", 202)
        assert logged["host"] == [checkin_body["variables"]["host"]]

    def test_a_host_config_alone_is_its_own_fault(self, world):
        self.in_sync(world)
        world.ship("60-acme.conf", "a\n", installed="b\n")
        world.table(host_configs=["60-acme.conf=/etc/systemd/system/60-acme.conf"])
        assert drift.main([]) == 0
        assert world.checkins()[0]["metadata"] == {"fault": "host_config"}

    def test_lag_outranks_a_host_config_and_the_body_names_both(self, world):
        world.lag(hours=9)
        world.ship("60-acme.conf", "a\n", installed="b\n")
        world.table(host_configs=["60-acme.conf=/etc/systemd/system/60-acme.conf"])
        assert drift.main([]) == 0
        (checkin_body,) = world.checkins()
        assert checkin_body["metadata"] == {"fault": "lag"}
        assert (
            "host config deploy/60-acme.conf differs"
            in checkin_body["variables"]["body"]
        )

    def test_a_host_finding_is_sent_when_github_is_silent(self, world, capsys):
        """v1 sent nothing then; a local finding needs no GitHub."""
        world.github.route(
            "GET", f"{BASE}/compare/{LIVE}...main", 403, {"message": "limited"}
        )
        world.ship("acme-api.service", "[Service]\n", installed="[Service]\nNice=5\n")
        assert drift.main([]) == 0
        (checkin_body,) = world.checkins()
        assert checkin_body["metadata"] == {"fault": "unit"}
        assert "GitHub did not answer: 403 limited" in checkin_body["variables"]["body"]

    def test_a_drop_in_is_a_unit_fault(self, world):
        self.in_sync(world)
        drop_in = world.unit_dir / "acme-drift.service.d" / "override.conf"
        drop_in.parent.mkdir()
        drop_in.write_text("[Service]\nEnvironment=X=1\n")
        assert drift.main([]) == 0
        assert world.checkins()[0]["metadata"] == {"fault": "unit"}

    def test_a_bug_in_the_host_half_keeps_githubs_alert(self, world, monkeypatch):
        """CR 4325: a fault already in hand is never lost to silence."""
        world.github.route(
            "GET",
            f"{BASE}/compare/{LIVE}...main",
            body=compare(1, status="diverged"),
        )

        def broken(*_):
            raise KeyError("x")

        monkeypatch.setattr(drift, "host_drift", broken)
        assert drift.main([]) == 0
        (checkin_body,) = world.checkins()
        assert checkin_body["metadata"] == {"fault": "off_main"}
        assert "the host check failed" in checkin_body["variables"]["body"]

    def test_a_bug_in_the_host_half_keeps_githubs_clock(
        self, world, capsys, monkeypatch
    ):
        world.lag(hours=9)

        def broken(*_):
            raise KeyError("x")

        monkeypatch.setattr(drift, "host_drift", broken)
        assert drift.main([]) == 0
        (checkin_body,) = world.checkins()
        assert checkin_body["variables"]["clock"] == "measured"
        assert outcome(capsys)["clock"] == "measured"

    def test_a_bug_in_the_host_half_is_silence(self, world, capsys, monkeypatch):
        """Never a false ok: the traceback, then no check-in, which the grace reads."""
        self.in_sync(world)

        def broken(*_):
            raise KeyError("x")

        monkeypatch.setattr(drift, "host_drift", broken)
        assert drift.main([]) == 1
        assert world.status.requests == []
        found = records(capsys)
        assert found[0]["message"] == "unexpected host check"
        assert "KeyError" in found[0]["traceback"]

    @pytest.mark.parametrize(
        ("content", "which"),
        [(None, "dev"), ("", "unknown"), ("not-a-sha\n", "not-a-sha")],
    )
    def test_a_bug_in_the_host_half_keeps_an_unstamped_live_unknown(
        self, world, capsys, monkeypatch, content, which
    ):
        """#795: the rebuilt alert sends the verdict's ``live``, never the raw REVISION.

        An empty REVISION already reads ``unknown`` raw; ``dev`` and a REVISION
        that names no commit are the cases version 3 sent as they were."""
        if content is None:
            world.revision.unlink()
        else:
            world.revision.write_text(content)

        def broken(*_):
            raise KeyError("x")

        monkeypatch.setattr(drift, "host_drift", broken)
        assert drift.main([]) == 0
        (checkin_body,) = world.checkins()
        assert checkin_body["metadata"] == {"fault": "unstamped"}
        assert checkin_body["variables"]["live"] == "unknown"
        assert which in checkin_body["variables"]["body"]
        assert "the host check failed" in checkin_body["variables"]["body"]
        assert outcome(capsys)["revision"] == which, "the record keeps the raw value"

    def test_a_bug_in_the_host_half_keeps_githubs_fields_in_silence(
        self, world, capsys, monkeypatch
    ):
        """#795: the silent rebuild keeps what GitHub settled: only the kind
        changes, and the body adds the host failure (CR 4916)."""
        world.lag(hours=1)

        def broken(*_):
            raise KeyError("x")

        monkeypatch.setattr(drift, "host_drift", broken)
        assert drift.main([]) == 1
        assert world.status.requests == []
        logged = outcome(capsys)
        assert (logged["kind"], logged["main"], logged["clock"]) == (
            "silent",
            compare(1)["commits"][-1]["sha"][:12],
            "measured",
        )
        assert logged["body"].startswith(f"live {LIVE}, main ")
        assert logged["body"].endswith(
            "; the host check failed (its traceback is in the journal)"
        )

    def test_a_bug_in_the_host_half_keeps_why_github_was_silent(
        self, world, capsys, monkeypatch
    ):
        """CR 4916: when both halves fail, the one record names both causes."""
        world.github.route(
            "GET", f"{BASE}/compare/{LIVE}...main", 403, {"message": "limited"}
        )

        def broken(*_):
            raise KeyError("x")

        monkeypatch.setattr(drift, "host_drift", broken)
        assert drift.main([]) == 1
        assert world.status.requests == []
        body = outcome(capsys)["body"]
        assert "GitHub did not answer: 403 limited" in body
        assert "the host check failed" in body

    def test_a_test_alert_reads_no_host(self, world, monkeypatch):
        monkeypatch.setattr(drift, "host_drift", None)
        assert drift.main(["--test-alert"]) == 0


def test_run_as_the_unit_runs_it_from_a_release(tmp_path, status_stub):
    """``python scripts/deploy_drift.py`` from a release reads the REVISION and
    pyproject.toml beside it, never the cwd's. Unstamped asks GitHub nothing."""
    release = tmp_path / "releases" / "0123456789ab"
    (release / "scripts").mkdir(parents=True)
    shutil.copy(DRIFT, release / "scripts" / "deploy_drift.py")
    (release / "pyproject.toml").write_text(
        pyproject(f"{status_stub.url}/api/v1/monitors")
    )
    (tmp_path / "credentials").mkdir()
    (tmp_path / "credentials" / "status-checkin-key").write_text(f"{KEY}\n")
    status_stub.route("POST", CHECKIN, 202, {})
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "REVISION").write_text(f"{LIVE}\n")
    result = subprocess.run(
        [sys.executable, "-B", str(release / "scripts" / "deploy_drift.py")],
        cwd=elsewhere,
        capture_output=True,
        text=True,
        env=clean_env({"CREDENTIALS_DIRECTORY": str(tmp_path / "credentials")}),
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    (checkin_body,) = [json.loads(r["body"]) for r in status_stub.requests]
    assert checkin_body["metadata"] == {"fault": "unstamped"}, (
        "the release's REVISION: none"
    )


def test_a_private_repo_with_no_token_refuses_as_the_unit_runs_it(tmp_path):
    release = tmp_path / "release"
    (release / "scripts").mkdir(parents=True)
    shutil.copy(DRIFT, release / "scripts" / "deploy_drift.py")
    (release / "REVISION").write_text(f"{LIVE}\n")
    (release / "pyproject.toml").write_text(
        pyproject("http://127.0.0.1:9", auth="token")
    )
    result = subprocess.run(
        [sys.executable, "-B", str(release / "scripts" / "deploy_drift.py")],
        capture_output=True,
        text=True,
        env=clean_env({"CREDENTIALS_DIRECTORY": str(tmp_path)}),
        timeout=60,
    )
    assert result.returncode == 2, result.stdout + result.stderr
    assert "drift check refused" in result.stdout


def test_the_module_imports_only_the_stdlib():
    """One file, nothing of the consumer's: it runs from any release's venv."""
    probe = (
        "import sys, runpy; before = set(sys.modules); "
        f"runpy.run_path({str(DRIFT)!r}, run_name='x'); "
        "print(sorted(m.split('.')[0] for m in set(sys.modules) - before "
        "if m.split('.')[0] not in sys.stdlib_module_names))"
    )
    out = subprocess.run(
        [sys.executable, "-B", "-c", probe], capture_output=True, text=True, check=True
    ).stdout
    assert out.strip() == "[]"


class TestTheMarker:
    def test_line_two_names_the_version(self):
        assert (
            DRIFT.read_text().splitlines()[1]
            == f"# deploying-releases-drift: version {VERSION}"
        )

    def test_the_recorded_sha256_is_the_files_own(self):
        import hashlib

        text = DRIFT.read_text()
        recorded = re.search(rf"^{re.escape(MARK_SHA)}(\S+)$", text, flags=re.M).group(
            1
        )
        zeroed = re.sub(
            rf"^{re.escape(MARK_SHA)}.*$", MARK_SHA + "0" * 64, text, flags=re.M
        )
        body = hashlib.sha256(zeroed.encode()).hexdigest()
        assert recorded == body, f"re-stamp line 3: {MARK_SHA}{body}"


# --- install.sh --drift ------------------------------------------------------


def install(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["bash", str(INSTALL), "--repo", str(repo), *args],
        capture_output=True,
        text=True,
        env=clean_env(),
        timeout=60,
    )


@pytest.fixture
def repo(tmp_path) -> Path:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True, env=clean_env())
    return tmp_path


MODULE_DEST = Path("scripts/deploy_drift.py")
TEST_DEST = Path("tests/deploy/test_deploy_drift.py")


class TestInstall:
    def test_installs_the_module_and_the_test(self, repo):
        result = install(repo, "--drift")
        assert result.returncode == 0, result.stderr
        assert result.stdout == f"installed\t-\t{VERSION}\n"
        assert (repo / MODULE_DEST).read_bytes() == DRIFT.read_bytes()
        assert (repo / MODULE_DEST).stat().st_mode & 0o777 == 0o644
        assert (repo / TEST_DEST).read_bytes() == CONSUMER_TEST.read_bytes()
        assert not (repo / "scripts" / "deploy.sh").exists(), "the core is its own mode"

    def test_a_missing_table_and_a_ruff_that_reaches_it_are_named(self, repo):
        (repo / "pyproject.toml").write_text(
            '[project]\nname = "acme"\n\n[tool.ruff]\n'
        )
        result = install(repo, "--drift")
        assert result.returncode == 0
        assert "[tool.deploying-releases.drift]" in result.stderr
        assert (
            "scripts/deploy_drift.py" in result.stderr
            and "extend-exclude" in result.stderr
        )

    def test_the_tables_own_mention_of_the_module_is_no_exclusion(self, repo):
        """CR 3717: runtime_paths names the module too; only ruff's excludes count."""
        (repo / "pyproject.toml").write_text(
            CONSUMER_TABLE + "\n[tool.ruff]\nline-length = 100\n"
        )
        result = install(repo, "--drift")
        assert "extend-exclude" in result.stderr

    def test_an_exclusion_across_an_arrays_lines_is_seen(self, repo):
        (repo / "pyproject.toml").write_text(
            CONSUMER_TABLE + '\n[tool.ruff]\nextend-exclude = [\n  "x.py",\n'
            '  "scripts/deploy_drift.py",\n]\n'
        )
        result = install(repo, "--drift")
        assert "extend-exclude" not in result.stderr, result.stderr

    def test_a_rerun_that_changes_nothing_still_names_the_setup(self, repo):
        install(repo, "--drift")
        result = install(repo, "--drift")
        assert result.stdout == f"current\t{VERSION}\t{VERSION}\n"
        assert "[tool.deploying-releases.drift]" in result.stderr

    def test_a_set_up_repo_is_told_nothing(self, repo):
        (repo / "pyproject.toml").write_text(
            '[tool.deploying-releases.drift]\nrepo = "a/b"\n\n[tool.ruff]\n'
            'extend-exclude = ["scripts/deploy_drift.py"]\n'
        )
        result = install(repo, "--drift")
        assert result.returncode == 0 and result.stderr.count("install.sh:") == 1, (
            result.stderr
        )

    def test_the_repos_own_test_is_kept(self, repo):
        install(repo, "--drift")
        (repo / TEST_DEST).write_text("# mine\n")
        assert install(repo, "--drift").stdout == f"current\t{VERSION}\t{VERSION}\n"
        assert (repo / TEST_DEST).read_text() == "# mine\n"

    def test_an_older_module_is_updated(self, repo):
        older = DRIFT.read_text().replace(f"version {VERSION}", "version 1", 1)
        older = re.sub(
            rf"^{re.escape(MARK_SHA)}.*$", MARK_SHA + "0" * 64, older, flags=re.M
        )
        import hashlib

        digest = hashlib.sha256(older.encode()).hexdigest()
        older = older.replace(MARK_SHA + "0" * 64, MARK_SHA + digest, 1)
        (repo / "scripts").mkdir()
        (repo / MODULE_DEST).write_text(older)
        assert install(repo, "--drift", "--check").stdout == f"drift\t1\t{VERSION}\n"
        result = install(repo, "--drift")
        assert result.returncode == 0 and result.stdout == f"updated\t1\t{VERSION}\n"
        assert (repo / MODULE_DEST).read_bytes() == DRIFT.read_bytes()

    def test_a_repos_own_drift_check_is_refused_without_replace(self, repo):
        (repo / "scripts").mkdir()
        (repo / MODULE_DEST).write_text('"""mine"""\n')
        result = install(repo, "--drift")
        assert result.returncode == 2 and result.stdout.startswith("foreign\t")
        assert (repo / MODULE_DEST).read_text() == '"""mine"""\n'
        assert install(repo, "--drift", "--replace").returncode == 0
        assert (repo / MODULE_DEST).read_bytes() == DRIFT.read_bytes()

    def test_a_hand_edited_module_is_refused(self, repo):
        install(repo, "--drift")
        (repo / MODULE_DEST).write_text((repo / MODULE_DEST).read_text() + "# local\n")
        result = install(repo, "--drift")
        assert result.returncode == 2 and result.stdout.startswith(
            f"edited\t{VERSION}\t"
        )
        assert "scripts/deploy_drift.py" in result.stderr

    def test_the_core_and_the_drift_check_install_apart(self, repo):
        assert install(repo).returncode == 0
        assert install(repo, "--drift").returncode == 0
        assert install(repo, "--check").stdout == "current\t3\t3\n"  # core v3 (#845)
        assert install(repo, "--drift", "--check").stdout == (
            f"current\t{VERSION}\t{VERSION}\n"
        )

    @pytest.mark.parametrize(
        "modes",
        [
            ("--drift", "--co-pypi"),
            ("--drift", "--harness"),
            ("--co-pypi", "--harness"),
        ],
    )
    def test_two_modes_at_once_are_refused(self, repo, modes):
        """CR 3719: every pair, or the elif chain installs one and drops the other."""
        result = install(repo, *modes)
        assert result.returncode == 2
        assert "one mode" in result.stderr
        assert not (repo / "scripts").exists()


class TestCheck:
    @pytest.mark.parametrize(
        ("setup", "state"),
        [
            ("none", "missing"),
            ("own", "foreign"),
            ("edited", "edited"),
            ("current", "current"),
        ],
    )
    def test_each_state_and_nothing_written(self, repo, setup, state):
        if setup == "own":
            (repo / "scripts").mkdir()
            (repo / MODULE_DEST).write_text("# mine\n")
        elif setup in ("edited", "current"):
            install(repo, "--drift")
            (repo / TEST_DEST).unlink()
            if setup == "edited":
                (repo / MODULE_DEST).write_text(
                    (repo / MODULE_DEST).read_text() + "#\n"
                )
        result = install(repo, "--drift", "--check")
        assert result.returncode == (0 if state == "current" else 1)
        assert result.stdout.split("\t")[0] == state
        assert not (repo / TEST_DEST).exists(), "--check writes nothing"


# --- a consumer: the units, the table and the copied test --------------------


def render(template: Path, **values: str) -> str:
    text = template.read_text()
    for key, value in values.items():
        text = text.replace(f"<{key}>", value)
    return text


CONSUMER_TABLE = """
[tool.deploying-releases.not_run]
scripts = "the deploy and its hooks, run from the checkout"
tests = "the suite"

[tool.deploying-releases.drift]
repo = "CannObserv/acme"
runtime_paths = ["src/*", "deploy/acme-*", "scripts/deploy_drift.py"]
monitor = "01M46EXP45TVCVAMQXK043N1Q7"
"""


def consumer(tmp: Path) -> Path:
    repo = tmp / "acme"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True, env=clean_env())
    for mode in ((), ("--drift",)):
        result = install(repo, *mode)
        assert result.returncode == 0, result.stderr
    hooks = repo / "scripts" / "deploy_hooks.sh"
    text = hooks.read_text().replace('PROJECT="<PROJECT>"', "PROJECT=acme")
    hooks.write_text(
        text.replace('GITHUB_REPO="<OWNER>/<REPO>"', "GITHUB_REPO=CannObserv/acme")
    )
    (repo / "pyproject.toml").write_text('[project]\nname = "acme"\n' + CONSUMER_TABLE)
    for module in ("src/api/main.py", "src/sweep.py"):
        (repo / module).parent.mkdir(parents=True, exist_ok=True)
        (repo / module).write_text("")
    deploy = repo / "deploy"
    deploy.mkdir()
    (deploy / "acme-api.service").write_text(
        render(
            UNITS / "service.tmpl",
            PROJECT="acme",
            NAME="api",
            EXEC_START="uvicorn src.api.main:app --host 127.0.0.1 --port 8000",
        )
    )
    (deploy / "acme-sweep.service").write_text(
        render(UNITS / "oneshot.tmpl", PROJECT="acme", NAME="sweep", MODULE="src.sweep")
    )
    (deploy / "acme-drift.service").write_text(
        render(UNITS / "drift.service.tmpl", PROJECT="acme")
    )
    (deploy / "acme-drift.timer").write_text(
        render(UNITS / "drift.timer.tmpl", PROJECT="acme")
    )
    return repo


def run_tests(repo: Path, *flags: str, add: bool = True) -> subprocess.CompletedProcess:
    """The consumer's copied test, over what git tracks: a release is no more."""
    if add:
        subprocess.run(["git", "add", "-A"], cwd=repo, check=True, env=clean_env())
    return subprocess.run(
        [
            sys.executable,
            "-B",
            "-m",
            "pytest",
            "-q",
            "-p",
            "no:cacheprovider",
            *flags,
            str(TEST_DEST),
        ],
        cwd=repo,
        capture_output=True,
        text=True,
        env=nested_pytest_env(repo.parent, clean_env()),
        timeout=120,
    )


@pytest.fixture
def acme(tmp_path) -> Path:
    return consumer(tmp_path)


def test_the_rendered_consumer_passes_its_own_test(acme):
    result = run_tests(acme)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "passed" in result.stdout


def test_no_placeholder_survives_rendering(acme):
    for path in (acme / "deploy").glob("acme-drift.*"):
        assert not re.search(r"<[A-Z_]+>", path.read_text()), path.name


def test_a_private_repos_units_render_with_the_token(acme):
    """The template's commented pair, uncommented, is what auth = "token" asks for."""
    service = acme / "deploy" / "acme-drift.service"
    service.write_text(
        service.read_text()
        .replace("#LoadCredential=github-token", "LoadCredential=github-token")
        .replace("#SetCredential=github-token", "SetCredential=github-token")
    )
    pyproject = acme / "pyproject.toml"
    pyproject.write_text(pyproject.read_text() + 'auth = "token"\n')
    result = run_tests(acme)
    assert result.returncode == 0, result.stdout + result.stderr


HOST_CONFIG = "sysctl.d/60-acme.conf=/etc/sysctl.d/60-acme.conf"


def _sub(pattern: str, new: str):
    return lambda t: re.sub(pattern, new, t, flags=re.M)


BREAKS = {
    "an edited module": (
        "scripts/deploy_drift.py",
        lambda t: t + "# a local fix\n",
        "test_the_module_is_unedited",
    ),
    "no table": (
        "pyproject.toml",
        lambda t: t.split("[tool.deploying-releases.drift]")[0],
        "test_the_table_loads",
    ),
    "a module a unit runs that does not count": (
        "pyproject.toml",
        lambda t: t.replace('"src/*", ', ""),
        "test_every_module_a_unit_runs_counts",
    ),
    "a script a unit runs that does not count": (
        "pyproject.toml",
        lambda t: t.replace(', "scripts/deploy_drift.py"', ""),
        "test_every_path_a_unit_runs_from_the_release_counts",
    ),
    "a path a unit execs from live that does not count": (
        "deploy/acme-sweep.service",
        lambda t: t.replace(
            "[Service]\n", "[Service]\nExecStartPre=/srv/acme/live/bin/warm\n"
        ),
        "test_every_path_a_unit_runs_from_the_release_counts",
    ),
    "a unit that does not count": (
        "pyproject.toml",
        lambda t: t.replace('"deploy/acme-*", ', ""),
        "test_every_unit_the_deploy_installs_counts",
    ),
    "a drift check with an account": (
        "deploy/acme-drift.service",
        lambda t: t.replace("DynamicUser=yes", "User=acme"),
        "test_the_service_runs_the_module_from_live_as_no_one",
    ),
    "a drift check on dev": (
        "deploy/acme-drift.service",
        lambda t: t.replace("/srv/acme/live", "/srv/acme/dev"),
        "test_the_service_runs_the_module_from_live_as_no_one",
    ),
    "a drift check that reads an env file": (
        "deploy/acme-drift.service",
        lambda t: t.replace(
            "[Service]\n", "[Service]\nEnvironmentFile=/etc/acme/acme.env\n"
        ),
        "test_the_service_reads_only_its_credentials",
    ),
    "a key with no fallback": (
        "deploy/acme-drift.service",
        _sub(r"^SetCredential=status-checkin-key.*\n", ""),
        "test_the_service_reads_only_its_credentials",
    ),
    "a private repo with no token credential": (
        "pyproject.toml",
        lambda t: t + 'auth = "token"\n',
        "test_the_service_reads_only_its_credentials",
    ),
    "a drift check that retries": (
        "deploy/acme-drift.service",
        lambda t: t.replace("[Service]\n", "[Service]\nRestart=on-failure\n"),
        "test_the_service_bounds_its_run_and_never_retries",
    ),
    "a hard stop shorter than the check": (
        "deploy/acme-drift.service",
        lambda t: t.replace("TimeoutStartSec=90", "TimeoutStartSec=30"),
        "test_the_service_bounds_its_run_and_never_retries",
    ),
    "an unsandboxed drift check": (
        "deploy/acme-drift.service",
        lambda t: t.replace("ProtectHome=yes\n", ""),
        "test_the_service_is_sandboxed",
    ),
    "a timer that is not hourly": (
        "deploy/acme-drift.timer",
        lambda t: t.replace("OnUnitActiveSec=1h", "OnUnitActiveSec=6h"),
        "test_the_timer_is_hourly",
    ),
    "a repo other than the core's": (
        "pyproject.toml",
        lambda t: t.replace('repo = "CannObserv/acme"', 'repo = "CannObserv/other"'),
        "test_the_table_agrees_with_the_hooks",
    ),
    "a service_dir that is not where the release root is": (
        "pyproject.toml",
        lambda t: t + 'service_dir = "service"\n',
        "test_the_service_dir_is_where_the_release_root_is",
    ),
    "a workflow other than the core's": (
        "pyproject.toml",
        lambda t: t + 'workflow = "test.yml"\n',
        "test_the_table_agrees_with_the_hooks",
    ),
    "a units_dir other than the core's": (
        "pyproject.toml",
        lambda t: t + 'units_dir = "units"\n',
        "test_the_table_agrees_with_the_hooks",
    ),
    "host_configs other than the core's": (
        "pyproject.toml",
        lambda t: t + f"host_configs = [{json.dumps(HOST_CONFIG)}]\n",
        "test_the_table_agrees_with_the_hooks",
    ),
    "a second unit that runs the check": (
        "deploy/acme-old-drift.service",
        lambda _: render(UNITS / "drift.service.tmpl", PROJECT="acme"),
        "test_the_drift_unit_names_the_project",
    ),
    "a drift unit off live": (
        "deploy/acme-drift.service",
        _sub(r"^WorkingDirectory=/srv/acme/live$", "WorkingDirectory=/srv/acme/dev"),
        "test_the_drift_unit_is_on_live_as_the_core_reads_it",
    ),
}


@pytest.mark.parametrize("name", sorted(BREAKS))
def test_each_invariant_fails_when_broken(acme, name):
    rel, change, test = BREAKS[name]
    path = acme / rel
    path.write_text(change(path.read_text() if path.exists() else ""))
    result = run_tests(acme)
    assert result.returncode == 1, result.stdout + result.stderr
    assert test in result.stdout, result.stdout


def _declare(acme: Path, path: str, reason: str) -> None:
    """Name *path* as not run by production, in the table beside the drift one."""
    pyproject = acme / "pyproject.toml"
    header = "[tool.deploying-releases.not_run]\n"
    text = pyproject.read_text()
    assert header in text
    entry = f"{json.dumps(path)} = {json.dumps(reason)}\n"
    pyproject.write_text(text.replace(header, header + entry))


def _host_configs(acme: Path, *, table: bool = True, hooks: bool = True) -> None:
    if table:
        pyproject = acme / "pyproject.toml"
        pyproject.write_text(
            pyproject.read_text() + f"host_configs = [{json.dumps(HOST_CONFIG)}]\n"
        )
    if hooks:
        path = acme / "scripts" / "deploy_hooks.sh"
        path.write_text(
            path.read_text().replace(
                "HOST_CONFIGS=()", f'HOST_CONFIGS=("{HOST_CONFIG}")'
            )
        )


def test_host_configs_the_hooks_agree_with_pass_once_in_the_release(acme):
    """#741: the table's host_configs are the hooks', and each file is shipped:
    one that isn't is skipped by the core and the check alike, never an alert."""
    _host_configs(acme)
    result = run_tests(acme)
    assert result.returncode == 1, result.stdout
    assert "test_every_host_config_is_in_the_release" in result.stdout
    (acme / "deploy" / "sysctl.d").mkdir()
    (acme / "deploy" / "sysctl.d" / "60-acme.conf").write_text("vm.swappiness = 10\n")
    _declare(acme, "deploy/sysctl.d", "a host config, installed by hand")
    result = run_tests(acme)
    assert result.returncode == 0, result.stdout + result.stderr


def test_a_repo_off_the_core_reads_its_units_from_units_dir(acme):
    (acme / "scripts" / "deploy_hooks.sh").unlink()
    shutil.move(acme / "deploy", acme / "units")
    pyproject = acme / "pyproject.toml"
    pyproject.write_text(
        pyproject.read_text().replace('"deploy/acme-*"', '"units/acme-*"')
        + 'units_dir = "units"\n'
    )
    result = run_tests(acme)
    assert result.returncode == 0, result.stdout + result.stderr


def _notify_unit(
    acme: Path, *exec_lines: str, workdir: str = "/srv/acme/live", name: str = "notify@"
) -> None:
    lines = "".join(f"{line}\n" for line in exec_lines)
    (acme / "deploy" / f"acme-{name}.service").write_text(
        "[Unit]\nDescription=acme failure notice for %i\n\n[Service]\n"
        f"Type=oneshot\nWorkingDirectory={workdir}\n{lines}"
    )


def _count(acme: Path, *paths: str) -> None:
    pyproject = acme / "pyproject.toml"
    listed = "".join(f', "{p}"' for p in paths)
    pyproject.write_text(
        pyproject.read_text().replace(
            '"scripts/deploy_drift.py"', f'"scripts/deploy_drift.py"{listed}'
        )
    )


@pytest.mark.parametrize(
    ("exec_start", "workdir", "runs"),
    [
        ("/bin/bash /srv/acme/live/scripts/notify.sh %i", "", "scripts/notify.sh"),
        ("/usr/bin/bash /srv/acme/live/scripts/notify.sh %i", "", "scripts/notify.sh"),
        ("/bin/sh -eu scripts/notify.sh %i", "", "scripts/notify.sh"),
        ("/bin/dash -o errexit -- scripts/notify.sh", "", "scripts/notify.sh"),
        ("-/bin/sh /srv/acme/dev/scripts/notify.sh", "", "scripts/notify.sh"),
        # CR 4316: each -o in a cluster takes a word, and the rest is still read.
        ("/bin/bash -oe pipefail scripts/notify.sh", "", "scripts/notify.sh"),
        # CR 4317: a shell reads a lone - as --.
        ("/bin/sh - scripts/notify.sh", "", "scripts/notify.sh"),
        # CR 4318: ./ and .. are resolved, from the unit's own WorkingDirectory=.
        ("/bin/bash ./scripts/notify.sh", "", "scripts/notify.sh"),
        (
            "/bin/bash scripts/notify.sh",
            "-/srv/acme/live/reporter",
            "reporter/scripts/notify.sh",
        ),
        (
            "/bin/bash ../scripts/notify.sh",
            "/srv/acme/live/src",
            "scripts/notify.sh",
        ),
        # CR 4319: a long option's value is no script.
        ("/bin/bash --rcfile /etc/acme/rc scripts/notify.sh", "", "scripts/notify.sh"),
        ("/usr/bin/python3 -W ignore scripts/notify.py", "", "scripts/notify.py"),
    ],
)
def test_a_script_a_unit_runs_through_a_shell_counts(acme, exec_start, workdir, runs):
    """#750: argv[0] is the shell (or python), so its script is the first word
    past its options, from either target or relative to WorkingDirectory=."""
    _notify_unit(
        acme,
        "ExecStartPre=/bin/bash /srv/acme/live/scripts/check.sh",
        f"ExecStart={exec_start}",
        workdir=workdir or "/srv/acme/live",
    )
    for listed, missing in (((), "scripts/check.sh"), (("scripts/check.sh",), runs)):
        _count(acme, *listed)
        result = run_tests(acme, "-vv")  # the whole list, not its first item
        assert result.returncode == 1, f"{missing} is not counted: " + result.stdout
        assert "test_every_path_a_unit_runs_from_the_release_counts" in result.stdout
        assert f"'{missing}'" in result.stdout, result.stdout
    _count(acme, runs)
    result = run_tests(acme)
    assert result.returncode == 0, result.stdout + result.stderr


def test_a_shell_that_runs_no_release_script_counts_nothing(acme):
    """A -c string, in an option cluster too (replicator's `bash -ec`), runs no
    file; a script outside the release never changes with it; and a word
    systemd or the shell expands is not read. Passes on the old rule too: it
    holds the fix's shape."""
    _notify_unit(
        acme,
        "ExecStartPre=+/bin/bash -c 'mkdir -p /run/acme && chown acme /run/acme'",
        "ExecStartPre=+/bin/bash -ec 'rm -f /run/acme/build-id; echo $(cat REVISION)'",
        "ExecStartPre=/bin/sh -o errexit -c 'true' scripts/not-a-script.sh",
        "ExecStartPre=/bin/bash -oc pipefail 'true' scripts/not-a-script.sh",
        "ExecStartPre=/bin/bash %h/bin/acme-hook.sh",
        "ExecStartPre=/bin/bash $ACME_HOOK",
        "ExecStart=/bin/bash /usr/local/sbin/acme-notify.sh %i",
    )
    _notify_unit(
        acme,
        "ExecStart=/bin/bash scripts/state.sh",
        workdir="/var/lib/acme",
        name="state",
    )
    result = run_tests(acme)
    assert result.returncode == 0, result.stdout + result.stderr


def test_a_repo_off_the_core_needs_no_hooks_file(acme):
    """Four of the five adopters-to-be run their own deploy: the units' project
    comes from the drift unit's name, and nothing is compared with a hooks file."""
    (acme / "scripts" / "deploy_hooks.sh").unlink()
    result = run_tests(acme)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "skipped" in result.stdout, "the hooks comparison names its skip"


def test_a_release_root_under_the_repo_finds_the_hooks_above_it(tmp_path):
    """provisioner: SERVICE_DIR=service, installed with --repo <repo>/service."""
    repo = consumer(tmp_path)
    service = repo / "service"
    service.mkdir()
    for rel in ("pyproject.toml", "deploy", "src", "scripts/deploy_drift.py", "tests"):
        (service / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.move(repo / rel, service / rel)
    hooks = repo / "scripts" / "deploy_hooks.sh"
    hooks.write_text(hooks.read_text().replace("SERVICE_DIR=.", "SERVICE_DIR=service"))
    pyproject = service / "pyproject.toml"
    # The deploy stays above the release, so only the counted module is in it.
    pyproject.write_text(re.sub(r"(?m)^scripts = .*\n", "", pyproject.read_text()))
    result = run_tests(service)
    assert result.returncode == 1, "no service_dir: GitHub's paths would count nothing"
    assert "test_the_service_dir_is_where_the_release_root_is" in result.stdout
    pyproject.write_text(pyproject.read_text() + 'service_dir = "service"\n')
    result = run_tests(service)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "skipped" not in result.stdout, "the hooks above the release root were found"


def test_a_repo_with_no_ci_has_no_workflow(acme):
    """CR 3716: under CI=none there are no push runs to date anything by."""
    hooks = acme / "scripts" / "deploy_hooks.sh"
    hooks.write_text(hooks.read_text().replace("CI=github", "CI=none"))
    result = run_tests(acme)
    assert result.returncode == 1
    assert "test_the_table_agrees_with_the_hooks" in result.stdout
    pyproject = acme / "pyproject.toml"
    pyproject.write_text(pyproject.read_text() + 'workflow = ""\n')
    result = run_tests(acme)
    assert result.returncode == 0, result.stdout + result.stderr
