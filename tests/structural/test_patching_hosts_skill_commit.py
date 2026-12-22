"""patching-hosts: the skill's own commit, in each reading and record (#720).

A vendored skill can move between runs, or inside one. On 2026-11-26 broker,
the host's daily submodule bump landed at the reconnect after the reboot, so
the steps before it and the readings after it ran different commits, and a
finding new in the later one read as the host's. Nothing recorded which
commit of the skill ran.

Each probe reading now carries probe.skill: its commit, read from git's own
files above the script's directory (no git needed, and the same as root),
and whether a tracked file under the skill's directory differs from it.
apply.sh, recovery-point.sh and reboot-chain.sh each add a line to the run
directory's skill-commits, never a column of steps. A reading with a run
(--post-boot, or --refresh-into with --run) whose commit isn't the bulk's
says so in probe.skill.notice, which is never a finding.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.structural import test_patching_hosts_apply as _apply
from tests.structural import test_patching_hosts_probe as _probe
from tests.structural import test_patching_hosts_reboot as _reboot
from tests.structural import test_patching_hosts_recovery as _recovery
from tests.structural.patching_hosts_rig import SKILL, clean_env, dispatcher

LIB = (SKILL / "scripts" / "_probe-lib.sh").read_text()
OLD = "0123456789abcdef" * 2 + "01234567"
NEW = "fedcba9876543210" * 2 + "76543210"
RUN = "var/backups/patching-hosts-20261006T164500Z"
# The rig stubs git, answering nothing; a dirty read needs the real one.
REAL_GIT = (
    "for d in /usr/bin /bin /usr/local/bin /opt/homebrew/bin; do "
    '[ -x "$d/git" ] && exec "$d/git" "$@"; done; exit 127'
)


@pytest.fixture(scope="module", autouse=True)
def _dispatcher(tmp_path_factory):
    with dispatcher(tmp_path_factory):
        yield


def _function(text: str, name: str) -> str:
    m = re.search(rf"^{name}\(\) \{{.*?^\}}$", text, re.M | re.S)
    assert m, name
    return m.group(0)


FNS = "\n".join(_function(LIB, n) for n in ("git_dir_of", "skill_commit"))


def _commit(d: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [
            "bash",
            "-c",
            f'set -euo pipefail\n{FNS}\nskill_commit "$1"; printf %s "$SKILL_COMMIT"',
            "-",
            str(d),
        ],
        capture_output=True,
        text=True,
        env=clean_env(),
        timeout=20,
    )


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def _scripts_under(top: Path) -> Path:
    d = top / "skills" / "patching-hosts" / "scripts"
    d.mkdir(parents=True)
    return d


# --- the commit, from git's own files -------------------------------------------


def test_a_detached_head_is_its_commit(tmp_path):
    _write(tmp_path / "v" / ".git" / "HEAD", OLD + "\n")
    r = _commit(_scripts_under(tmp_path / "v"))
    assert (r.returncode, r.stdout, r.stderr) == (0, OLD, "")


def test_a_branch_is_read_loose_then_packed(tmp_path):
    g = tmp_path / "v" / ".git"
    _write(g / "HEAD", "ref: refs/heads/main\n")
    _write(
        g / "packed-refs",
        f"# pack-refs with: peeled fully-peeled sorted\n{NEW} refs/heads/main\n^{OLD}\n",
    )
    scripts = _scripts_under(tmp_path / "v")
    assert _commit(scripts).stdout == NEW
    _write(g / "refs" / "heads" / "main", OLD + "\n")
    assert _commit(scripts).stdout == OLD


def test_a_submodule_s_git_file_is_followed(tmp_path):
    # As a host vendors the skill: skills-vendor/<repo>/.git names the host
    # repo's modules/ directory, relative to itself, with no newline at its end.
    host = tmp_path / "host"
    _write(host / ".git" / "modules" / "vendor" / "HEAD", NEW + "\n")
    vendor = host / "skills-vendor" / "gregoryfoster-skills"
    _write(vendor / ".git", "gitdir: ../../.git/modules/vendor")
    assert _commit(_scripts_under(vendor)).stdout == NEW


def test_a_worktree_reads_its_branch_from_the_common_directory(tmp_path):
    main = tmp_path / "main" / ".git"
    _write(main / "worktrees" / "w" / "HEAD", "ref: refs/heads/topic\n")
    _write(main / "worktrees" / "w" / "commondir", "../..\n")
    _write(main / "refs" / "heads" / "topic", OLD + "\n")
    w = tmp_path / "w"
    _write(w / ".git", f"gitdir: {main / 'worktrees' / 'w'}\n")
    assert _commit(_scripts_under(w)).stdout == OLD


@pytest.mark.parametrize(
    "head",
    [
        None,  # outside a checkout
        "ref: refs/heads/.invalid\n",  # a reftable repo keeps no ref file
        "ref: ../../../etc/passwd\n",
        "not a commit\n",
    ],
)
def test_otherwise_it_is_empty_without_an_error(tmp_path, head):
    if head is not None:
        _write(tmp_path / "v" / ".git" / "HEAD", head)
    r = _commit(_scripts_under(tmp_path / "v"))
    assert (r.returncode, r.stdout, r.stderr) == (0, "", "")


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        check=True,
        env=clean_env(),
    ).stdout.strip()


def _repo(top: Path) -> Path:
    """A real checkout of the skill's scripts, with one commit."""
    scripts = _scripts_under(top)
    shutil.rmtree(scripts)
    shutil.copytree(SKILL / "scripts", scripts)
    (scripts / "probe.sh").chmod(0o755)
    _write(top / "README.md", "outside the skill\n")
    subprocess.run(["git", "init", "-q", str(top)], check=True, env=clean_env())
    _commit_all(top, "skill")
    return scripts


def _commit_all(top: Path, message: str) -> None:
    _git(top, "add", "-A")
    _git(
        top,
        "-c",
        "user.name=t",
        "-c",
        "user.email=t@example.invalid",
        "-c",
        "commit.gpgsign=false",
        "-c",
        "core.hooksPath=/dev/null",
        "commit",
        "-q",
        "-m",
        message,
    )


def test_a_real_checkout_reads_as_git_does(tmp_path):
    scripts = _repo(tmp_path / "v")
    assert _commit(scripts).stdout == _git(tmp_path / "v", "rev-parse", "HEAD")


# --- the probe's reading ----------------------------------------------------------


@pytest.fixture
def host(tmp_path, monkeypatch) -> _probe.Host:
    """The probe, run from a copy of its scripts whose checkout is at NEW."""
    top = tmp_path / "skill"
    scripts = _scripts_under(top)
    shutil.rmtree(scripts)
    shutil.copytree(SKILL / "scripts", scripts)
    _write(top / ".git" / "HEAD", NEW + "\n")
    monkeypatch.setattr(_probe, "PROBE", scripts / "probe.sh")
    return _probe.Host(tmp_path).knob("class production\nposture automatic\n")


def _run_with(host: _probe.Host, records: str | None) -> None:
    host.write(f"{RUN}/steps", "bulk\tok\t1791000000\t\t\n")
    if records is not None:
        host.write(f"{RUN}/skill-commits", records)


def _after(host: _probe.Host, *extra: str) -> dict:
    return host.run(*host.refreshed(), "--no-language", "--run", "/" + RUN, *extra)


def test_a_reading_names_its_commit_and_no_run_s(host):
    skill = host.run()["probe"]["skill"]
    assert skill["commit"] == NEW
    assert skill["bulk_commit"] is None
    assert skill["notice"] is None


def test_an_after_reading_on_another_commit_than_the_bulk_s_says_so(host):
    _run_with(host, f"recovery-point {OLD} clean\nbulk {OLD} clean\n")
    out = _after(host)
    skill = out["probe"]["skill"]
    assert skill["bulk_commit"] == OLD
    n = skill["notice"]
    assert f"this reading ran {NEW[:12]}; the bulk ran {OLD[:12]}" in n
    # CR 2915: run from anywhere, so the notice names the checkout.
    top = (host.tmp / "skill").resolve()
    assert f"git -C {top} log {OLD[:12]}..{NEW[:12]} -- skills/patching-hosts" in n
    # A notice, never a finding: a knob test that asserts none can't flip.
    assert not [f for f in out["findings"] if "skill" in f["id"]]


def test_a_vendored_skill_s_notice_names_its_submodule(tmp_path, monkeypatch):
    # CR 2915: as a cohort host vendors it, a submodule reached through a
    # symlink, where a pathspec from the host repo's root matches nothing.
    host_repo = tmp_path / "host"
    _write(host_repo / ".git" / "modules" / "vendor" / "HEAD", NEW + "\n")
    vendor = host_repo / "skills-vendor" / "gregoryfoster-skills"
    _write(vendor / ".git", "gitdir: ../../.git/modules/vendor\n")
    scripts = _scripts_under(vendor)
    shutil.rmtree(scripts)
    shutil.copytree(SKILL / "scripts", scripts)
    (host_repo / "skills").mkdir()
    (host_repo / "skills" / "patching-hosts").symlink_to(
        "../skills-vendor/gregoryfoster-skills/skills/patching-hosts"
    )
    probe = host_repo / "skills" / "patching-hosts" / "scripts" / "probe.sh"
    monkeypatch.setattr(_probe, "PROBE", probe)
    h = _probe.Host(tmp_path).knob("class production\nposture automatic\n")
    _run_with(h, f"bulk {OLD} clean\n")
    n = _after(h)["probe"]["skill"]["notice"]
    assert (
        f"git -C {vendor.resolve()} log {OLD[:12]}..{NEW[:12]} -- skills/patching-hosts"
        in n
    )


def test_the_last_bulk_line_is_the_bulk_s(host):
    # A bulk that failed before its upgrade isn't recorded; one that ran
    # twice in a run's directory leaves two lines, and the last ran last.
    _run_with(host, f"bulk {OLD} clean\nbulk {NEW} clean\ntailscale {OLD} -\n")
    skill = _after(host)["probe"]["skill"]
    assert skill["bulk_commit"] == NEW
    assert skill["notice"] is None


@pytest.mark.parametrize(
    "records",
    [
        None,  # a run from before #720
        "recovery-point {old} clean\n",  # no bulk yet
        "bulk - -\n",  # a bulk run outside a checkout
    ],
)
def test_with_no_bulk_commit_there_is_nothing_to_compare(host, records):
    _run_with(host, None if records is None else records.format(old=OLD))
    skill = _after(host)["probe"]["skill"]
    assert skill["bulk_commit"] is None
    assert skill["notice"] is None


def test_post_boot_compares_with_the_newest_run_s_bulk(host):
    _run_with(host, f"bulk {OLD} clean\nreboot-chain {OLD} clean\n")
    skill = host.run("--post-boot")["probe"]["skill"]
    assert skill["bulk_commit"] == OLD
    assert f"the bulk ran {OLD[:12]}" in skill["notice"]


def test_outside_a_checkout_the_commit_is_null_with_no_error(tmp_path, monkeypatch):
    scripts = tmp_path / "plain" / "scripts"
    shutil.copytree(SKILL / "scripts", scripts)
    monkeypatch.setattr(_probe, "PROBE", scripts / "probe.sh")
    h = _probe.Host(tmp_path).knob("class production\nposture automatic\n")
    skill = h.run()["probe"]["skill"]
    assert skill == {
        "commit": None,
        "dirty": None,
        "source": None,
        "bulk_commit": None,
        "notice": None,
    }
    assert "git" not in h.result.stderr
    assert not [c for c in h.calls("timeout") if "git" in c[1]]


# --- dirty: bounded, scoped, and writing nothing --------------------------------------


def test_dirty_reads_tracked_files_under_the_skill_alone(tmp_path, monkeypatch):
    top = tmp_path / "v"
    scripts = _repo(top)
    monkeypatch.setattr(_probe, "PROBE", scripts / "probe.sh")
    h = _probe.Host(tmp_path).knob("class production\nposture automatic\n")
    h.on("git", "*", script=REAL_GIT)
    index = (top / ".git" / "index").read_bytes()
    assert h.run()["probe"]["skill"] == {
        "commit": _git(top, "rev-parse", "HEAD"),
        "dirty": False,
        "source": "git",
        "bulk_commit": None,
        "notice": None,
    }
    # Outside the skill's directory, and an untracked file inside it: clean.
    (top / "README.md").write_text("changed\n")
    (scripts / "untracked.sh").write_text("#!/bin/sh\n")
    assert h.run()["probe"]["skill"]["dirty"] is False
    with (scripts / "_knob-lib.sh").open("a") as f:
        f.write("# a host-local edit\n")
    assert h.run()["probe"]["skill"]["dirty"] is True
    # Bounded, and through git's no-lock read: the index isn't rewritten.
    [call] = {a for _, a, _ in h.calls("timeout") if " git " in f" {a} "}
    assert "--no-optional-locks" in call
    assert "status --porcelain --untracked-files=no" in call
    assert (top / ".git" / "index").read_bytes() == index


def test_a_git_that_times_out_leaves_dirty_unread(tmp_path, monkeypatch):
    top = tmp_path / "v"
    scripts = _repo(top)
    monkeypatch.setattr(_probe, "PROBE", scripts / "probe.sh")
    h = _probe.Host(tmp_path).knob("class production\nposture automatic\n")
    h.on("timeout", "*git*", "", rc=124)
    skill = h.run()["probe"]["skill"]
    assert skill["commit"] == _git(top, "rev-parse", "HEAD")
    assert skill["dirty"] is None


def test_help_names_probe_skill():
    r = subprocess.run(
        ["bash", str(SKILL / "scripts" / "probe.sh"), "--help"],
        capture_output=True,
        text=True,
        env=clean_env(),
    )
    assert "probe.skill" in r.stdout


# --- each step's record --------------------------------------------------------------


def _at(tmp_path: Path, commit: str = OLD) -> None:
    # The copied scripts' checkout: tmp_path/scripts is under tmp_path/.git.
    _write(tmp_path / ".git" / "HEAD", commit + "\n")


def test_a_bulk_records_its_commit_beside_steps(tmp_path):
    _at(tmp_path)
    h = _apply._ready(_apply.Host(tmp_path))
    h.on("timeout", "*git*", "", rc=128)
    out = h.run()
    assert out["verdict"]["ok"] is True
    assert h.record("skill-commits") == f"bulk {OLD} -\n"
    assert oct((h.run_dir / "skill-commits").stat().st_mode & 0o777) == "0o600"
    # steps keeps its five columns.
    [line] = h.record("steps").splitlines()
    assert len(line.split("\t")) == 5


def test_a_record_that_can_t_be_written_says_so_and_fails_nothing(tmp_path):
    _at(tmp_path)
    h = _apply._ready(_apply.Host(tmp_path))
    h.run_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    h.run_dir.chmod(0o700)
    (h.run_dir / "skill-commits").mkdir()
    out = h.run()
    assert out["verdict"]["ok"] is True
    assert any("skill-commits couldn't be written" in n for n in out["next"])


def test_apply_help_names_skill_commits():
    r = subprocess.run(
        ["bash", str(SKILL / "scripts" / "apply.sh"), "--help"],
        capture_output=True,
        text=True,
        env=clean_env(),
    )
    assert "skill-commits" in r.stdout


def test_the_reboot_chain_records_its_commit(tmp_path):
    _at(tmp_path, NEW)
    h = _reboot._ready(_reboot.Host(tmp_path))
    h.on("timeout", "*git*", "", rc=128)
    h.reboot()
    assert h.record("skill-commits").endswith(f"reboot-chain {NEW} -\n")


def test_the_recovery_point_records_its_commit(tmp_path):
    _at(tmp_path)
    h = _recovery._postgres(_recovery._ready(_recovery.Host(tmp_path)))
    h.on("timeout", "*git*", "", rc=128)
    h.recover()
    assert h.record("skill-commits") == f"recovery-point {OLD} -\n"


# --- shipped by git archive (#821) ----------------------------------------------
# A host with no checkout gets the scripts by `git archive`, which leaves no .git
# to read. `export-subst` writes the commit into scripts/SKILL_COMMIT there.

PLACEHOLDER = "$Format:%H$\n"


def _exported(tmp_path: Path, treeish: str = "HEAD", path: str = "skills") -> Path:
    """The scripts out of `git archive`, from a repo holding this one's own
    attributes: what an export of this commit would hold."""
    top = tmp_path / "v"
    _repo(top)
    shutil.copy(SKILL.parents[1] / ".gitattributes", top / ".gitattributes")
    _commit_all(top, "attributes")
    out = tmp_path / "out"
    out.mkdir()
    tar = tmp_path / "x.tar"
    _git(top, "archive", "-o", str(tar), treeish, *([path] if path else []))
    subprocess.run(["tar", "-xf", str(tar), "-C", str(out)], check=True, timeout=20)
    return next(out.rglob("probe.sh")).parent


def _probe_at(scripts: Path, tmp_path: Path, monkeypatch) -> _probe.Host:
    monkeypatch.setattr(_probe, "PROBE", scripts / "probe.sh")
    return _probe.Host(tmp_path).knob("class production\nposture automatic\n")


def test_the_file_is_a_placeholder_git_archive_fills_in():
    assert (SKILL / "scripts" / "SKILL_COMMIT").read_text() == PLACEHOLDER
    attrs = (SKILL.parents[1] / ".gitattributes").read_text().splitlines()
    assert "skills/patching-hosts/scripts/SKILL_COMMIT export-subst" in attrs


def test_an_archive_names_its_commit_and_no_dirt(tmp_path, monkeypatch):
    scripts = _exported(tmp_path)
    h = _probe_at(scripts, tmp_path, monkeypatch)
    facts = tmp_path / "facts"
    skill = h.run("--report-facts", str(facts))["probe"]["skill"]
    commit = _git(tmp_path / "v", "rev-parse", "HEAD")
    assert skill["commit"] == commit
    assert skill["source"] == "archive"
    # Nothing to compare the files with, so neither clean nor dirty.
    assert skill["dirty"] is None
    # The report's facts carry both, and never the source (D4 on #819).
    lines = facts.read_text().splitlines()
    assert f"skill_commit={commit}" in lines
    assert "skill_dirty=" in lines
    assert not [x for x in lines if "source" in x or "archive" in x]


def test_an_archive_unpacked_in_another_checkout_is_still_its_own(tmp_path):
    scripts = _exported(tmp_path)
    commit = _git(tmp_path / "v", "rev-parse", "HEAD")
    _write(tmp_path / "out" / ".git" / "HEAD", OLD + "\n")
    assert _commit(scripts).stdout == commit


def test_an_archive_of_a_bare_tree_names_no_commit(tmp_path):
    scripts = _exported(tmp_path, "HEAD:skills", "")
    assert (scripts / "SKILL_COMMIT").read_text() == PLACEHOLDER
    r = _commit(scripts)
    assert (r.returncode, r.stdout, r.stderr) == (0, "", "")


@pytest.mark.parametrize("text", ["", PLACEHOLDER, "x" * 40 + "\n", OLD[:12] + "\n"])
def test_a_checkout_s_own_files_answer_where_the_file_doesn_t(tmp_path, text):
    _write(tmp_path / "v" / ".git" / "HEAD", NEW + "\n")
    scripts = _scripts_under(tmp_path / "v")
    _write(scripts / "SKILL_COMMIT", text)
    assert _commit(scripts).stdout == NEW


def test_an_archive_s_notice_asks_for_a_checkout(tmp_path, monkeypatch):
    h = _probe_at(_exported(tmp_path), tmp_path, monkeypatch)
    _run_with(h, f"bulk {OLD} -\n")
    n = _after(h)["probe"]["skill"]["notice"]
    commit = _git(tmp_path / "v", "rev-parse", "HEAD")
    assert f"git log {OLD[:12]}..{commit[:12]} -- skills/patching-hosts" in n
    assert "in a checkout of the skill's repo" in n
    assert "git -C" not in n


def test_a_step_from_an_archive_records_its_commit(tmp_path):
    host = _apply._ready(_apply.Host(tmp_path))
    _write(host.scripts / "SKILL_COMMIT", NEW + "\n")
    host.run()
    assert host.record("skill-commits") == f"bulk {NEW} -\n"
