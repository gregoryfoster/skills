"""deploying-releases' hook harness: a consumer runs its own hooks through the core (#640).

Decision C5 (#641 issuecomment-7379549347): an installed asset with the core's
version-and-sha256 marker, copied in by ``install.sh --harness`` and reported
on by ``--check``, never imported from skills-vendor/ (a repo's gate checks
only its own code). It is the rig's stub layer made generic: the consumer's
own PROJECT, SERVICE_DIR and UNITS_DIR, its own units and hooks, and a fake per
verify helper.

The install half is portable. The behaviour half runs the core, so it needs a
Linux host's tools, as the rig does (GNUBIN_REQUIRED=1 fails instead of
skipping). Its first case is the hooks template's own commented ``migrate``
example, which until now had only ever been shellchecked.
"""

from __future__ import annotations

import hashlib
import importlib.util
import re
import subprocess
import sys
from pathlib import Path

import pytest

from tests.structural.deploying_releases_rig import (
    CORE,
    INSTALL,
    SKILL,
    TEMPLATE,
    clean_env,
    require_linux_tools,
)
from tests.structural.test_deploying_releases_fresh import UNITS, consumer, render
from tests.utils.nested_pytest import nested_pytest_env

HARNESS = SKILL / "assets" / "harness" / "deploy_harness.py"
STARTER = SKILL / "assets" / "harness" / "test_deploy_hooks.py"
MARK_VERSION = "# deploying-releases-harness: version "
# Version 2 hands each deploy a stand-in GitHub token, for CI_AUTH=token (#845);
# version 3 lets a test give a health URL's whole body, and another for one build
# (#852).
VERSION = 3
MARK_SHA = "# deploying-releases-harness-sha256: "
ZEROS = "0" * 64
DEST = Path("tests") / "deploy" / "deploy_harness.py"
ONCE = Path("tests") / "deploy" / "test_deploy_hooks.py"

sys.dont_write_bytecode = True


def body_sha(text: str) -> str:
    zeroed = re.sub(rf"^{re.escape(MARK_SHA)}.*$", MARK_SHA + ZEROS, text, flags=re.M)
    return hashlib.sha256(zeroed.encode()).hexdigest()


def recorded_sha(text: str) -> str:
    return re.search(rf"^{re.escape(MARK_SHA)}(\S+)$", text, flags=re.M).group(1)


def install(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["bash", str(INSTALL), "--repo", str(repo), *args],
        capture_output=True,
        text=True,
        env=clean_env(),
        timeout=60,
    )


def load(path: Path):
    """The harness as a consumer loads it: by path, no package assumed."""
    spec = importlib.util.spec_from_file_location("deploy_harness", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def repo(tmp_path) -> Path:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True, env=clean_env())
    return tmp_path


class TestTheMarker:
    def test_line_two_names_the_version(self):
        assert HARNESS.read_text().splitlines()[1] == f"{MARK_VERSION}{VERSION}"

    def test_the_recorded_sha256_is_the_files_own(self):
        text = HARNESS.read_text()
        assert recorded_sha(text) == body_sha(text), (
            "assets/harness/deploy_harness.py changed without re-stamping its marker. "
            f"Set line 3 to {MARK_SHA}{body_sha(text)}"
        )

    def test_the_starter_checks_the_installed_harness_marker(self):
        assert MARK_SHA in STARTER.read_text()


class TestInstall:
    def test_installs_the_harness_and_the_starter(self, repo):
        result = install(repo, "--harness")
        assert result.returncode == 0, result.stderr
        assert result.stdout == f"installed\t-\t{VERSION}\n"
        assert (repo / DEST).read_bytes() == HARNESS.read_bytes()
        assert (repo / DEST).stat().st_mode & 0o777 == 0o644
        assert (repo / ONCE).read_bytes() == STARTER.read_bytes()
        assert not (repo / "scripts").exists(), "the harness alone installs no core"

    def test_no_temp_file_is_left_beside_it(self, repo):
        install(repo, "--harness")
        assert sorted(p.name for p in (repo / DEST).parent.iterdir()) == [
            "deploy_harness.py",
            "test_deploy_hooks.py",
        ]

    def test_a_second_install_is_current_and_keeps_the_repos_starter(self, repo):
        install(repo, "--harness")
        (repo / ONCE).write_text("# mine\n")
        result = install(repo, "--harness")
        assert (
            result.returncode == 0
            and result.stdout == f"current\t{VERSION}\t{VERSION}\n"
        )
        assert (repo / ONCE).read_text() == "# mine\n"

    def test_a_current_harness_with_no_starter_gets_it(self, repo):
        install(repo, "--harness")
        (repo / ONCE).unlink()
        assert install(repo, "--harness").returncode == 0
        assert (repo / ONCE).read_bytes() == STARTER.read_bytes()

    def test_an_older_harness_is_updated(self, repo):
        older = HARNESS.read_text().replace(
            f"{MARK_VERSION}{VERSION}", f"{MARK_VERSION}1", 1
        )
        older = older.replace(recorded_sha(older), body_sha(older), 1)
        (repo / DEST).parent.mkdir(parents=True)
        (repo / DEST).write_text(older)
        assert install(repo, "--harness", "--check").stdout == f"drift\t1\t{VERSION}\n"
        result = install(repo, "--harness")
        assert result.returncode == 0 and result.stdout == f"updated\t1\t{VERSION}\n"
        assert (repo / DEST).read_bytes() == HARNESS.read_bytes()

    def test_a_hand_edited_harness_is_refused(self, repo):
        install(repo, "--harness")
        (repo / DEST).write_text((repo / DEST).read_text() + "# a local fix\n")
        result = install(repo, "--harness")
        assert result.returncode == 2 and result.stdout.startswith(
            f"edited\t{VERSION}\t"
        )
        assert (repo / DEST).read_text().endswith("# a local fix\n")
        assert "tests/deploy/deploy_harness.py" in result.stderr

    def test_a_repos_own_harness_is_refused_without_replace(self, repo):
        (repo / DEST).parent.mkdir(parents=True)
        (repo / DEST).write_text("# our own\n")
        result = install(repo, "--harness")
        assert result.returncode == 2 and result.stdout.startswith("foreign\t")
        assert (repo / DEST).read_text() == "# our own\n"
        assert install(repo, "--harness", "--replace").returncode == 0
        assert (repo / DEST).read_bytes() == HARNESS.read_bytes()

    def test_one_mode_at_a_time(self, repo):
        result = install(repo, "--harness", "--co-pypi")
        assert result.returncode == 2
        assert "one mode each" in result.stderr
        assert not (repo / "tests").exists() and not (repo / "scripts").exists()

    def test_the_core_and_the_harness_install_apart(self, repo):
        assert install(repo).returncode == 0
        assert install(repo, "--harness", "--check").stdout.startswith("missing\t")
        assert install(repo, "--harness").returncode == 0
        assert install(repo, "--check").stdout == "current\t3\t3\n"  # core v3 (#845)
        assert install(repo, "--harness", "--check").stdout == (
            f"current\t{VERSION}\t{VERSION}\n"
        )


class TestCheck:
    @pytest.mark.parametrize(
        ("setup", "state", "code"),
        [
            ("none", "missing", 1),
            ("own", "foreign", 1),
            ("edited", "edited", 1),
            ("older", "drift", 1),
            ("installed", "current", 0),
        ],
    )
    def test_each_state(self, repo, setup, state, code):
        dest = repo / DEST
        if setup == "own":
            dest.parent.mkdir(parents=True)
            dest.write_text("# our own\n")
        elif setup in ("edited", "installed", "older"):
            install(repo, "--harness")
            if setup == "edited":
                dest.write_text(dest.read_text() + "#\n")
            elif setup == "older":
                older = dest.read_text().replace(
                    f"{MARK_VERSION}{VERSION}", f"{MARK_VERSION}1", 1
                )
                dest.write_text(older.replace(recorded_sha(older), body_sha(older), 1))
        before = {
            p: p.read_bytes()
            for p in repo.rglob("*")
            if p.is_file() and ".git" not in p.parts
        }
        result = install(repo, "--harness", "--check")
        assert result.returncode == code, result.stderr
        assert result.stdout.split("\t")[0] == state
        after = {
            p: p.read_bytes()
            for p in repo.rglob("*")
            if p.is_file() and ".git" not in p.parts
        }
        assert after == before, "--check writes nothing"


RUFF_WARNING = 'add "tests/deploy/deploy_harness.py" to [tool.ruff] extend-exclude'


class TestTheRuffWarning:
    """CR 3720: a consumer's ruff would rewrite the installed harness unless excluded.
    Only an exclude or extend-exclude list counts (CR 3717): another table naming
    the path excludes nothing. install.sh reads [tool.ruff] alone, with awk, so
    it needs no python3 (one helper with the drift check's and the minter's)."""

    @pytest.fixture
    def run(self, repo):
        env = clean_env()

        def run(pyproject: str | None) -> subprocess.CompletedProcess:
            if pyproject is not None:
                (repo / "pyproject.toml").write_text(pyproject)
            return subprocess.run(
                ["bash", str(INSTALL), "--repo", str(repo), "--harness"],
                capture_output=True,
                text=True,
                env=env,
                timeout=60,
            )

        return run

    @pytest.mark.parametrize(
        ("pyproject", "warned"),
        [
            pytest.param(None, False, id="no-pyproject"),
            pytest.param('[project]\nname = "a"\n', False, id="no-ruff"),
            pytest.param("[tool.ruff]\nline-length = 100\n", True, id="not-excluded"),
            pytest.param(
                '[tool.ruff]\nextend-exclude = ["tests/deploy/deploy_harness.py"]\n',
                False,
                id="extend-exclude",
            ),
            pytest.param(
                "[tool.ruff]\nexclude = ['tests/deploy/deploy_harness.py']\n",
                False,
                id="exclude-single-quoted",
            ),
            pytest.param(
                '[tool.ruff]\nextend-exclude = ["./tests/deploy/deploy_harness.py"]\n',
                False,
                id="dot-slash",
            ),
            pytest.param(
                '[tool.ruff]\nextend-exclude = [\n  "scripts/co_pypi_token.py",\n'
                '  "tests/deploy/deploy_harness.py",\n]\n',
                False,
                id="multi-line-array",
            ),
            pytest.param(
                "[tool.ruff]\nline-length = 100\n\n[tool.coverage.run]\n"
                'omit = ["tests/deploy/deploy_harness.py"]\n',
                True,
                id="named-by-another-table",
            ),
        ],
    )
    def test_named_until_ruff_excludes_it(self, run, pyproject, warned):
        result = run(pyproject)
        assert result.returncode == 0, result.stderr
        assert (RUFF_WARNING in result.stderr) == warned, result.stderr

    def test_a_rerun_that_changes_nothing_still_names_it(self, run):
        run("[tool.ruff]\n")
        result = run(None)
        assert result.stdout.startswith("current\t")
        assert RUFF_WARNING in result.stderr


def test_the_harness_skips_loudly_off_linux_and_fails_when_required(
    monkeypatch, tmp_path
):
    """As the rig: a host without the core's tools skips, naming what did not run."""
    harness = load(HARNESS)
    monkeypatch.setattr(harness.shutil, "which", lambda _: None)
    monkeypatch.delenv("GNUBIN_REQUIRED", raising=False)
    with pytest.raises(pytest.skip.Exception, match="DID NOT RUN"):
        harness.require_linux_tools()
    monkeypatch.setenv("GNUBIN_REQUIRED", "1")
    with pytest.raises(pytest.fail.Exception, match="DID NOT RUN"):
        harness.require_linux_tools()


# --- the behaviour half: Linux only ------------------------------------------


def harnessed(tmp_path: Path) -> Path:
    """A fresh-mode consumer, as fresh.md renders it, with the harness installed."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    repo = consumer(tmp_path)
    result = install(repo, "--harness")
    assert result.returncode == 0, result.stderr
    return repo


def test_a_fresh_consumer_passes_its_own_hook_tests(tmp_path):
    require_linux_tools()
    repo = harnessed(tmp_path)
    env = nested_pytest_env(tmp_path, clean_env({"GNUBIN_REQUIRED": "1"}))
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", str(ONCE)],
        cwd=repo,
        capture_output=True,
        text=True,
        env=env,
        timeout=600,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert re.search(r"\b[1-9]\d* passed\b", result.stdout), result.stdout
    assert "skipped" not in result.stdout


def migrate_example() -> str:
    """The template's commented migrate example, uncommented: the hook it shows."""
    text = TEMPLATE.read_text()
    block = text.split("fails when it fails.\n", 1)[1].split("migrate() {", 1)[0]
    lines = [line[2:] if line.startswith("# ") else line for line in block.splitlines()]
    assert lines and all(line.startswith("  ") for line in lines), block
    return "\n".join(lines)


def test_the_example_is_the_one_the_template_shows():
    body = migrate_example()
    assert 'sudo -n systemctl start "$u@$build.service"' in body
    assert "install -m 644" in body


class TestTheMigrateExample:
    """The hooks template's commented migrate, through the core (#640's first case)."""

    @staticmethod
    def started(harness) -> list[str]:
        """The migrate units a deploy started, in order."""
        start = "sudo systemctl start "
        return [
            c[len(start) :]
            for c in harness.calls()
            if c.startswith(start + "acme-migrate")
        ]

    @staticmethod
    def hooked(tmp_path) -> Path:
        """A fresh consumer whose migrate hook is the template's example."""
        require_linux_tools()
        repo = harnessed(tmp_path)
        hooks = repo / "scripts" / "deploy_hooks.sh"
        text = hooks.read_text()
        old = "migrate() { # <target>\n  :\n}"
        assert old in text
        hooks.write_text(
            text.replace(old, f"migrate() {{ # <target>\n{migrate_example()}\n}}")
        )
        rendered = render(UNITS / "migrate@.tmpl", PROJECT="acme")
        assert (repo / "deploy" / "acme-migrate@.service").read_text() == rendered
        return repo

    @pytest.fixture
    def harness(self, tmp_path):
        repo = self.hooked(tmp_path / "c")
        h = load(repo / DEST).Harness(repo, tmp_path / "h")
        yield h
        h.cleanup()

    def test_a_migration_that_exits_0_deploys_and_verifies(self, harness):
        harness.uninstall("acme-migrate@.service")
        result = harness.deploy()
        assert result.returncode == 0, result.stdout + result.stderr
        build = harness.build(harness.main[-1])
        assert harness.target("live") and harness.target("live").endswith(build)
        calls = harness.calls()
        installed = next(
            i for i, c in enumerate(calls)
            if c.startswith("sudo install -m 644 ") and c.endswith("/acme-migrate@.service")
        )  # fmt: skip
        started = calls.index(f"sudo systemctl start acme-migrate@{build}.service")
        switched = next(i for i, c in enumerate(calls) if c.startswith("sudo mv -T"))
        assert installed < started, "installed from the release, then run"
        # The first switch is dev's; live's comes after its own migration.
        lives = next(
            i for i, c in enumerate(calls)
            if c.startswith("sudo mv -T") and c.endswith("/live")
        )  # fmt: skip
        assert switched < started < lives
        assert harness.installed("acme-migrate@.service") == harness.release_file(
            build, "deploy/acme-migrate@.service"
        )

    def test_a_migration_that_fails_refuses_with_nothing_switched(self, harness):
        assert harness.deploy().returncode == 0
        before = (harness.target("live"), harness.target("dev"))
        harness.push()
        harness.reset_log()
        result = harness.deploy(FAKE_START_FAIL="acme-migrate-dev@*")
        assert result.returncode == 1, result.stdout + result.stderr
        assert "migrate failed for dev" in result.stderr, (
            "dev goes first, and stops there"
        )
        assert (harness.target("live"), harness.target("dev")) == before
        assert not [
            c for c in harness.calls() if c.startswith("sudo systemctl restart ")
        ]

    def test_a_rerun_of_the_same_build_migrates_again(self, harness):
        """On every deploy, the same build's again included (hook-contract.md)."""
        assert harness.deploy().returncode == 0
        harness.reset_log()
        assert harness.deploy("--verify").returncode == 0
        build = harness.build(harness.main[-1])
        assert f"sudo systemctl start acme-migrate@{build}.service" in harness.calls()

    def test_858_a_dev_deploy_never_starts_lives_migration(self, harness):
        """The issue's command: a branch's commit, deployed to dev alone, ran its
        migration on live's database."""
        assert harness.deploy().returncode == 0
        before = harness.target("live")
        harness.push()
        harness.reset_log()
        result = harness.deploy("--target", "dev")
        assert result.returncode == 0, result.stdout + result.stderr
        build = harness.build(harness.main[-1])
        assert self.started(harness) == [f"acme-migrate-dev@{build}.service"]
        assert harness.target("live") == before

    def test_858_a_plain_deploy_migrates_each_target_once_on_its_own(self, harness):
        """It ran live's twice: once for dev, before live's turn."""
        harness.uninstall("acme-migrate-dev@.service")
        assert harness.deploy().returncode == 0
        build = harness.build(harness.main[-1])
        assert self.started(harness) == [
            f"acme-migrate-dev@{build}.service",
            f"acme-migrate@{build}.service",
        ]
        assert harness.installed("acme-migrate-dev@.service") == harness.release_file(
            build, "deploy/acme-migrate-dev@.service"
        )

    @pytest.mark.parametrize(
        "target, unit",
        [("dev", "acme-migrate-dev@.service"), ("live", "acme-migrate@.service")],
    )
    def test_858_a_target_with_no_migrate_unit_is_refused(self, tmp_path, target, unit):
        """An installed copy an older release left doesn't stand in for it."""
        repo = self.hooked(tmp_path / "c")
        h = load(repo / DEST).Harness(repo, tmp_path / "h")
        try:
            assert h.deploy().returncode == 0
            assert h.installed(unit)
            before = h.target(target)
            h.push({f"deploy/{unit}": None})
            h.reset_log()
            result = h.deploy("--target", target)
            assert result.returncode == 1, result.stdout + result.stderr
            assert f"migrate failed for {target}" in result.stderr
            assert f"no {unit}" in result.stdout + result.stderr
            assert self.started(h) == [] and h.target(target) == before
        finally:
            h.cleanup()


def test_the_core_the_harness_drives_is_the_consumers(tmp_path):
    """Never this skill's own assets/deploy.sh: the consumer's installed copy."""
    require_linux_tools()
    repo = harnessed(tmp_path / "c")
    h = load(repo / DEST).Harness(repo, tmp_path / "h")
    try:
        assert (h.checkout / "scripts" / "deploy.sh").read_bytes() == (
            repo / "scripts" / "deploy.sh"
        ).read_bytes()
        assert (repo / "scripts" / "deploy.sh").read_bytes() == CORE.read_bytes()
    finally:
        h.cleanup()


def test_a_service_that_dies_fails_its_health_check_and_switches_back(tmp_path):
    """CR 3715: a dead unit's /health refuses to connect, as curl finds it, so a
    consumer verifying by verify_http_health switches back rather than verifying
    a dead build."""
    require_linux_tools()
    repo = harnessed(tmp_path / "c")
    hooks = repo / "scripts" / "deploy_hooks.sh"
    url = "http://127.0.0.1:8000/health"
    by_health = (
        f'    acme-api.service) verify_http_health {url} "$2" ;;\n    *) return 2 ;;'
    )
    hooks.write_text(hooks.read_text().replace("    *) return 2 ;;", by_health, 1))
    h = load(repo / DEST).Harness(repo, tmp_path / "h")
    try:
        h.health(url, "acme-api.service")
        assert h.deploy().returncode == 0
        before = h.target("live")
        sha = h.push()
        result = h.deploy("--target", "live", FAKE_DIES_ON=h.build(sha))
        assert result.returncode == 1, result.stdout + result.stderr
        assert f"{url} did not answer" in result.stderr, result.stderr
        assert h.target("live") == before
        assert h.active("acme-api.service"), "switched back onto the build that answers"
    finally:
        h.cleanup()


class TestCiAuthToken:
    """#845: a consumer on CI_AUTH=token has no token in its own CI, and every
    case would be refused there; an agent's shell has a real one, which no
    throwaway deploy should be handed."""

    ECHO = (
        'migrate() {{ echo "${{DEPLOY_GITHUB_TOKEN:-}}/${{GH_TOKEN:-}}/'
        '${{GITHUB_TOKEN:-}}" > "{out}"; }}\n'
    )

    @pytest.fixture
    def harness(self, tmp_path, monkeypatch):
        require_linux_tools()
        for name in ("DEPLOY_GITHUB_TOKEN", "GH_TOKEN", "GITHUB_TOKEN"):
            monkeypatch.delenv(name, raising=False)
        repo = harnessed(tmp_path / "c")
        self.hooks = repo / "scripts" / "deploy_hooks.sh"
        with self.hooks.open("a") as f:
            f.write("CI_AUTH=token\n")
        self.build = lambda: load(repo / DEST).Harness(repo, tmp_path / "h")
        made = []

        def make():
            made.append(self.build())
            return made[-1]

        yield make
        for h in made:
            h.cleanup()

    def test_a_shell_with_no_token_deploys(self, harness):
        result = harness().deploy()
        assert result.returncode == 0, result.stdout + result.stderr
        assert "asked with DEPLOY_GITHUB_TOKEN" in result.stderr

    def test_a_case_can_play_a_host_with_none(self, harness):
        result = harness().deploy(DEPLOY_GITHUB_TOKEN="")
        assert result.returncode == 1
        assert "neither DEPLOY_GITHUB_TOKEN nor GH_TOKEN" in result.stderr

    def test_the_callers_own_never_reaches_a_deploy(
        self, harness, tmp_path, monkeypatch
    ):
        """Read from a hook under anonymous, where the core leaves them alone."""
        out = tmp_path / "seen"
        with self.hooks.open("a") as f:
            f.write("CI_AUTH=anonymous\n" + self.ECHO.format(out=out))
        for name in ("DEPLOY_GITHUB_TOKEN", "GH_TOKEN", "GITHUB_TOKEN"):
            monkeypatch.setenv(name, "ghp_the_callers_own")
        assert harness().deploy().returncode == 0
        assert out.read_text() == "harness-stand-in//\n"


class TestTheHealthBody:
    """#852: a hook may check any jq expression, so the fake answers any body.
    The shapes are the three adopters': a second field (CannObserv/notifier), a
    nested build (wslcb-licensing-tracker), a /ready that names no build."""

    HEALTH = "http://127.0.0.1:8000/health"
    READY = "http://127.0.0.1:8000/ready"
    UNIT = "acme-api.service"
    #: Per shape: the hook's jq for /health, and the body that satisfies it.
    SHAPES = {
        "a second field": (
            '.build == $want and .environment == "production"',
            {"status": "ok", "build": "<build>", "environment": "production"},
        ),
        "a nested build": (
            ".data.build == $want",
            {"status": "ok", "data": {"db": "ok", "build": "<build>"}},
        ),
    }

    @pytest.fixture
    def make(self, tmp_path):
        require_linux_tools()
        made = []

        def make(expr: str):
            repo = harnessed(tmp_path / "c")
            hooks = repo / "scripts" / "deploy_hooks.sh"
            check = (
                f"    {self.UNIT}) verify_http_health {self.HEALTH} \"$2\" '{expr}' &&\n"
                f"      verify_http_health {self.READY} \"$2\" '.db == true' ;;\n"
                "    *) return 2 ;;"
            )
            text = hooks.read_text()
            assert "    *) return 2 ;;" in text
            hooks.write_text(text.replace("    *) return 2 ;;", check, 1))
            h = load(repo / DEST).Harness(repo, tmp_path / "h")
            made.append(h)
            h.health(self.READY, self.UNIT, body={"status": "ready", "db": True})
            return h

        yield make
        for h in made:
            h.cleanup()

    def deployed(self, make, shape: str):
        """A harness whose first build is live, and a second one pushed."""
        expr, body = self.SHAPES[shape]
        h = make(expr)
        h.health(self.HEALTH, self.UNIT, body=body)
        result = h.deploy("--target", "live")
        assert result.returncode == 0, result.stdout + result.stderr
        return h, h.target("live"), h.build(h.push()), body

    def switches_back(self, h, before: str, url: str):
        result = h.deploy("--target", "live")
        assert result.returncode == 1, result.stdout + result.stderr
        assert f"{url} did not answer" in result.stderr
        assert h.target("live") == before
        return result

    @pytest.mark.parametrize("shape", sorted(SHAPES))
    def test_a_body_that_satisfies_the_hook_verifies(self, make, shape):
        h, before, build, _ = self.deployed(make, shape)
        result = h.deploy("--target", "live")
        assert result.returncode == 0, result.stdout + result.stderr
        assert h.target("live") == f"releases/{build}" != before

    def test_up_but_wrong_on_one_build_switches_back(self, make):
        h, before, build, body = self.deployed(make, "a second field")
        h.health_on(build, self.HEALTH, {**body, "environment": "development"})
        result = self.switches_back(h, before, self.HEALTH)
        assert '"environment":"development"' in result.stderr, "it was up, and wrong"

    def test_one_url_down_on_one_build_switches_back(self, make):
        """power-map's case: /health answers, and /ready can't reach the database."""
        h, before, build, _ = self.deployed(make, "a nested build")
        h.health_on(build, self.READY, None)
        result = self.switches_back(h, before, self.READY)
        assert "it said: nothing" in result.stderr

    def test_a_full_sha_names_the_same_build(self, make):
        h, before, _, _ = self.deployed(make, "a nested build")
        h.health_on(h.main[-1], self.READY, None)
        self.switches_back(h, before, self.READY)

    def test_the_last_answer_for_a_build_wins(self, make):
        h, _, build, body = self.deployed(make, "a second field")
        h.health_on(build, self.HEALTH, None)
        h.health_on(build, self.HEALTH, body)
        assert h.deploy("--target", "live").returncode == 0

    def test_stale_on_misreports_the_build_inside_a_body(self, make):
        h, before, build, _ = self.deployed(make, "a nested build")
        result = h.deploy("--target", "live", FAKE_HEALTH_STALE_ON=build)
        assert result.returncode == 1, result.stdout + result.stderr
        assert '"build":"stale"' in result.stderr
        assert h.target("live") == before

    def test_a_body_survives_tabs_quotes_and_backslashes(self, make):
        h = make(r'.build == $want and .note == "a\tb \"c\" \\d"')
        body = {"build": h.BUILD, "note": 'a\tb "c" \\d'}
        h.health(self.HEALTH, self.UNIT, body=body)
        result = h.deploy("--target", "live")
        assert result.returncode == 0, result.stdout + result.stderr

    def test_dropping_a_urls_line_still_takes_it_down(self, make):
        """CannObserv/power-map's test edits health.tsv: one line per URL (#852)."""
        h, _, _, _ = self.deployed(make, "a nested build")
        table = h.fake / "health.tsv"
        lines = table.read_text().splitlines(keepends=True)
        assert len(lines) == 2
        table.write_text("".join(x for x in lines if "/ready" not in x))
        result = h.deploy("--target", "live")
        assert result.returncode == 4, "down for both builds, so neither verifies"

    def test_a_mistake_in_a_test_is_refused(self, make):
        h, _, build, body = self.deployed(make, "a nested build")
        with pytest.raises(ValueError, match="field"):
            h.health(self.HEALTH, self.UNIT, field="build", body=body)
        with pytest.raises(ValueError, match="already"):  # the first row wins
            h.health(self.READY, self.UNIT, body={"db": False})
        with pytest.raises(ValueError, match="health"):
            h.health_on(build, "http://127.0.0.1:8000/typo", None)
        with pytest.raises(subprocess.CalledProcessError):
            h.health_on("0123456789ab", self.READY, None)

    def test_the_pages_example_runs_as_written(self, make):
        """CR 5719: hook-harness.md's own snippets, in order, on a fresh harness."""
        page = (SKILL / "references" / "hook-harness.md").read_text()
        section = page.split("### A health body", 1)[1].split("\nEach `FAKE_", 1)[0]
        blocks = re.findall(r"```python\n(.*?)```", section, flags=re.S)
        assert len(blocks) == 2
        h = make('.data.build == $want and .data.environment == "production"')
        (h.fake / "health.tsv").write_text("")  # the page registers both itself
        base = self.HEALTH.removesuffix("/health")
        exec("\n".join(blocks), {"h": h, "base": base, "unit": self.UNIT})
