"""deploying-releases' fresh mode renders a consumer whose own tests pass (#372).

A fixture consumer is rendered as references/fresh.md says: the core and
hooks template installed, the hooks filled in, the units rendered from
assets/units/, and assets/tests/ copied to tests/deploy/. Its generated tests
must pass as rendered, and each invariant they hold must fail when broken.
Portable: no host tools beyond bash and git.
"""

from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests.structural.deploying_releases_rig import INSTALL, SKILL, clean_env
from tests.utils.nested_pytest import nested_pytest_env

UNITS = SKILL / "assets" / "units"
TESTS = SKILL / "assets" / "tests"
DEPLOYMENT = SKILL / "assets" / "DEPLOYMENT.md.tmpl"


def render(template: Path, **values: str) -> str:
    text = template.read_text()
    for key, value in values.items():
        text = text.replace(f"<{key}>", value)
    return text


REFERENCES = UNITS.parents[1] / "references"


def as_dev(unit: str) -> str:
    """The dev unit fresh.md describes: its own target, env file, runtime
    directory and port (#852)."""
    for old, new in (
        ("/srv/acme/live", "/srv/acme/dev"),
        ("/etc/acme/acme.env", "/etc/acme/dev.env"),
        ("RuntimeDirectory=acme", "RuntimeDirectory=acme-dev"),
        ("/run/acme/", "/run/acme-dev/"),
        ("--port 8000", "--port 8001"),
        ("OOMScoreAdjust=-500\n", ""),
    ):
        assert old in unit, old
        unit = unit.replace(old, new)
    return unit


def as_dev_migration(unit: str) -> str:
    """Dev's migrate unit, as fresh.md describes it: the same release, its own
    database (#858)."""
    for old, new in (
        ("/etc/acme/acme.env", "/etc/acme/dev.env"),
        ("credentials/database_url", "credentials/dev_database_url"),
        ("SyslogIdentifier=acme-migrate", "SyslogIdentifier=acme-migrate-dev"),
    ):
        assert old in unit, old
        unit = unit.replace(old, new)
    return unit


def consumer(tmp: Path) -> Path:
    repo = tmp / "acme"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True, env=clean_env())
    result = subprocess.run(
        ["bash", str(INSTALL), "--repo", str(repo)],
        capture_output=True,
        text=True,
        env=clean_env(),
    )
    assert result.returncode == 0, result.stderr
    hooks = repo / "scripts" / "deploy_hooks.sh"
    text = hooks.read_text().replace('PROJECT="<PROJECT>"', "PROJECT=acme")
    text = text.replace('GITHUB_REPO="<OWNER>/<REPO>"', "GITHUB_REPO=CannObserv/acme")
    text = text.replace(
        "HOST_CONFIGS=()",
        'HOST_CONFIGS=("sysctl.d/60-acme.conf=/etc/sysctl.d/60-acme.conf")',
    )
    hooks.write_text(text)
    deploy = repo / "deploy"
    deploy.mkdir()
    api = render(
        UNITS / "service.tmpl",
        PROJECT="acme",
        NAME="api",
        EXEC_START="uvicorn src.api.main:app --host 127.0.0.1 --port 8000",
    )
    (deploy / "acme-api.service").write_text(api)
    (deploy / "acme-api-dev.service").write_text(as_dev(api))
    (deploy / "acme-sweep.service").write_text(
        render(UNITS / "oneshot.tmpl", PROJECT="acme", NAME="sweep", MODULE="src.sweep")
    )
    migrate = render(UNITS / "migrate@.tmpl", PROJECT="acme")
    (deploy / "acme-migrate@.service").write_text(migrate)
    (deploy / "acme-migrate-dev@.service").write_text(as_dev_migration(migrate))
    (deploy / "acme-sweep.timer").write_text(
        render(UNITS / "timer.tmpl", PROJECT="acme", NAME="sweep", INTERVAL="10min")
    )
    (deploy / "sysctl.d").mkdir()
    (deploy / "sysctl.d" / "60-acme.conf").write_text("vm.swappiness = 10\n")
    (repo / "tests" / "deploy").mkdir(parents=True)
    for path in TESTS.glob("test_*.py"):
        shutil.copy(path, repo / "tests" / "deploy" / path.name)
    (repo / "DEPLOYMENT.md").write_text(render(DEPLOYMENT, PROJECT="acme"))
    return repo


def run_tests(repo: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "-p",
            "no:cacheprovider",
            "tests/deploy",
        ],
        cwd=repo,
        capture_output=True,
        text=True,
        # The nested scrub (#554); its temp root beside the consumer, in the
        # calling test's tmp_path.
        env=nested_pytest_env(repo.parent, clean_env()),
        timeout=120,
    )


@pytest.fixture
def repo(tmp_path) -> Path:
    return consumer(tmp_path)


def test_the_rendered_consumer_passes_its_own_tests(repo):
    result = run_tests(repo)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "passed" in result.stdout


def test_no_placeholder_survives_rendering(repo):
    for path in [*(repo / "deploy").glob("acme-*"), repo / "DEPLOYMENT.md"]:
        assert not re.search(r"<[A-Z_]+>", path.read_text()), path.name


def test_the_units_render_onto_the_release_not_the_checkout(repo):
    api = (repo / "deploy" / "acme-api.service").read_text()
    assert "WorkingDirectory=/srv/acme/live" in api
    wrapper = """ExecStart=/bin/sh -c 'exec "$$(pwd -P)/.venv/bin/$$0" "$$@"' """
    assert wrapper + "uvicorn " in api
    assert "SyslogIdentifier=%N" in api
    assert "User=acme" in api


def test_a_second_start_can_still_write_the_build_id(tmp_path):
    """REVISION is read-only in a release, `cp` keeps that mode, and
    RuntimeDirectoryPreserve=yes keeps the copy. Without -f, every start after
    the first failed with "Permission denied", on 24.04 and 26.04 (#958)."""
    if os.geteuid() == 0:
        pytest.skip("root writes over a read-only file, as a unit's User= can't")
    text = render(UNITS / "service.tmpl", PROJECT="acme")
    (command,) = re.findall(r"^ExecStartPre=(.*REVISION.*)$", text, flags=re.M)
    argv = shlex.split(command.replace("/run/acme", str(tmp_path / "run")))
    (tmp_path / "run").mkdir()
    revision = tmp_path / "REVISION"
    for build in ("build1", "build2"):
        revision.unlink(missing_ok=True)
        revision.write_text(build)
        revision.chmod(0o444)
        subprocess.run(argv, cwd=tmp_path, check=True)
        assert (tmp_path / "run" / "build-id").read_text() == build


def systemd_argv(line: str, instance: str) -> list[str]:
    """An ExecStart= value as systemd execs it: split, then %i, %% and $$ resolved.
    A bare $ or % is refused: systemd would expand it before the shell saw it."""
    assert "$" not in line.replace("$$", ""), f"a bare $ systemd expands: {line}"
    assert not re.search(r"%[^i%]", line.replace("%%", "")), f"a bare %: {line}"
    specifier = {"i": instance, "%": "%"}
    return [
        re.sub(r"%([i%])", lambda m: specifier[m.group(1)], word).replace("$$", "$")
        for word in shlex.split(line)
    ]


PROBE = """\
import os, sys
os.symlink("releases/next", "{root}/live.new")
os.replace("{root}/live.new", "{root}/live")
import lazy_dep
print(sys.prefix, lazy_dep.RELEASE)
"""


PYTHON_UNITS = pytest.mark.parametrize(
    "template, values",
    [
        ("service.tmpl", {"NAME": "api", "EXEC_START": "python -m probe"}),
        ("oneshot.tmpl", {"NAME": "sweep", "MODULE": "probe"}),
    ],
    ids=["service", "oneshot"],
)


def exec_start_on(template: str, values: dict[str, str], root: Path) -> list[str]:
    """The unit's ExecStart= as systemd execs it, /srv/acme moved to root."""
    unit = render(UNITS / template, PROJECT="acme", **values)
    (exec_start,) = re.findall(r"^ExecStart=(.*)$", unit, flags=re.M)
    (workdir,) = re.findall(r"^WorkingDirectory=(.*)$", unit, flags=re.M)
    assert workdir == "/srv/acme/live"
    return [
        w.replace("/srv/acme", str(root)) for w in systemd_argv(exec_start, "unused")
    ]


@PYTHON_UNITS
def test_a_unit_execs_python_by_the_release_not_the_link(tmp_path, template, values):
    """#649: the path python is exec'd by is the one it takes sys.prefix from
    on Linux, so it must name the release WorkingDirectory= resolved, never
    live. A stub interpreter prints it, so this runs on any host. Its
    arguments arrive as systemd split them: a quoted one stays whole, never
    parsed again by the shell (CR 3614)."""
    root = tmp_path.resolve()
    release = root / "releases" / "first"
    (release / ".venv" / "bin").mkdir(parents=True)
    stub = release / ".venv" / "bin" / "python"
    stub.write_text('#!/bin/sh\nfor a in "$0" "$@"; do echo "$a"; done\n')
    stub.chmod(0o755)
    (root / "live").symlink_to("releases/first")
    want = [str(stub), "-m", "probe"]
    if "EXEC_START" in values:
        values = {**values, "EXEC_START": f"{values['EXEC_START']} --cfg '/x y.json'"}
        want += ["--cfg", "/x y.json"]
    result = subprocess.run(
        exec_start_on(template, values, root),
        cwd=root / "live",
        env={"PATH": os.defpath},
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == want, (
        f"{template}'s ExecStart= runs {result.stdout.splitlines()}: through the "
        "link, a draining process imports the next release"
    )


@PYTHON_UNITS
def test_a_unit_runs_the_release_it_started_on_after_live_moves(
    tmp_path, template, values
):
    """#649's consequence, on a real venv: python started through the live link
    takes sys.prefix, and so site-packages, from the link, and a process still
    draining after the switch imports the next release's packages. The probe
    moves live as the core's swap does, then imports."""
    if sys.platform != "linux":
        pytest.skip(
            "macOS's Python resolves the path it was exec'd by, so the link "
            "can't mislead it; #649 is Linux's, where the hosts run"
        )
    root = tmp_path.resolve()
    first = root / "releases" / "first"
    subprocess.run(
        [sys.executable, "-m", "venv", "--without-pip", str(first / ".venv")],
        check=True,
    )
    shutil.copytree(first, root / "releases" / "next", symlinks=True)
    for name in ("first", "next"):
        release = root / "releases" / name
        (site,) = (release / ".venv").glob("lib/python3*/site-packages")
        (site / "lazy_dep.py").write_text(f"RELEASE = {name!r}\n")
        (release / "probe.py").write_text(PROBE.format(root=root))
    (root / "live").symlink_to("releases/first")
    result = subprocess.run(
        exec_start_on(template, values, root),
        cwd=root / "live",
        env={"PATH": os.defpath},
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    prefix, imported = result.stdout.split()
    assert (prefix, imported) == (str(first / ".venv"), "first"), (
        f"{template}'s ExecStart= ran {prefix} and imported the {imported} release"
    )


MIGRATE_RUNS = {
    "current or ahead": (0, 0, False),
    "behind": (3, 0, True),
    "a failed upgrade": (3, 1, True),
    "an error": (2, 2, False),
}


@pytest.mark.parametrize("case", sorted(MIGRATE_RUNS))
def test_the_migrate_template_upgrades_only_when_behind(tmp_path, case):
    state_rc, want_rc, upgrades = MIGRATE_RUNS[case]
    unit = render(UNITS / "migrate@.tmpl", PROJECT="acme")
    (exec_start,) = re.findall(r"^ExecStart=(.*)$", unit, flags=re.M)
    sha = "0123456789ab"
    release = tmp_path / "releases" / sha
    venv = release / ".venv" / "bin"
    venv.mkdir(parents=True)
    log = tmp_path / "calls"
    for name, rc in (("python", state_rc), ("alembic", 1 if want_rc == 1 else 0)):
        (venv / name).write_text(f'#!/bin/sh\necho "{name} $*" >>"{log}"\nexit {rc}\n')
        (venv / name).chmod(0o755)
    argv = [
        w.replace("/srv/acme", str(tmp_path)) for w in systemd_argv(exec_start, sha)
    ]
    result = subprocess.run(argv, cwd=release, env={"PATH": os.defpath})
    calls = log.read_text().splitlines()
    assert result.returncode == want_rc
    assert calls[0] == "python -m src.core.schema_state"
    assert calls[1:] == (["alembic upgrade head"] if upgrades else [])


def test_a_journal_stdout_still_passes(repo):
    api = repo / "deploy" / "acme-api.service"
    api.write_text(
        api.read_text().replace("Type=simple", "Type=simple\nStandardOutput=journal")
    )
    result = run_tests(repo)
    assert result.returncode == 0, result.stdout + result.stderr


SHARED = "test_a_dev_unit_loads_none_of_lives_files"
LOADS = "EnvironmentFile=/etc/acme/"
BREAKS = {
    "a unit on the checkout": (
        "deploy/acme-api.service",
        lambda t: t.replace(
            "WorkingDirectory=/srv/acme/live", "WorkingDirectory=/home/exedev/acme"
        ),
        "test_no_unit_names_home",
    ),
    "a unit that syncs": (
        "deploy/acme-sweep.service",
        lambda t: t.replace(
            "ExecStart=", "ExecStartPre=/usr/local/bin/uv sync --frozen\nExecStart="
        ),
        "test_no_unit_runs_uv",
    ),
    "a dev unit on live": (
        "deploy/acme-api-dev.service",
        lambda t: t.replace("/srv/acme/dev", "/srv/acme/live"),
        "test_working_directory_is_a_target",
    ),
    "a stray file": (
        "deploy/notes.txt",
        lambda t: "notes\n",
        "test_every_file_under_units_dir_is_a_unit_or_a_host_config",
    ),
    "a timer template the core never installs": (
        "deploy/acme@nightly.timer",
        lambda t: "[Timer]\n",
        "test_every_file_under_units_dir_is_a_unit_or_a_host_config",
    ),
    "an inline secret": (
        "deploy/acme-api.service",
        lambda t: t.replace(
            "Environment=PYTHONDONTWRITEBYTECODE=1", "Environment=API_TOKEN=abc"
        ),
        "test_no_secret_inline",
    ),
    "a sandbox option that breaks a service": (
        "deploy/acme-api.service",
        lambda t: t.replace(
            "LockPersonality=yes", "LockPersonality=yes\nProtectControlGroups=yes"
        ),
        "test_no_sandbox_option_that_breaks_a_service",
    ),
    "a service with no start limit": (
        "deploy/acme-api.service",
        lambda t: t.replace("StartLimitBurst=10\n", ""),
        "test_a_long_running_service_caps_its_restarts_in_unit",
    ),
    "a start limit in [Service], which systemd ignores": (
        "deploy/acme-api-dev.service",
        lambda t: t.replace("StartLimitIntervalSec=300\n", "").replace(
            "[Service]\n", "[Service]\nStartLimitIntervalSec=300\n"
        ),
        "test_a_long_running_service_caps_its_restarts_in_unit",
    ),
    "a start limit turned off": (
        "deploy/acme-api.service",
        lambda t: t.replace("StartLimitIntervalSec=300", "StartLimitIntervalSec=0"),
        "test_a_long_running_service_caps_its_restarts_in_unit",
    ),
    "a start limit turned off with a unit": (
        "deploy/acme-api.service",
        lambda t: t.replace("StartLimitIntervalSec=300", "StartLimitIntervalSec=0s"),
        "test_a_long_running_service_caps_its_restarts_in_unit",
    ),
    "a priority prefix journald keeps": (
        "deploy/acme-sweep.service",
        lambda t: t.replace("Type=oneshot", "Type=oneshot\nSyslogLevelPrefix=no"),
        "test_stdout_is_the_journal_and_its_prefix_is_stripped",
    ),
    "stdout that is not the journal": (
        "deploy/acme-api.service",
        lambda t: t.replace("Type=simple", "Type=simple\nStandardOutput=null"),
        "test_stdout_is_the_journal_and_its_prefix_is_stripped",
    ),
    "a service that starts python through the link": (
        "deploy/acme-sweep.service",
        lambda t: re.sub(
            r"^ExecStart=.*$",
            "ExecStart=/srv/acme/live/.venv/bin/python -m src.sweep",
            t,
            flags=re.M,
        ),
        "test_no_service_starts_python_through_a_target",
    ),
    "a dev service that starts python through its link": (
        "deploy/acme-api-dev.service",
        lambda t: re.sub(
            r"^ExecStart=.*$",
            "ExecStart=/srv/acme/dev/.venv/bin/python3 -m uvicorn src.api.main:app",
            t,
            flags=re.M,
        ),
        "test_no_service_starts_python_through_a_target",
    ),
    "a migration from another release": (
        "deploy/acme-migrate@.service",
        lambda t: t.replace(
            "WorkingDirectory=/srv/acme/releases/%i",
            "WorkingDirectory=/srv/acme/releases/0123456789ab",
        ),
        "test_a_template_runs_a_target_or_the_release_its_instance_names",
    ),
    "a migration that runs the live release's code": (
        "deploy/acme-migrate@.service",
        lambda t: t.replace("exec /srv/acme/releases/%i/", "exec /srv/acme/live/"),
        "test_a_template_runs_a_target_or_the_release_its_instance_names",
    ),
    "a dev unit on live's env file": (
        "deploy/acme-api-dev.service",
        lambda t: t.replace("/etc/acme/dev.env", "/etc/acme/acme.env"),
        SHARED,
    ),
    "a dev unit on live's env file, optionally": (
        "deploy/acme-api-dev.service",
        lambda t: t.replace("=/etc/acme/dev.env", "=-/etc/acme/acme.env"),
        SHARED,
    ),
    "a dev unit that adds live's env file": (
        "deploy/acme-api-dev.service",
        lambda t: t.replace(
            "EnvironmentFile=/etc/acme/dev.env",
            "EnvironmentFile=/etc/acme/dev.env\nEnvironmentFile=/etc/acme/acme.env",
        ),
        SHARED,
    ),
    "a dev unit that shares live's file with no reason": (
        "deploy/acme-api-dev.service",
        lambda t: t.replace(
            "EnvironmentFile=/etc/acme/dev.env",
            "# shared with live:\nEnvironmentFile=/etc/acme/acme.env",
        ),
        SHARED,
    ),
    "a dev unit whose reason is not on the line above": (
        "deploy/acme-api-dev.service",
        lambda t: t.replace(
            "EnvironmentFile=/etc/acme/dev.env",
            "# shared with live: flags only\n\nEnvironmentFile=/etc/acme/acme.env",
        ),
        SHARED,
    ),
    "a dev template on live's env file": (
        "deploy/acme-task@.service",
        lambda t: (
            "[Service]\nType=oneshot\nWorkingDirectory=/srv/acme/dev\n"
            "EnvironmentFile=/etc/acme/acme.env\n"
        ),
        SHARED,
    ),
    "an edited core": (
        "scripts/deploy.sh",
        lambda t: t + "# a local fix\n",
        "test_the_core_is_unedited",
    ),
    "a helper in the hooks": (
        "scripts/deploy_hooks.sh",
        lambda t: t + "my_helper() { :; }\n",
        "test_the_hooks_define_only_the_six_hooks",
    ),
}


@pytest.mark.parametrize("name", sorted(BREAKS))
def test_each_invariant_fails_when_broken(repo, name):
    rel, change, test = BREAKS[name]
    path = repo / rel
    path.write_text(change(path.read_text() if path.exists() else ""))
    result = run_tests(repo)
    assert result.returncode == 1, result.stdout
    assert test in result.stdout, result.stdout


def edit(repo: Path, name: str, old: str, new: str) -> None:
    path = repo / "deploy" / name
    text = path.read_text()
    assert old in text, old
    path.write_text(text.replace(old, new))


@pytest.mark.parametrize(
    "live, dev",
    [
        ("LoadCredential=dsn:/etc/acme/dsn", "LoadCredential=dsn:/etc/acme/dsn"),
        ("LoadCredential=dsn:/etc/acme/dsn", "LoadCredential=url:/etc/acme/dsn"),
        ("LoadCredential=dsn", "LoadCredential=dsn"),
        ("LoadCredentialEncrypted=dsn:/etc/acme/d", "LoadCredentialEncrypted=dsn:/etc/acme/d"),
    ],
    ids=["same", "renamed", "by-name", "encrypted"],
)  # fmt: skip
def test_a_dev_unit_on_lives_credential_fails(repo, live, dev):
    """Fresh mode keeps the database URL in a credential, not the env file (#852)."""
    edit(repo, "acme-api.service", f"{LOADS}acme.env", f"{LOADS}acme.env\n{live}")
    edit(repo, "acme-api-dev.service", f"{LOADS}dev.env", f"{LOADS}dev.env\n{dev}")
    result = run_tests(repo)
    assert result.returncode == 1, result.stdout
    assert SHARED in result.stdout, result.stdout
    assert "acme-api.service" in result.stdout, "names the live unit"


@pytest.mark.parametrize(
    "old, new",
    [
        (f"{LOADS}dev.env", f"# shared with live: flags only\n{LOADS}acme.env"),
        (f"{LOADS}dev.env", f"{LOADS}acme.env\nEnvironmentFile=\n{LOADS}dev.env"),
        (f"{LOADS}dev.env", f"{LOADS}dev.env\nLoadCredential=dsn:/etc/acme/dev-dsn"),
    ],
    ids=["a-reason", "cleared-by-an-empty-one", "its-own-credential"],
)
def test_a_dev_unit_may_load(repo, old, new):
    credential = f"{LOADS}acme.env\nLoadCredential=dsn:/etc/acme/dsn"
    edit(repo, "acme-api.service", f"{LOADS}acme.env", credential)
    edit(repo, "acme-api-dev.service", old, new)
    result = run_tests(repo)
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize(
    "line",
    [
        "EnvironmentFile = /etc/acme/acme.env",
        "  EnvironmentFile=/etc/acme/acme.env",
        "EnvironmentFile=/etc/acme/*.env",
        "EnvironmentFile=/etc/acme//acme.env",
        "EnvironmentFile=/etc/acme/x/../acme.env",
        "EnvironmentFile=\\\n  /etc/acme/acme.env",
        "LoadCredential=all:/etc/acme/credentials",
    ],
    ids=["spaced", "indented", "glob", "slashes", "dotdot", "continued", "directory"],
)
def test_each_way_to_spell_lives_file_fails(repo, line):
    """CR 5716: systemd reads these as live's file; so must the test."""
    credential = f"{LOADS}acme.env\nLoadCredential=dsn:/etc/acme/credentials/dsn"
    edit(repo, "acme-api.service", f"{LOADS}acme.env", credential)
    edit(repo, "acme-api-dev.service", f"{LOADS}dev.env", f"{LOADS}dev.env\n{line}")
    result = run_tests(repo)
    assert result.returncode == 1, result.stdout
    assert SHARED in result.stdout, result.stdout


@pytest.mark.parametrize(
    "line",
    [
        "EnvironmentFile=/etc/acme/%N.env",
        "EnvironmentFile=/etc/acme/%p.env",
        "EnvironmentFile=/etc/acme/%n",
        "LoadCredential=dsn:/etc/acme/credentials/%N",
    ],
)
def test_the_same_line_in_both_may_name_two_files(repo, line):
    """CR 5717: %N is the unit's own name, so live's and dev's differ."""
    for name, own in (("acme-api.service", "acme"), ("acme-api-dev.service", "dev")):
        edit(repo, name, f"{LOADS}{own}.env", line)
    result = run_tests(repo)
    assert result.returncode == 0, result.stdout + result.stderr


def test_a_migration_from_a_release_is_lives_unless_its_name_says_dev(repo):
    """CR 5721: `migrate@` runs from releases/%i, a target of neither name, and holds
    live's database credential (#858). A dev unit may not load it; a dev
    migration, named so, has its own."""
    dsn = "LoadCredential=database_url:/etc/acme/credentials/database_url"
    live = (repo / "deploy" / "acme-migrate@.service").read_text()
    assert dsn in live and "WorkingDirectory=/srv/acme/releases/%i" in live
    own = repo / "deploy" / "acme-migrate-dev@.service"
    migrate = own.read_text()
    result = run_tests(repo)
    assert result.returncode == 0, result.stdout + result.stderr
    own.write_text(migrate.replace("/dev_database", "/database"))
    result = run_tests(repo)
    assert result.returncode == 1 and "acme-migrate@.service" in result.stdout
    own.unlink()
    edit(repo, "acme-api-dev.service", f"{LOADS}dev.env", f"{LOADS}dev.env\n{dsn}")
    result = run_tests(repo)
    assert result.returncode == 1, result.stdout
    assert SHARED in result.stdout and "acme-migrate@.service" in result.stdout


def test_858_fresh_mode_gives_dev_its_own_migration_and_drops_the_warning():
    """The done-when: how a repo with both gets one, each line the copy changes,
    and no advice to work around the example."""
    text = (REFERENCES / "fresh.md").read_text()
    section = text.split("## A dev unit", 1)[1].split("\n## ", 1)[0]
    assert "`<PROJECT>-migrate-dev@.service`" in section
    for line in (
        "dev.env",
        "dev_database_url",
        "SyslogIdentifier=<PROJECT>-migrate-dev",
    ):
        assert line in section.split("migrate-dev@.service", 1)[1], line
    assert "don't use the template's" not in text
