"""The core's CI_AUTH=token: a deploy's CI gate asked with a token (#845).

The cohort's hosts leave through one address, so they share GitHub's 60
anonymous requests an hour, and a deploy was refused on requests other machines
made. Under ``CI_AUTH=token`` the gate signs each request with
``DEPLOY_GITHUB_TOKEN``, else ``GH_TOKEN``. What these hold besides that:

- no token is a refusal by name, never an anonymous request instead;
- the token is on no command line, in no output or journal line, and in no
  child's environment but ``git fetch``'s, which may need it (``gh`` as git's
  credential helper reads ``GH_TOKEN``);
- its file is gone when the gate ends, since a deploy that can't put units back
  keeps its work directory;
- a refusal says which budget ran out, or that the token itself was refused.

Every token here is a stand-in. Linux only, as the core's tests are.
"""

from __future__ import annotations

import shutil

import pytest

from tests.structural.deploying_releases_rig import (
    API,
    HEALTH,
    HOOKS,
    TOKENS,
    World,
    assert_ok,
    ci_run,
    require_linux_tools,
    unit,
)

NARROW = "github_pat_stand-in.narrow"
WIDE = "ghp_standinwide"
OTHER = "ghs_standinother"
VALUES = (NARROW, WIDE, OTHER)
TOKEN_HOOKS = HOOKS + "CI_AUTH=token\n"


@pytest.fixture
def world(tmp_path):
    require_linux_tools()
    w = World(tmp_path)
    w.hooks(TOKEN_HOOKS)
    w.go_live()
    w.reset_log()
    yield w
    w.cleanup()


def asked(world) -> list[str]:
    return [c for c in world.calls() if c.startswith("curl https://api.github.com/")]


def shown(world, result) -> str:
    """Everything a deploy says, journals or puts on a command line."""
    return "\n".join([result.stdout, result.stderr, *world.watch("argv")])


def assert_unshown(world, result) -> None:
    text = shown(world, result)
    assert not [v for v in VALUES if v in text]


class TestTheRequestsAreSigned:
    def test_every_request_is_signed_from_a_file_only_the_deploy_user_reads(
        self, world
    ):
        result = world.run(GH_TOKEN=WIDE)
        assert_ok(result)
        signed = [line.split("\t") for line in world.watch("signed")]
        assert len(asked(world)) == 2
        assert [f"curl {url}" for url, _, _ in signed] == asked(world)
        assert {(mode, header) for _, mode, header in signed} == {
            ("600", f"Authorization: Bearer {WIDE}")
        }
        assert_unshown(world, result)

    def test_the_tested_trees_evidence_is_signed_too(self, world):
        merge, head, tree = world.push_merge()
        world.serve_jobs(
            1,
            [
                {"name": "merge-check", "status": "completed", "conclusion": "success"},
                {"name": "lint + test", "status": "completed", "conclusion": "skipped"},
            ],
        )
        world.serve_pr_runs(
            [
                {
                    **ci_run(7, head, event="pull_request", branch="topic"),
                    "head_repository": {"full_name": "CannObserv/acme"},
                }
            ]
        )
        world.serve_jobs(
            7,
            [
                {
                    "name": "lint + test",
                    "status": "completed",
                    "conclusion": "success",
                    "steps": [{"name": f"tested tree {tree}"}],
                }
            ],
        )
        result = world.run(GH_TOKEN=WIDE)
        assert_ok(result)
        assert len(asked(world)) == 4
        assert len(world.watch("signed")) == 4
        assert world.target() == f"releases/{world.build(merge)}"

    def test_the_health_check_is_not_signed(self, world):
        assert_ok(world.run(GH_TOKEN=WIDE))
        assert f"curl {HEALTH}" in world.calls()
        assert not [s for s in world.watch("signed") if s.startswith(HEALTH)]

    @pytest.mark.parametrize(
        ("env", "sent", "named"),
        [
            pytest.param(
                {"DEPLOY_GITHUB_TOKEN": NARROW, "GH_TOKEN": WIDE},
                NARROW,
                "DEPLOY_GITHUB_TOKEN",
                id="narrow-first",
            ),
            pytest.param({"GH_TOKEN": WIDE}, WIDE, "GH_TOKEN", id="gh-token"),
            pytest.param(
                {"DEPLOY_GITHUB_TOKEN": "", "GH_TOKEN": WIDE},
                WIDE,
                "GH_TOKEN",
                id="an-empty-one-is-none",
            ),
        ],
    )
    def test_which_token_and_the_journal_names_its_variable(
        self, world, env, sent, named
    ):
        result = world.run(**env, GITHUB_TOKEN=OTHER)
        assert_ok(result)
        assert {s.split("\t")[2] for s in world.watch("signed")} == {
            f"Authorization: Bearer {sent}"
        }
        (line,) = [c for c in world.calls() if "CI passed" in c and "logger" in c]
        assert f"with {named}" in line
        assert_unshown(world, result)


class TestNoTokenIsARefusal:
    @pytest.mark.parametrize("env", [{}, {"GITHUB_TOKEN": OTHER}])
    def test_both_variables_are_named_and_github_is_not_asked(self, world, env):
        result = world.run(**env)
        assert result.returncode == 1
        assert "DEPLOY_GITHUB_TOKEN" in result.stderr and "GH_TOKEN" in result.stderr
        assert "CI_AUTH=token" in result.stderr
        assert asked(world) == []
        assert not (world.root / "releases").exists()

    @pytest.mark.parametrize(
        "bad", [f"{WIDE}\r", f"{WIDE}\n", f"{WIDE} x", f"{WIDE}\nX-Other: y"]
    )
    def test_a_bad_paste_is_refused_by_name_and_never_shown(self, world, bad):
        result = world.run(GH_TOKEN=bad)
        assert result.returncode == 1
        assert "GH_TOKEN is not a token" in result.stderr
        assert asked(world) == []
        assert_unshown(world, result)

    def test_skip_ci_needs_none(self, world):
        assert_ok(world.run("--skip-ci"))
        assert asked(world) == []

    def test_ci_none_needs_none(self, world):
        world.hooks(TOKEN_HOOKS + "CI=none\n")
        assert_ok(world.run())

    def test_an_unknown_value_names_all_three(self, world):
        world.hooks(HOOKS + "CI_AUTH=pat\n")
        result = world.run()
        assert result.returncode == 1
        assert "CI_AUTH=pat" in result.stderr
        assert "anonymous, gh or token" in result.stderr


# What a hook can see: its environment and its shell's own variables.
SNOOP = """
build_extra() {{ {{ env; set; }} > "{out}/build_extra"; }}
migrate() {{ {{ env; set; }} > "{out}/migrate"; }}
post_verify() {{ {{ env; set; }} > "{out}/post_verify"; }}
"""


class TestNothingTheDeployRunsSeesIt:
    @pytest.mark.parametrize("args", [(), ("--skip-ci",)])
    def test_no_child_and_no_hook(self, world, tmp_path, args):
        out = tmp_path / "seen"
        out.mkdir()
        world.hooks(TOKEN_HOOKS + SNOOP.format(out=out))
        result = world.run(
            *args, DEPLOY_GITHUB_TOKEN=NARROW, GH_TOKEN=WIDE, GITHUB_TOKEN=OTHER
        )
        assert_ok(result)
        assert world.watch("leaks") == []
        assert sorted(p.name for p in out.iterdir()) == [
            "build_extra",
            "migrate",
            "post_verify",
        ]
        for path in out.iterdir():
            text = path.read_text()
            held = [x for x in text.splitlines() if any(v in x for v in VALUES)]
            assert held == [], path.name

    def test_git_fetch_still_has_it(self, world):
        """gh, as git's credential helper, reads GH_TOKEN: an HTTPS checkout
        whose fetch lost it could not deploy at all."""
        seen = world.tmp / "git.log"
        git = world.stubs / "git"
        git.write_text(
            "#!/usr/bin/env bash\n"
            f'echo "${{GH_TOKEN:+set}} $*" >> {seen}\n'
            f'exec {shutil.which("git")} "$@"\n'
        )
        git.chmod(0o755)
        assert_ok(world.run(GH_TOKEN=WIDE))
        calls = seen.read_text().splitlines()
        fetch = next(i for i, c in enumerate(calls) if " fetch " in c)
        assert calls[fetch].startswith("set ")
        assert not [c for c in calls[fetch + 1 :] if c.startswith("set ")]

    @pytest.mark.parametrize("auth", ["anonymous", "token"])
    def test_a_failed_fetch_still_stops_the_deploy(self, world, auth):
        """The fetch has a subshell of its own, for the token alone."""
        world.hooks(HOOKS + f"CI_AUTH={auth}\n")
        world.origin.rename(world.tmp / "gone.git")
        result = world.run(GH_TOKEN=WIDE)
        assert result.returncode != 0
        assert asked(world) == []
        assert not (world.root / "releases").exists()

    def test_the_other_modes_leave_the_environment_alone(self, world, tmp_path):
        """A repo that touches nothing: its hooks still have their GH_TOKEN."""
        out = tmp_path / "seen"
        out.mkdir()
        world.hooks(HOOKS + SNOOP.format(out=out))
        assert_ok(world.run(GH_TOKEN=WIDE))
        assert f"GH_TOKEN={WIDE}" in (out / "migrate").read_text()
        assert world.watch("signed") == []

    def test_a_traced_run_prints_none_of_it(self, world):
        """CR 5568: bash -x is how a refused deploy is debugged."""
        core = world.checkout / "scripts" / "deploy.sh"
        text = core.read_text()
        core.write_text(text.replace("env bash", "env -S bash -x", 1))
        result = world.run(DEPLOY_GITHUB_TOKEN=NARROW, GH_TOKEN=WIDE)
        assert_ok(result)
        assert "+ ci_gate" in result.stderr, "still traced after the token's block"
        assert_unshown(world, result)

    def test_a_kept_work_directory_has_no_token_in_it(self, world):
        """Interrupted after the units went in, the deploy keeps its work
        directory, for the operator to put them back from."""
        assert_ok(world.run(GH_TOKEN=WIDE))
        world.push({API: unit(API, world.root / "live", version="v2")})
        world.hooks(TOKEN_HOOKS + "verify() { kill -TERM $$; }\n")
        kept = world.tmp / "tmp"
        kept.mkdir()
        result = world.run(GH_TOKEN=WIDE, TMPDIR=str(kept))
        assert result.returncode == 4, result.stderr
        assert "are kept in" in result.stderr
        files = [p for p in kept.rglob("*") if p.is_file()]
        assert any(p.name == API for p in files), "the unit it kept"
        assert not [p.name for p in files if WIDE in p.read_text()]


QUOTA = "API rate limit exceeded for 192.0.2.1."


class TestARefusalNamesTheBudget:
    def refused(self, world, **env) -> str:
        result = world.run(**env)
        assert result.returncode == 1, result.stderr
        assert "othing was built" in result.stderr
        assert not (world.root / "releases").exists()
        assert_unshown(world, result)
        return result.stderr

    def test_anonymous_and_out_of_quota_points_at_the_token(self, world):
        world.hooks(HOOKS)
        said = self.refused(world, FAKE_CI_ERROR=QUOTA)
        assert QUOTA in said
        assert "CI_AUTH=token" in said and "share" in said

    def test_anonymous_and_refused_for_another_reason_does_not(self, world):
        world.hooks(HOOKS)
        said = self.refused(world, FAKE_CI_ERROR="Not Found", FAKE_CI_STATUS="404")
        assert "CI_AUTH=token" not in said

    @pytest.mark.parametrize(
        ("message", "status"),
        [
            ("Bad credentials", "401"),
            ("Resource not accessible by personal access token", "403"),
        ],
    )
    def test_a_refused_token_is_named_as_the_cause(self, world, message, status):
        said = self.refused(
            world, FAKE_CI_ERROR=message, FAKE_CI_STATUS=status, GH_TOKEN=WIDE
        )
        assert message in said
        assert "GH_TOKEN itself" in said and "Actions: read" in said

    def test_a_404_may_be_the_workflows_name(self, world):
        """A CI_WORKFLOW that isn't there is a 404 to a good token too (read
        live), so the refusal names both."""
        said = self.refused(
            world, FAKE_CI_ERROR="Not Found", FAKE_CI_STATUS="404", GH_TOKEN=WIDE
        )
        assert "GH_TOKEN" in said and "CI_WORKFLOW=ci.yml" in said
        assert "itself" not in said

    def test_the_accounts_quota_is_not_a_bad_token(self, world):
        """CR 5567: GitHub counts a user's tokens together, so another token of
        the same account is no way out."""
        said = self.refused(
            world,
            FAKE_CI_ERROR="API rate limit exceeded for user ID 1.",
            DEPLOY_GITHUB_TOKEN=NARROW,
        )
        assert "the account behind DEPLOY_GITHUB_TOKEN" in said
        assert "itself" not in said

    def test_a_secondary_limit_is_not_the_hourly_one(self, world):
        said = self.refused(
            world,
            FAKE_CI_ERROR="You have exceeded a secondary rate limit.",
            GH_TOKEN=WIDE,
        )
        assert "a few minutes" in said and "hour" not in said

    def test_githubs_own_failure_is_not_a_bad_token(self, world):
        said = self.refused(
            world, FAKE_CI_ERROR="Server Error", FAKE_CI_STATUS="502", GH_TOKEN=WIDE
        )
        assert "itself" not in said


@pytest.mark.parametrize(
    ("auth", "said"), [("anonymous", "asked anonymously"), ("gh", "gh's login")]
)
def test_the_journal_names_the_other_modes_too(world, auth, said):
    world.hooks(HOOKS + f"CI_AUTH={auth}\n")
    assert_ok(world.run())
    (line,) = [c for c in world.calls() if "CI passed" in c and "logger" in c]
    assert said in line


def test_the_rig_never_hands_a_case_the_callers_own_token(world, monkeypatch):
    for name in TOKENS:
        monkeypatch.setenv(name, OTHER)
    result = world.run()
    assert result.returncode == 1 and asked(world) == []
