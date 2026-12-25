"""patching-hosts: units that follow a release layout's `live` link (#882).

On a host laid out by deploying-releases, `install-due.sh` and
`install-report.sh` resolved their own directory first, so run through
`live` they pinned the one release behind it: the old release's script with
the new release's knob after a deploy, and no script once it was pruned.
Three hosts ran the check from the deploy checkout instead.

What this file pins, for both installers, on `live -> releases/bbb` with the
skill and a knob in each release:

- `--scripts-dir DIR` puts DIR in `ExecStart=` as given, so `--check` is
  clean after the link moves to a release with the same templates;
- without it, the units name the resolved directory, as they always did;
- DIR must be absolute and lead, as the kernel follows it, to the directory
  the installer itself runs from, and hold nothing a unit can't;
- the unit runs as root whatever the link leads to, so every directory and
  link on the way is root's (or the runner's, under `--root`) and writable by
  nobody else, as the deploy core holds /srv/<project> to;
- the linked-worktree refusal (#829) follows each link: one that leads into a
  linked worktree, and one that sits in one and leads out, the knob's too.
"""

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.structural.patching_hosts_rig import SKILL, clean_env

KNOB = (
    "posture scheduled\nwindow Mon 23:00-05:00\n[host web-1]\n"
    "patch-due 01ARZ3NDEKTSV4RRFFQ69G5FAV\n"
    "report web-1 http://inventory.example:8000 /etc/patching-hosts/inventory-key\n"
)
UNITS = "etc/systemd/system"
#: Each installer, and the script its service runs.
JOBS = {"due": "patch-due.sh", "report": "report.sh"}
SCRIPTS = Path("skill/scripts")
KNOB_AT = Path(".skills/patching-hosts")


@pytest.fixture(autouse=True)
def _umask():
    """The layout's modes, not those of whoever runs the suite."""
    old = os.umask(0o022)
    yield
    os.umask(old)


def _release(at: Path) -> Path:
    for sub in ("scripts", "assets"):
        shutil.copytree(SKILL / sub, at / "skill" / sub)
    (at / KNOB_AT).parent.mkdir()
    (at / KNOB_AT).write_text(KNOB)
    return at


def _point(link: Path, target: str | Path) -> None:
    link.unlink(missing_ok=True)
    link.symlink_to(target)


@pytest.fixture
def app(tmp_path) -> Path:
    """/srv/<project>, as the core lays it out."""
    app = tmp_path.resolve() / "app"
    for build in ("aaa", "bbb"):
        _release(app / "releases" / build)
    _point(app / "live", "releases/bbb")
    return app


@pytest.fixture(params=list(JOBS))
def job(request) -> str:
    return request.param


def run(app: Path, job: str, *args: str, via: Path | None = None, rc: int = 0):
    """The installer run through *via* (live), with the knob there."""
    via = via or app / "live"
    r = subprocess.run(
        ["bash", str(via / SCRIPTS / f"install-{job}.sh"), "--host", "web-1"]
        + ["--config", str(via / KNOB_AT), "--root", str(app.parent / "root"), *args],
        capture_output=True,
        text=True,
        env=clean_env(),
        cwd=app.parent,
    )
    assert r.returncode == rc, f"exit {r.returncode}\n{r.stdout}\n{r.stderr}"
    return r


def exec_start(app: Path, job: str) -> str:
    unit = app.parent / "root" / UNITS / f"patching-hosts-{job}.service"
    (line,) = [
        ln for ln in unit.read_text().splitlines() if ln.startswith("ExecStart=")
    ]
    return line


def refused(app: Path, job: str, directory: str | Path, **kwargs) -> str:
    r = run(app, job, "--scripts-dir", str(directory), rc=2, **kwargs)
    assert not (app.parent / "root" / UNITS).exists(), "a refusal writes nothing"
    return r.stderr


def test_the_units_name_the_link_as_given(app, job):
    run(app, job, "--scripts-dir", str(app / "live" / SCRIPTS))
    assert exec_start(app, job) == (
        f"ExecStart=/bin/bash {app}/live/skill/scripts/{JOBS[job]} "
        f"--host web-1 --config {app}/live/.skills/patching-hosts"
    )


def test_a_trailing_slash_is_dropped(app, job):
    run(app, job, "--scripts-dir", f"{app / 'live' / SCRIPTS}//")
    assert f"/live/skill/scripts/{JOBS[job]} " in exec_start(app, job)


def test_check_stays_clean_after_the_link_moves(app, job):
    option = ("--scripts-dir", str(app / "live" / SCRIPTS))
    run(app, job, *option)
    _point(app / "live", "releases/aaa")
    out = json.loads(run(app, job, *option, "--check").stdout)
    assert out["changed"] == []
    # The defect: without the option, every deploy is a change.
    out = json.loads(run(app, job, "--check", rc=1).stdout)
    assert out["directives"] == {f"patching-hosts-{job}.service": ["Service.ExecStart"]}


def test_without_the_option_the_units_name_the_resolved_directory(app, job):
    run(app, job)
    assert f" {app}/releases/bbb/skill/scripts/{JOBS[job]} " in exec_start(app, job)


# --- what DIR must be --------------------------------------------------------


@pytest.mark.parametrize("directory", ["live/skill/scripts", ""])
def test_a_directory_that_is_not_absolute_is_refused(app, job, directory):
    assert "absolute" in refused(app, job, directory)


@pytest.mark.parametrize(
    "rel", ["releases/aaa/skill/scripts", "live/skill/assets", "live/skill/gone"]
)
def test_another_directory_is_refused(app, job, rel):
    err = refused(app, job, app / rel)
    assert "--scripts-dir" in err and str(app / "releases/bbb" / SCRIPTS) in err


def test_dots_after_a_link_are_read_as_the_kernel_reads_them(app, job):
    """live/.. is releases/, not the directory live is in: bash's cd would say
    otherwise, and the unit would name a path that isn't there."""
    refused(app, job, f"{app}/live/../live/skill/scripts")
    run(app, job, "--scripts-dir", f"{app}/live/../bbb/skill/scripts")


def test_a_path_a_unit_cannot_hold_is_refused(app, job):
    _point(app / "li ve", "releases/bbb")
    assert "can't hold" in refused(app, job, app / "li ve" / SCRIPTS)


def test_links_in_a_circle_are_refused(app, job):
    _point(app / "a", "b")
    _point(app / "b", "a")
    refused(app, job, app / "a" / SCRIPTS)


# --- who could move it -------------------------------------------------------


@pytest.mark.parametrize("mode", [0o775, 0o757], ids=["group", "world"])
@pytest.mark.parametrize("where", ["", "releases", "releases/bbb/skill/scripts"])
def test_a_directory_others_can_write_is_refused(app, job, where, mode):
    (app / where).chmod(mode)
    err = refused(app, job, app / "live" / SCRIPTS)
    assert str(app / where).rstrip("/") in err and "root" in err
    # The default form is as it was: due.md and report.md say who to trust.
    run(app, job)


@pytest.mark.parametrize("name", [None, "probe.sh", "_knob-lib.sh"])
def test_a_script_others_can_write_is_refused(app, job, name):
    """The one the unit names, and those it sources or runs beside it (CR 6166)."""
    script = app / "releases/bbb" / SCRIPTS / (name or JOBS[job])
    script.chmod(0o666)
    assert str(script) in refused(app, job, app / "live" / SCRIPTS)


def test_every_link_on_the_way_is_followed(app, job):
    """live -> hop/current -> releases/bbb: whoever writes hop/ moves it."""
    hop = app.parent / "hop"
    hop.mkdir()
    _point(hop / "current", app / "releases/bbb")
    _point(app / "live", "../hop/current")
    run(app, job, "--scripts-dir", str(app / "live" / SCRIPTS))
    shutil.rmtree(app.parent / "root")
    hop.chmod(0o777)
    assert str(hop) in refused(app, job, app / "live" / SCRIPTS)


def test_a_sticky_directory_is_no_way_in(app, job):
    """/tmp: anyone writes it, and nobody moves another's entry."""
    app.chmod(0o1777)
    run(app, job, "--scripts-dir", str(app / "live" / SCRIPTS))


def test_another_users_directory_is_refused(app):
    """As a runner who owns none of it: root's alone, or the runner's."""
    script = (
        f'. "{SKILL}/scripts/_unit-lib.sh"; id() {{ echo 4242; }}; '
        'unit_scripts_why w "$1" "$2"; printf "%s" "$w"'
    )
    if os.geteuid() == 0:
        pytest.skip("runs as root: every directory here is root's")
    r = subprocess.run(
        ["bash", "-c", script, "_", str(app / "live" / SCRIPTS)]
        + [str(app / "releases/bbb" / SCRIPTS)],
        capture_output=True,
        text=True,
        env=clean_env(),
    )
    assert r.returncode == 0, r.stderr
    assert "root" in r.stdout and "chown" in r.stdout


# --- linked worktrees --------------------------------------------------------


@pytest.fixture
def trees(app) -> Path:
    """main/, a repo holding a release's files, and wt/, a linked worktree."""
    top = app.parent
    _release(top / "main")

    def git(*args: str) -> None:
        subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
            cwd=top / "main",
            env=clean_env(),
            check=True,
            capture_output=True,
        )

    git("init", "-q", ".")
    git("add", "-A")
    git("commit", "-qm", "x")
    git("worktree", "add", "-q", str(top / "wt"))
    return top


def test_a_link_into_a_linked_worktree_is_refused(app, trees, job):
    _point(app / "live", trees / "wt")
    err = refused(app, job, app / "live" / SCRIPTS)
    assert "linked worktree" in err and str(trees / "wt") in err


def test_a_link_that_sits_in_a_linked_worktree_is_refused(app, trees, job):
    """It leads out to a release, and is gone with the worktree all the same."""
    _point(trees / "wt" / "live", app / "releases/bbb")
    err = refused(app, job, trees / "wt" / "live" / SCRIPTS)
    assert "linked worktree" in err and str(trees / "wt") in err


def test_a_knob_reached_through_a_linked_worktree_is_refused(app, trees, job):
    """The unit keeps --config as given, with or without the option."""
    _point(trees / "wt" / "live", app / "releases/bbb")
    r = run(app, job, "--config", str(trees / "wt/live" / KNOB_AT), rc=2)
    assert "linked worktree" in r.stderr and str(trees / "wt") in r.stderr


# --- what says so ------------------------------------------------------------


def test_the_build_step_due_md_gives_carries_what_the_install_needs(tmp_path, job):
    """The core archives the release, which leaves the submodule empty, then
    runs build_extra in it with $sha and $release set. The skill comes at the
    commit the release pins, not the one the checkout's submodule is at."""
    doc = (SKILL / "references" / "due.md").read_text()
    (hook,) = re.findall(
        r"```bash\n(build_extra\(\) \{\n.*?^\}\n)```", doc, re.M | re.S
    )
    top = tmp_path.resolve()
    vendor = "skills-vendor/gregoryfoster-skills"
    skill, host, app = top / "skills", top / "host", top / "app"

    def git(cwd: Path, *args: str) -> str:
        return subprocess.run(
            ["git", "-c", "protocol.file.allow=always", "-c", "user.name=t"]
            + ["-c", "user.email=t@example.invalid", *args],
            cwd=cwd,
            env=clean_env(),
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()

    for sub in ("scripts", "assets"):
        shutil.copytree(SKILL / sub, skill / "skills/patching-hosts" / sub)
    git(skill, "init", "-q", ".")
    git(skill, "add", "-A")
    git(skill, "commit", "-qm", "pinned")
    (host / KNOB_AT).parent.mkdir(parents=True)
    (host / KNOB_AT).write_text(KNOB)
    (host / "scripts").mkdir()
    (host / "scripts/deploy_hooks.sh").write_text(hook)
    git(host, "init", "-q", ".")
    git(host, "submodule", "add", "-q", str(skill), vendor)
    git(host, "add", "-A")
    git(host, "commit", "-qm", "release")
    sha = git(host, "rev-parse", "HEAD")
    git(host / vendor, "rm", "-rq", "skills/patching-hosts/scripts")
    git(host / vendor, "commit", "-qm", "the checkout moved on")
    release = app / "releases/bbb"
    release.mkdir(parents=True)
    build = (
        'set -euo pipefail; sha=$1 release=$2; git -C "$3" archive "$sha" | '
        'tar -x -C "$release"; . "$3/scripts/deploy_hooks.sh"; cd "$release"; build_extra'
    )
    subprocess.run(
        ["bash", "-c", build, "_", sha, str(release), str(host)],
        check=True,
        env=clean_env(),
    )
    _point(app / "live", "releases/bbb")
    scripts = app / "live" / vendor / "skills/patching-hosts/scripts"
    r = subprocess.run(
        ["bash", str(scripts / f"install-{job}.sh"), "--host", "web-1"]
        + ["--scripts-dir", str(scripts), "--config", str(app / "live" / KNOB_AT)]
        + ["--root", str(top / "root")],
        capture_output=True,
        text=True,
        env=clean_env(),
    )
    assert r.returncode == 0, r.stderr
    assert f"/bin/bash {scripts}/{JOBS[job]} " in exec_start(app, job)


def test_help_and_the_reference_have_the_releases_form(job):
    out = subprocess.run(
        ["bash", str(SKILL / "scripts" / f"install-{job}.sh"), "--help"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert "--scripts-dir DIR" in out
    doc = (SKILL / "references" / f"{job}.md").read_text()
    assert "--scripts-dir" in doc and "/srv/<p>/live/" in doc
    assert "`assets/`" in doc, "the installer runs from the release too"
