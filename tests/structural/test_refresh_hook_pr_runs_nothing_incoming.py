"""#722 — in `pr` mode the refresh hook runs nothing from the incoming range before review.

`pr` mode exists so the pin doesn't move until someone has read the range. Two
calls ran the incoming range anyway, at SessionStart, while the bumped tree
was checked out in the primary checkout:

- call site 2 of `_install_doctor`, the bump's own `install-doctor.sh`, which
  is how the proposed PR carried a refreshed `.skills/doctor.sh`;
- `_pr_refresh`'s step 1a, `_check_renders`, which ran the bump's
  `install-cadence.sh --check` (#647).

The brief's audit found a third, on a failure path: a restore git refuses
leaves the bump's tree checked out, `_restore_content` then reinstalled the
doctor from it, and the run still proposed, pushing through the consumer's
pre-push hooks over it.

Now, in `pr` mode:
- the bump's `doctor.sh` rides the PR as data (`_pr_doctor_source`,
  `_pr_doctor_entry`), with `install-doctor.sh`'s refusals and `git add`'s
  ignore rule;
- the PR body says when the bump changes the renderer, read from objects;
- the renderer's `--check` runs on reviewed code: the first refresh after
  main records new pointers, once per set (`.git/skills-update.renders`);
- a refused restore reinstalls nothing and proposes nothing — until #727,
  after which a pr run never checks its bump out at all, and a refused
  checkout leaves reviewed content where it was
  (test_refresh_hook_pr_fetch_only.py).

`direct` mode runs both as before.

The rig is tests/utils/refresh_hook_consumer.py's, with curating-context
vendored beside managing-skills. The incoming commit's `install-doctor.sh`
and renderer each write a marker file when run.
"""

from __future__ import annotations

import subprocess
import time
from pathlib import Path

import pytest

from tests.structural.test_refresh_hook_pr_mode import (
    MARKER,
    PR_BRANCH,
    _branch_gitlink,
    _calls,
    _commit_knob,
    _creates,
    _gh,
    _new_day,
    _origin,
)
from tests.utils.refresh_hook_consumer import (
    DOCTOR_PATH,
    INSTALLER,
    MS_SCRIPTS,
    VENDOR,
    _vendor_commit,
    build,
    clean_env,
    content,
    git,
    gitlink,
    log_text,
    origin_gitlink,
    run_hook,
    spend_todays_lock,
)

CC_SCRIPTS = "skills/curating-context/scripts"
RENDERER = f"{CC_SCRIPTS}/install-cadence.sh"
WF = ".github/workflows/context-cadence.yml"

# The reviewed renderer at the recorded pointer: reports the workflow current.
OLD_RENDERER = "#!/usr/bin/env bash\necho 're-render:   not needed'\nexit 0\n"


def _incoming_renderer(markers: Path) -> str:
    return (
        "#!/usr/bin/env bash\n"
        f': > "{markers}/renderer-ran"\n'
        "echo 're-render:   behind'\n"
        "exit 0\n"
    )


def _incoming_installer(markers: Path) -> str:
    lines = INSTALLER.read_text().split("\n", 1)
    return f'{lines[0]}\necho x >> "{markers}/installer-ran"\n{lines[1]}'


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(0o755)


def _consumer(tmp_path: Path, *, renderer_moves: bool = True):
    """The consumer at a reviewed pointer carrying the benign renderer, the
    workflow installed, and upstream one commit ahead: an incoming range whose
    installer and renderer write markers, and whose doctor.sh is new."""
    c = build(tmp_path)
    c.markers = tmp_path / "markers"
    c.markers.mkdir()
    _write(c.up / RENDERER, OLD_RENDERER)
    git(c.up, "add", "-A")
    git(c.up, "commit", "-qm", "vendor: curating-context")
    reviewed = git(c.up, "rev-parse", "HEAD").stdout.strip()
    sub = c.path / VENDOR
    git(sub, "fetch", "-q", "origin")
    git(sub, "checkout", "-q", reviewed)
    (c.path / "skills").mkdir(exist_ok=True)
    (c.path / "skills" / "curating-context").symlink_to(
        Path("..") / VENDOR / "skills" / "curating-context"
    )
    (c.path / WF).parent.mkdir(parents=True, exist_ok=True)
    (c.path / WF).write_text("name: context-cadence\n")
    # The doctor the reviewed pointer ships, committed with it.
    _write(c.path / DOCTOR_PATH, c.v2)
    git(c.path, "add", "-A")
    git(c.path, "commit", "-qm", "vendor curating-context; install the cadence")
    git(c.path, "push", "-q", "origin", "main")
    c.reviewed = reviewed
    c.reviewed_doctor = c.v2

    _write(c.up / MS_SCRIPTS / "install-doctor.sh", _incoming_installer(c.markers))
    c.incoming_doctor = c.v2 + "# fixture: the incoming doctor\n"
    _write(c.up / MS_SCRIPTS / "doctor.sh", c.incoming_doctor)
    if renderer_moves:
        _write(c.up / RENDERER, _incoming_renderer(c.markers))
    git(c.up, "add", "-A")
    git(c.up, "commit", "-qm", "vendor: an incoming range")
    c.incoming = git(c.up, "rev-parse", "HEAD").stdout.strip()
    return c


def _ran(c) -> list[str]:
    return sorted(p.name for p in c.markers.iterdir())


def _pr_doctor(c) -> tuple[str, str]:
    """(mode, text) of the doctor on the PR's branch; ("", "") when absent."""
    entry = git(c.origin, "ls-tree", PR_BRANCH, "--", DOCTOR_PATH).stdout.split()
    if not entry:
        return "", ""
    return entry[0], git(c.origin, "cat-file", "blob", entry[2]).stdout


def _head_doctor(c) -> tuple[str, str]:
    entry = git(c.path, "ls-tree", "HEAD", "--", DOCTOR_PATH).stdout.split()
    if not entry:
        return "", ""
    return entry[0], git(c.path, "cat-file", "blob", entry[2]).stdout


@pytest.fixture
def pr(tmp_path):
    c = _consumer(tmp_path)
    _commit_knob(c, "pr\n")
    c.gh = _gh(c)
    return c


# --- the issue's two calls, and the brief's red test ------------------------


class TestPrModeRunsNothingFromTheRange:
    def test_no_marker_exists_when_the_pr_is_proposed(self, pr):
        c = pr
        r = run_hook(c)
        assert r.returncode == 0, r.stderr
        assert len(_creates(c.gh)) == 1, _calls(c.gh)
        assert _branch_gitlink(c) == c.incoming
        assert _ran(c) == [], (
            f"a pr run ran {_ran(c)} from the incoming range before review:\n"
            f"{log_text(c)}"
        )
        # The content is back on main's pointer, the doctor never left it.
        assert content(c) == gitlink(c) == c.reviewed
        assert (c.path / DOCTOR_PATH).read_text() == c.reviewed_doctor

    def test_the_pr_carries_the_bumps_doctor_as_data(self, pr):
        c = pr
        run_hook(c)
        assert _pr_doctor(c) == ("100755", c.incoming_doctor)
        assert "carried as data" in log_text(c), log_text(c)
        subject = git(c.origin, "log", "-1", "--format=%s", PR_BRANCH).stdout.strip()
        assert (
            subject == "chore: update skills submodules and refresh .skills/doctor.sh"
        )

    def test_the_pr_body_says_the_renderer_changed_without_running_it(self, pr):
        c = pr
        r = run_hook(c)
        # The body is multi-line, and the fake gh logs `$*` as it comes.
        create = "\n".join(_calls(c.gh)).split("pr create", 1)[1]
        assert WF in create and RENDERER in create, create
        after = create.split(WF, 1)[1].lower()
        assert "after this merges" in after and "--check" in after, create
        assert "has not run" in create, create
        # Said once on stderr too, from the run that opened the PR.
        assert r.stderr.count(RENDERER) == 1, r.stderr

    def test_a_bump_that_leaves_the_renderer_alone_adds_no_note(self, tmp_path):
        c = _consumer(tmp_path, renderer_moves=False)
        _commit_knob(c, "pr\n")
        c.gh = _gh(c)
        r = run_hook(c)
        assert r.returncode == 0, r.stderr
        assert len(_creates(c.gh)) == 1, _calls(c.gh)
        assert RENDERER not in "\n".join(_calls(c.gh))
        assert RENDERER not in r.stderr, r.stderr
        assert _ran(c) == []


class TestTheCheckRunsOnTheMergedTree:
    """The brief: show which session runs `--check` once the pin moves on
    main. `git pull` leaves the vendored content where it was; the first
    refresh after it restores the content onto the merged pointers, and runs
    the now-reviewed renderer there, once."""

    def _merge_and_pull(self, c) -> None:
        tip = _origin(c, PR_BRANCH)
        git(c.origin, "update-ref", "refs/heads/main", tip)
        git(
            c.path,
            "pull",
            "-q",
            "--ff-only",
            "--no-recurse-submodules",
            "origin",
            "main",
        )
        assert gitlink(c) == c.incoming
        assert content(c) == c.reviewed, "fixture: the pull moved the content"

    def test_the_first_refresh_after_the_pull_checks_once(self, pr):
        c = pr
        first = run_hook(c)
        assert first.returncode == 0 and _ran(c) == [], first.stderr

        self._merge_and_pull(c)
        _new_day(c)
        second = run_hook(c)

        assert second.returncode == 0, second.stderr
        assert content(c) == gitlink(c) == c.incoming
        assert "renderer-ran" in _ran(c), (
            "the merged renderer's --check did not run:\n" + log_text(c)
        )
        assert WF in second.stderr and "behind" in second.stderr, second.stderr
        assert f"bash {RENDERER} --check names" in second.stderr, second.stderr
        # Reported, never re-rendered.
        assert (c.path / WF).read_text() == "name: context-cadence\n"

        (c.markers / "renderer-ran").unlink()
        _new_day(c)
        third = run_hook(c)
        assert third.returncode == 0, third.stderr
        assert "renderer-ran" not in _ran(c), "the same pointers were checked twice"
        assert WF not in third.stderr, third.stderr

    def test_a_bump_staged_by_hand_is_not_checked(self, pr):
        """The index holds a pointer HEAD doesn't: someone's own `git add`,
        which nobody has reviewed. The restore keeps it, and the check
        waits."""
        c = pr
        sub = c.path / VENDOR
        git(sub, "fetch", "-q", "origin")
        git(sub, "checkout", "-q", c.incoming)
        git(c.path, "add", VENDOR)
        r = run_hook(c)
        assert r.returncode == 0, r.stderr
        assert "renderer-ran" not in _ran(c), log_text(c)


# --- the brief's third call: a restore git refuses ---------------------------


def test_a_refused_checkout_leaves_the_content_where_it_was(pr):
    """Until #727, git refusing the restore left the bump's tree checked out,
    so that run reinstalled nothing from it and proposed nothing. A pr run
    now never checks its bump out (#727): the checkout git can refuse is the
    content onto the pointer the index records — here a merged bump, once
    main is pulled, over a local edit. The content stays where it was,
    which is reviewed; nothing from any range runs; the newer bump is still
    proposed."""
    c = pr
    assert run_hook(c).returncode == 0
    TestTheCheckRunsOnTheMergedTree()._merge_and_pull(c)
    with (c.path / VENDOR / MS_SCRIPTS / "doctor.sh").open("a") as f:
        f.write("# a local edit\n")
    newer = _vendor_commit(c.up, c.v2 + "# fixture: newer\n", "vendor: newer")
    _new_day(c)

    r = run_hook(c)

    assert r.returncode == 0, r.stderr
    assert content(c) == c.reviewed, "fixture: the checkout was not refused"
    assert "not on the pointer the index records" in r.stderr, r.stderr
    assert "never checks its bump out" in r.stderr, r.stderr
    assert _ran(c) == [], f"ran {_ran(c)}:\n{log_text(c)}"
    assert _branch_gitlink(c) == newer, _calls(c.gh) + [log_text(c)]
    log = log_text(c)
    assert "doctor not reinstalled after a pr-mode refresh" in log, log


# --- direct mode: both run as today ------------------------------------------


def test_direct_mode_runs_both_as_before(tmp_path):
    c = _consumer(tmp_path)
    r = run_hook(c)
    assert r.returncode == 0, r.stderr
    assert gitlink(c) == origin_gitlink(c) == c.incoming
    assert _ran(c) == ["installer-ran", "renderer-ran"], log_text(c)
    assert (c.path / DOCTOR_PATH).read_text() == c.incoming_doctor
    assert WF in r.stderr and "behind" in r.stderr, r.stderr
    assert "carried as data" not in log_text(c)


# --- the doctor as data, against install-doctor.sh ---------------------------


def _installer_verdict(tmp_path: Path, place) -> int:
    """install-doctor.sh's exit for a destination `place` sets up, run from
    a vendored copy beside the incoming doctor: 0 installs, 1 refuses."""
    repo = tmp_path / "parity"
    git(tmp_path, "init", "-q", "-b", "main", str(repo))
    vendor = repo / "vendor"
    vendor.mkdir()
    _write(vendor / "install-doctor.sh", INSTALLER.read_text())
    _write(vendor / "doctor.sh", "#!/usr/bin/env bash\n# managing-skills-doctor: x\n")
    place(repo)
    return subprocess.run(
        ["bash", str(vendor / "install-doctor.sh"), "--quiet"],
        cwd=repo,
        env=clean_env(),
        capture_output=True,
        text=True,
    ).returncode


def _non_doctor(repo: Path) -> None:
    _write(repo / DOCTOR_PATH, "#!/bin/sh\necho mine\n")


def _linked_doctor(repo: Path) -> None:
    (repo / "elsewhere.sh").write_text(
        "#!/usr/bin/env bash\n# managing-skills-doctor: old\n"
    )
    (repo / ".skills").mkdir(exist_ok=True)
    (repo / DOCTOR_PATH).symlink_to(Path("..") / "elsewhere.sh")


@pytest.mark.parametrize(
    ("place", "installs"),
    [(_non_doctor, False), (_linked_doctor, True)],
    ids=["a-non-doctor-is-refused", "a-linked-doctor-is-replaced"],
)
def test_the_pr_doctor_follows_install_doctors_verdict(tmp_path, place, installs):
    assert (_installer_verdict(tmp_path, place) == 0) is installs, (
        "fixture: install-doctor.sh's verdict changed"
    )
    c = _consumer(tmp_path)
    (c.path / DOCTOR_PATH).unlink()
    place(c.path)
    git(c.path, "add", "-A")
    git(c.path, "commit", "-qm", "the doctor's destination")
    git(c.path, "push", "-q", "origin", "main")
    _commit_knob(c, "pr\n")
    c.gh = _gh(c)

    r = run_hook(c)

    assert r.returncode == 0, r.stderr
    assert len(_creates(c.gh)) == 1, _calls(c.gh)
    if installs:
        assert _pr_doctor(c) == ("100755", c.incoming_doctor)
    else:
        assert _pr_doctor(c) == _head_doctor(c), "the PR replaced a non-doctor"
    assert _ran(c) == []


def test_an_ignored_untracked_doctor_is_not_staged(tmp_path):
    """A consumer that gitignores `.skills/`: `git add` refuses the doctor,
    so the PR carried none before, and carries none now."""
    c = _consumer(tmp_path)
    git(c.path, "rm", "-q", "--cached", DOCTOR_PATH)
    (c.path / ".gitignore").write_text(".skills/\n")
    git(c.path, "add", ".gitignore")
    git(c.path, "commit", "-qm", "ignore .skills/")
    git(c.path, "push", "-q", "origin", "main")
    c.gh = _gh(c)
    # The knob, read from the primary's file, untracked like the rest.
    (c.path / ".skills" / "merge_mode").write_text("pr\n")

    r = run_hook(c)

    assert r.returncode == 0, r.stderr
    assert len(_creates(c.gh)) == 1, _calls(c.gh) + [log_text(c)]
    assert _pr_doctor(c) == ("", "")
    assert _branch_gitlink(c) == c.incoming


def test_core_filemode_false_keeps_the_tracked_mode(tmp_path):
    """`git add` keeps an index entry's mode where core.fileMode is false."""
    c = _consumer(tmp_path)
    git(c.path, "config", "core.fileMode", "false")
    git(c.path, "update-index", "--chmod=-x", DOCTOR_PATH)
    git(c.path, "commit", "-qm", "the doctor, 100644")
    git(c.path, "push", "-q", "origin", "main")
    _commit_knob(c, "pr\n")
    c.gh = _gh(c)

    run_hook(c)

    assert _pr_doctor(c) == ("100644", c.incoming_doctor)


def test_a_linked_doctor_in_the_range_is_not_carried(tmp_path):
    """Stricter than install-doctor.sh's `cp`: an incoming doctor.sh that is
    a link could name any file on the host, which would ride the PR to the
    remote."""
    c = _consumer(tmp_path)
    secret = tmp_path / "secret"
    secret.write_text("# managing-skills-doctor: not really\nTOKEN=hunter2\n")
    target = c.up / MS_SCRIPTS / "doctor.sh"
    target.unlink()
    target.symlink_to(secret)
    git(c.up, "add", "-A")
    git(c.up, "commit", "-qm", "vendor: a linked doctor")
    _commit_knob(c, "pr\n")
    c.gh = _gh(c)

    r = run_hook(c)

    assert r.returncode == 0, r.stderr
    mode, text = _pr_doctor(c)
    assert "hunter2" not in text
    assert (mode, text) == _head_doctor(c), "the PR changed the doctor"
    assert _ran(c) == []


# --- the review's findings (CR 3014, 3015, 3017, 3018) -----------------------


def _installs(c) -> int:
    """How many times the incoming installer ran."""
    f = c.markers / "installer-ran"
    return len(f.read_text().split()) if f.exists() else 0


@pytest.mark.parametrize("how", ["mode-100644", "a-link-to-the-vendored-doctor"])
def test_a_current_doctor_is_left_as_git_add_finds_it(tmp_path, how):
    """CR 3014: install-doctor.sh's no-op. The bump ships the doctor the
    checkout already has, so the install leaves the file, its mode and a
    link to it alone; the PR must not turn either into a 100755 file."""
    c = build(tmp_path)
    # Upstream moves, its doctor back to the one the recorded pointer ships.
    tip = _vendor_commit(c.up, c.v1, "vendor: the doctor as before")
    dest = c.path / DOCTOR_PATH
    dest.unlink()
    if how == "mode-100644":
        dest.write_text(c.v1)
        dest.chmod(0o644)
    else:
        dest.symlink_to(Path("..") / VENDOR / MS_SCRIPTS / "doctor.sh")
    git(c.path, "add", "-A")
    git(c.path, "commit", "-qm", "the doctor, as this consumer keeps it")
    git(c.path, "push", "-q", "origin", "main")
    _commit_knob(c, "pr\n")
    c.gh = _gh(c)
    head = _head_doctor(c)

    r = run_hook(c)

    assert r.returncode == 0, r.stderr
    assert _branch_gitlink(c) == tip, _calls(c.gh)
    assert _pr_doctor(c)[0] == head[0], "the PR changed a current doctor's mode"
    subject = git(c.origin, "log", "-1", "--format=%s", PR_BRANCH).stdout.strip()
    assert subject == "chore: update skills submodules", subject


def test_filemode_false_gives_an_untracked_doctor_100644(tmp_path):
    """CR 3015: with core.fileMode false, `git add` gives a new file 100644."""
    c = build(tmp_path, doctor_tracked=False)
    git(c.path, "config", "core.fileMode", "false")
    _commit_knob(c, "pr\n")
    c.gh = _gh(c)

    run_hook(c)

    assert _pr_doctor(c) == ("100644", c.v2)


def _old_pr_marker(c) -> None:
    """What a pr run of a hook from before #727 left when killed after its
    in-place update: the bump's tree checked out, and a `mode pr` marker
    with no `mode fetch`, from an owner that is gone. No run of this hook
    leaves it; an upgrade can find it."""
    sub = c.path / VENDOR
    git(sub, "fetch", "-q", "origin")
    git(sub, "checkout", "-q", c.incoming)
    proc = subprocess.Popen(["true"])
    proc.wait()
    (c.path / MARKER).write_text(
        f"pid {proc.pid} {int(time.time())}\nmode pr\n{VENDOR}\n{DOCTOR_PATH}\n"
    )


def test_a_pr_markers_heal_after_the_knob_changed_reinstalls_nothing(tmp_path):
    """CR 3017: a pr run killed after its update, under a hook from before
    #727, left the bump's tree. The knob is direct by the next session, and
    a local edit makes the heal's restore refuse: the tree on disk is still
    the bump's, so the heal must not reinstall from it. (Call site 1 already
    ran it once, ahead of the heal: the limit pr-mode.md records for that
    marker.)"""
    c = _consumer(tmp_path)
    _commit_knob(c, "pr\n")
    c.gh = _gh(c)
    _old_pr_marker(c)
    assert content(c) == c.incoming and _installs(c) == 0
    _commit_knob(c, "direct\n")
    with (c.path / VENDOR / MS_SCRIPTS / "doctor.sh").open("a") as f:
        f.write("# a local edit\n")
    spend_todays_lock(c)

    r = run_hook(c)

    assert r.returncode == 0, r.stderr
    log = log_text(c)
    assert "could not restore" in log, log
    assert _installs(c) == 1, f"the heal ran the bump's installer again:\n{log}"
    assert "doctor not reinstalled after a killed refresh" in log, log


def test_a_doctor_reached_through_a_link_out_of_its_submodule_is_not_carried(
    tmp_path,
):
    """CR 3017: the containment check. The bump's `skills` is a link out of
    the submodule, to a tree whose doctor.sh holds a secret."""
    c = _consumer(tmp_path)
    outside = tmp_path / "outside" / "skills" / "managing-skills" / "scripts"
    _write(outside / "install-doctor.sh", INSTALLER.read_text())
    _write(
        outside / "doctor.sh",
        "#!/usr/bin/env bash\n# managing-skills-doctor: x\nTOKEN=hunter2\n",
    )
    git(c.up, "rm", "-rq", "skills")
    (c.up / "skills").symlink_to(tmp_path / "outside" / "skills")
    git(c.up, "add", "-A")
    git(c.up, "commit", "-qm", "vendor: skills, linked out")
    _commit_knob(c, "pr\n")
    c.gh = _gh(c)

    r = run_hook(c)

    assert r.returncode == 0, r.stderr
    mode, text = _pr_doctor(c)
    assert "hunter2" not in text
    assert (mode, text) == _head_doctor(c)
    # Read from the bump's objects (#727), where `skills` is a link.
    assert "skills is a link at" in log_text(c), log_text(c)


def test_a_failed_update_after_the_pull_still_checks(pr):
    """CR 3018: the merged bump is pulled, and the next refresh's update
    fails (the vendored remote is gone). Its restore still puts the content
    on the merged pointers, and the check runs there."""
    c = pr
    assert run_hook(c).returncode == 0
    TestTheCheckRunsOnTheMergedTree()._merge_and_pull(c)
    git(c.path / VENDOR, "remote", "set-url", "origin", str(tmp_gone(c)))
    _new_day(c)

    r = run_hook(c)

    assert r.returncode == 0, r.stderr
    assert "skills update failed" in r.stderr, r.stderr
    assert content(c) == gitlink(c) == c.incoming
    assert "renderer-ran" in _ran(c), log_text(c)
    assert WF in r.stderr and "behind" in r.stderr, r.stderr


def tmp_gone(c) -> Path:
    return c.path.parent / "gone-upstream.git"
