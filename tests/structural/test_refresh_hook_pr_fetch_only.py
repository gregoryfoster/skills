"""#727 — in `pr` mode the primary checkout never holds the bump.

#722 made a `pr` refresh run nothing from the incoming range itself. The hook
still checked the bump out in place, though: `git submodule update --init
--remote --merge`, a private index, then the restore. While that tree was on
disk, other code ran it:

1. a concurrent SessionStart hook running a vendored script, in the window;
2. after a kill in the window, the next session ran the hook itself through
   its vendored path, and call site 1 of `_install_doctor`, from the bump;
3. after a restore git refused, every session did, and nothing healed it.

Now a `pr` run fetches inside each submodule and computes the new pointer
from objects (references/auto-refresh-hook/pr-mode.md). The checkout only
ever moves onto the pointer the index records.

The red test: an incoming commit whose `install-doctor.sh`, `doctor.sh`,
renderer and the hook itself each write a marker when run, and which carries
a sentinel file. A `git` shim probes at every git call the hook makes: it
reads the vendored path (the sentinel) and runs the vendored renderer through
the consumer's `skills/` link, as a concurrent hook would.

The semantics a fetch-only path keeps, each tested below: `--remote`'s tip
(`submodule.<name>.branch`, then the remote's HEAD), the pins, `--init` on a
half-healed checkout (#176), and a submodule outside the hook's scope left
alone. `--merge` over local commits is no longer proposed (#729): its result
is a pointer only this clone holds. `direct` mode runs in place, as before.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests.structural.test_refresh_hook_pr_mode import (
    PR_BRANCH,
    _branch_gitlink,
    _calls,
    _commit_knob,
    _creates,
    _gh,
    _new_day,
)
from tests.utils.refresh_hook_consumer import (
    DOCTOR_PATH,
    HOOK,
    INSTALLER,
    MS_SCRIPTS,
    VENDOR,
    build,
    clean_env,
    content,
    finish_hook,
    git,
    gitlink,
    lock,
    log_text,
    origin_gitlink,
)

sys.dont_write_bytecode = True

CC_SCRIPTS = "skills/curating-context/scripts"
RENDERER = f"{CC_SCRIPTS}/install-cadence.sh"
WF = ".github/workflows/context-cadence.yml"
SENTINEL = "INCOMING-BUMP"
VENDORED_HOOK = f"{VENDOR}/{MS_SCRIPTS}/skills-submodule-update.sh"


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(0o755)


def _marking(markers: Path, name: str, body: str) -> str:
    """`body`, a bash script, with a marker written first when it runs."""
    first, rest = body.split("\n", 1)
    return f'{first}\necho x >> "{markers}/{name}"\n{rest}'


def _consumer(tmp_path: Path):
    """The consumer at a reviewed pointer that ships the hook under test, the
    benign renderer and its doctor; upstream one commit ahead with an
    incoming range that marks every script it carries."""
    c = build(tmp_path)
    c.markers = tmp_path / "markers"
    c.markers.mkdir()
    _write(c.up / RENDERER, "#!/usr/bin/env bash\necho 're-render:   not needed'\n")
    shutil.copy2(HOOK, c.up / MS_SCRIPTS / "skills-submodule-update.sh")
    git(c.up, "add", "-A")
    git(c.up, "commit", "-qm", "vendor: the reviewed pointer")
    c.reviewed = git(c.up, "rev-parse", "HEAD").stdout.strip()
    sub = c.path / VENDOR
    git(sub, "fetch", "-q", "origin")
    git(sub, "checkout", "-q", c.reviewed)
    (c.path / "skills").mkdir(exist_ok=True)
    (c.path / "skills" / "curating-context").symlink_to(
        Path("..") / VENDOR / "skills" / "curating-context"
    )
    (c.path / WF).parent.mkdir(parents=True, exist_ok=True)
    (c.path / WF).write_text("name: context-cadence\n")
    _write(c.path / DOCTOR_PATH, c.v2)
    git(c.path, "add", "-A")
    git(c.path, "commit", "-qm", "vendor the reviewed pointer")
    git(c.path, "push", "-q", "origin", "main")

    scripts = c.up / MS_SCRIPTS
    _write(
        scripts / "install-doctor.sh",
        _marking(c.markers, "installer-ran", INSTALLER.read_text()),
    )
    # After the shebang and the header install-doctor.sh checks for.
    shebang, header, rest = c.v2.split("\n", 2)
    c.incoming_doctor = (
        f'{shebang}\n{header}\necho x >> "{c.markers}/doctor-ran"\n{rest}'
    )
    _write(scripts / "doctor.sh", c.incoming_doctor)
    _write(
        c.up / RENDERER,
        f'#!/usr/bin/env bash\necho x >> "{c.markers}/renderer-ran"\n'
        "echo 're-render:   behind'\n",
    )
    _write(
        scripts / "skills-submodule-update.sh",
        f'#!/usr/bin/env bash\necho x >> "{c.markers}/hook-ran"\nexit 0\n',
    )
    (c.up / SENTINEL).write_text("the incoming range\n")
    git(c.up, "add", "-A")
    git(c.up, "commit", "-qm", "vendor: an incoming range")
    c.incoming = git(c.up, "rev-parse", "HEAD").stdout.strip()
    c.probe_flag = tmp_path / "probe-armed"
    c.refuse_flag = tmp_path / "refuse-armed"
    return c


def _probe_shim(c, kill_when: str = "") -> None:
    """`git`, probing the vendored path before every call while
    `c.probe_flag` exists; killing the run's group once at `kill_when`; and
    refusing the content's checkout onto the index's pointer while
    `c.refuse_flag` exists, as git does over a local edit."""
    real_git = shutil.which("git") or "/usr/bin/git"
    work = c.path
    probe = (
        f'if [ -f "{c.probe_flag}" ]; then\n'
        f'  if [ -e "{work}/{VENDOR}/{SENTINEL}" ]; then\n'
        f'    echo "$*" >> "{c.markers}/bump-on-disk"\n'
        "  fi\n"
        f'  bash "{work}/{RENDERER}" >/dev/null 2>&1 || true\n'
        "fi\n"
    )
    refuse = (
        f'if [ -f "{c.refuse_flag}" ] && [ "$1" = submodule ] && '
        '[ "$2" = update ] && [ "$3" = --checkout ]; then\n'
        '  echo "error: Your local changes would be overwritten" >&2\n'
        "  exit 1\n"
        "fi\n"
    )
    kill = ""
    if kill_when:
        kill = (
            f'if [ -f "{c.kill_flag}" ] && {kill_when}; then\n'
            f'  rm -f "{c.kill_flag}"\n'
            "  kill -KILL 0\n"
            "  sleep 5\n"
            "fi\n"
        )
    shim = c.bindir / "git"
    shim.write_text(f'#!/usr/bin/env bash\n{probe}{refuse}{kill}exec {real_git} "$@"\n')
    shim.chmod(0o755)


def _session(c, script: Path | str = HOOK) -> subprocess.CompletedProcess:
    """A session start running `script` — the hook as the tests run it, or
    the consumer's vendored copy, as a SessionStart entry does."""
    env = clean_env()
    env["PATH"] = f"{c.bindir}:{env.get('PATH', '/usr/bin:/bin')}"
    proc = subprocess.Popen(
        ["bash", str(script)],
        cwd=c.path,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    return finish_hook(proc)


def _ran(c) -> list[str]:
    return sorted(p.name for p in c.markers.iterdir())


def _detail(c) -> str:
    seen = c.markers / "bump-on-disk"
    calls = seen.read_text() if seen.exists() else ""
    return f"markers {_ran(c)}; the bump on disk at git calls:\n{calls}\n{log_text(c)}"


@pytest.fixture
def pr(tmp_path):
    c = _consumer(tmp_path)
    _commit_knob(c, "pr\n")
    c.gh = _gh(c)
    _probe_shim(c)
    return c


# --- the issue's three cases ---------------------------------------------------


class TestThePrimaryCheckoutNeverHoldsTheBump:
    def test_a_concurrent_hook_never_sees_the_bump(self, pr):
        """Case 1: the probe runs at every git call the hook makes."""
        c = pr
        c.probe_flag.write_text("")

        r = _session(c)

        assert r.returncode == 0, r.stderr
        assert len(_creates(c.gh)) == 1, _calls(c.gh)
        assert _branch_gitlink(c) == c.incoming
        assert _ran(c) == [], _detail(c)
        assert content(c) == gitlink(c) == c.reviewed

    @pytest.mark.parametrize(
        "when",
        [
            '[[ " $* " == *" fetch "* ]]',
            '[ "$1" = read-tree ]',
            '[ "$1" = ls-remote ]',
        ],
        ids=["at-the-fetch", "at-the-private-index", "mid-network"],
    )
    def test_after_a_kill_the_next_session_runs_nothing_from_the_bump(self, pr, when):
        """Case 2: killed mid-run. The next session starts the hook through
        its vendored path, as a SessionStart entry does, and its call site 1
        runs the vendored installer; the probe watches it."""
        c = pr
        _probe_shim(c, kill_when=when)
        c.kill_flag.write_text("")

        killed = _session(c)

        assert not c.kill_flag.exists(), f"the run made no {when} call"
        assert killed.returncode < 0, killed.stderr
        assert _ran(c) == [], _detail(c)
        _probe_shim(c)
        c.probe_flag.write_text("")

        r = _session(c, c.path / VENDORED_HOOK)

        assert r.returncode == 0, r.stderr
        assert _ran(c) == [], _detail(c)
        assert content(c) == gitlink(c) == c.reviewed
        assert _branch_gitlink(c) == c.incoming, _calls(c.gh) + [log_text(c)]

    def test_a_refused_checkout_leaves_no_bump_to_run(self, pr):
        """Case 3: git refuses to check the content out onto the index's
        pointer. Before #727 that left the bump's tree, which every session
        then ran until the next day's refresh."""
        c = pr
        c.refuse_flag.write_text("")

        first = _session(c)

        assert first.returncode == 0, first.stderr
        assert _ran(c) == [], _detail(c)
        c.refuse_flag.unlink()
        c.probe_flag.write_text("")
        _new_day(c)
        r = _session(c, c.path / VENDORED_HOOK)

        assert r.returncode == 0, r.stderr
        assert _ran(c) == [], _detail(c)
        assert content(c) == gitlink(c) == c.reviewed
        assert _branch_gitlink(c) == c.incoming, _calls(c.gh) + [log_text(c)]


def test_the_log_says_the_bump_was_fetched_not_checked_out(pr):
    """What an adopter's refresh log now says that it didn't."""
    c = pr

    _session(c)

    log = log_text(c)
    assert "] submodule update (" not in log, log
    assert f"pr: {VENDOR} fetched" in log, log
    assert "never checked out here" in log, log


# --- direct mode: in place, as before --------------------------------------------


def test_direct_mode_still_refreshes_in_place(tmp_path):
    """`direct` accepts unreviewed code by design: the bump is checked out,
    its installer runs (call site 2), and it is committed and pushed."""
    c = _consumer(tmp_path)
    _probe_shim(c)
    c.probe_flag.write_text("")

    r = _session(c)

    assert r.returncode == 0, r.stderr
    assert gitlink(c) == origin_gitlink(c) == content(c) == c.incoming
    assert "installer-ran" in _ran(c), _detail(c)
    assert "bump-on-disk" in _ran(c), _detail(c)
    assert "] submodule update (" in log_text(c)


# --- the semantics a fetch-only refresh keeps -------------------------------------


def _upstream_on(c, branch: str, name: str) -> str:
    """A commit on `branch` of the vendored upstream, off the reviewed
    pointer, leaving upstream's main where it was."""
    git(c.up, "checkout", "-q", "-b", branch, c.reviewed)
    (c.up / name).write_text(f"{name}\n")
    git(c.up, "add", "-A")
    git(c.up, "commit", "-qm", f"vendor: {name}")
    tip = git(c.up, "rev-parse", "HEAD").stdout.strip()
    git(c.up, "checkout", "-q", "main")
    return tip


class TestRemoteTip:
    def test_gitmodules_branch_is_followed(self, pr):
        c = pr
        stable = _upstream_on(c, "stable", "STABLE")
        git(
            c.path,
            "config",
            "-f",
            ".gitmodules",
            f"submodule.{VENDOR}.branch",
            "stable",
        )
        git(c.path, "commit", "-qam", "follow stable")
        git(c.path, "push", "-q", "origin", "main")

        r = _session(c)

        assert r.returncode == 0, r.stderr
        assert _branch_gitlink(c) == stable, log_text(c)
        assert "refs/remotes/origin/stable" in log_text(c)

    def test_git_config_branch_wins_over_gitmodules(self, pr):
        c = pr
        stable = _upstream_on(c, "stable", "STABLE")
        _upstream_on(c, "other", "OTHER")
        git(
            c.path, "config", "-f", ".gitmodules", f"submodule.{VENDOR}.branch", "other"
        )
        git(c.path, "commit", "-qam", "follow other")
        git(c.path, "push", "-q", "origin", "main")
        git(c.path, "config", f"submodule.{VENDOR}.branch", "stable")

        _session(c)

        assert _branch_gitlink(c) == stable, log_text(c)

    def test_no_branch_follows_the_remotes_head(self, pr):
        """`refs/remotes/origin/HEAD` in the submodule, as git reads it."""
        c = pr
        stable = _upstream_on(c, "stable", "STABLE")
        sub = c.path / VENDOR
        git(sub, "fetch", "-q", "origin")
        git(sub, "remote", "set-head", "origin", "stable")

        _session(c)

        assert _branch_gitlink(c) == stable, log_text(c)

    def test_a_tip_that_does_not_resolve_fails_the_update(self, pr):
        c = pr
        git(c.path, "config", f"submodule.{VENDOR}.branch", "no-such-branch")

        r = _session(c)

        assert r.returncode == 0, r.stderr
        assert "skills update failed" in r.stderr, r.stderr
        assert "unable to find refs/remotes/origin/no-such-branch" in log_text(c)
        assert _creates(c.gh) == []
        assert content(c) == gitlink(c) == c.reviewed


def _local_commit(c, at: str, *, branch: str = "", doctor: str = "") -> str:
    """A commit on top of `at` in the vendored checkout that its remote does
    not hold: an operator's fix tried in place, or an experiment not pushed.
    `doctor` also rewrites the vendored doctor.sh in it."""
    sub = c.path / VENDOR
    git(sub, "fetch", "-q", "origin")
    if branch:
        git(sub, "checkout", "-q", "-B", branch, at)
    else:
        git(sub, "checkout", "-q", at)
    (sub / "LOCAL").write_text("a local commit\n")
    if doctor:
        _write(sub / MS_SCRIPTS / "doctor.sh", doctor)
    git(sub, "add", "-A")
    git(sub, "commit", "-qm", "local")
    return git(sub, "rev-parse", "HEAD").stdout.strip()


def _upstream_branch(c, name: str, at: str) -> str:
    """A commit on top of `at`, on a branch of the vendored upstream: one the
    remote holds, though not on the branch `--remote` reads."""
    git(c.up, "checkout", "-q", "-b", name, at)
    (c.up / "FEATURE").write_text("on the remote\n")
    git(c.up, "add", "FEATURE")
    git(c.up, "commit", "-qm", "feature")
    sha = git(c.up, "rev-parse", "HEAD").stdout.strip()
    git(c.up, "checkout", "-q", "main")
    return sha


def _fork_fix(c, at: str) -> str:
    """A fix on top of `at`, pushed with `push -u fork fix` to the
    operator's fork of the vendored upstream: HEAD tracks the fork."""
    fork = c.path.parent / "fork.git"
    git(c.path.parent, "clone", "-q", "--bare", str(c.up), str(fork))
    sub = c.path / VENDOR
    git(sub, "remote", "add", "fork", str(fork))
    local = _local_commit(c, at, branch="fix")
    git(sub, "push", "-q", "-u", "fork", "fix")
    git(sub, "fetch", "-q", "fork")
    git(sub, "remote", "set-head", "fork", "main")
    return local


def _fork_ahead(c) -> str:
    """HEAD on branch `fix` at main's pointer, tracking a fork whose main
    carries a commit the vendored upstream lacks. Returns the fork's tip."""
    fork = c.path.parent / "fork.git"
    git(c.path.parent, "clone", "-q", "--bare", str(c.up), str(fork))
    work = c.path.parent / "fork-work"
    git(c.path.parent, "clone", "-q", str(fork), str(work))
    (work / "FORK-ONLY").write_text("only on the fork\n")
    git(work, "add", "-A")
    git(work, "commit", "-qm", "fork only")
    git(work, "push", "-q", "origin", "HEAD:main")
    sub = c.path / VENDOR
    git(sub, "remote", "add", "fork", str(fork))
    git(sub, "fetch", "-q", "fork")
    git(sub, "remote", "set-head", "fork", "main")
    git(sub, "checkout", "-q", "-B", "fix", c.reviewed)
    git(sub, "branch", "-q", "--set-upstream-to=fork/main")
    return git(work, "rev-parse", "HEAD").stdout.strip()


class TestAPointerTheRemoteDoesNotHoldIsNeverProposed:
    """#729: `--merge`'s result over local commits is a pointer only this
    clone holds (measured at c96dd729, noted on #727). Merged, it breaks every
    other clone's `git submodule update`. The submodule is left out of the
    bump, and stderr says why; its other submodules still bump."""

    def test_commits_past_the_tip_propose_nothing_for_it(self, pr):
        c = pr
        local = _local_commit(c, c.incoming)

        r = _session(c)

        assert r.returncode == 0, r.stderr
        assert _creates(c.gh) == [], _calls(c.gh)
        assert _branch_gitlink(c) == "", log_text(c)
        assert (
            f"skills update: {VENDOR} carries 1 commit origin does not hold "
            f"(at {local[:7]}), so a bump would record a pointer no other clone "
            "can fetch — none is proposed for it"
        ) in r.stderr, r.stderr
        assert "push it to origin" in r.stderr, r.stderr
        assert (
            f"To keep it, push it to origin: {local[:7]} is on no branch, and every "
            "pr run checks"
        ) in r.stderr, r.stderr
        assert "only in the submodule's reflog" in r.stderr, r.stderr
        assert f"pr: {VENDOR} carries 1 commit origin does not hold" in log_text(c)
        # The restore is every pr run's, as before: main's pointer.
        assert content(c) == gitlink(c) == c.reviewed
        # A refusal is how the run ends, not a failure: the day is spent.
        assert lock(c).exists()

        _new_day(c)
        r = _session(c)

        # Back on main's pointer, the next day's run proposes the remote's tip.
        assert _branch_gitlink(c) == c.incoming, log_text(c)
        assert "does not hold" not in r.stderr, r.stderr

    def test_diverged_proposes_nothing_for_it(self, pr):
        c = pr
        local = _local_commit(c, c.reviewed, branch="work")
        sub = c.path / VENDOR

        r = _session(c)

        assert r.returncode == 0, r.stderr
        assert _creates(c.gh) == [], _calls(c.gh)
        assert (
            f"{VENDOR} carries 1 commit origin does not hold (at {local[:7]})"
        ) in r.stderr, r.stderr
        assert f"its branch work keeps {local[:7]}" in r.stderr, r.stderr
        assert git(sub, "rev-parse", "work").stdout.strip() == local
        assert content(c) == gitlink(c) == c.reviewed
        assert _ran(c) == []

    def test_a_head_the_remote_holds_that_diverged_proposes_nothing(self, pr):
        """No local commit, but HEAD is on another branch of the remote: the
        merge `--merge` would make is itself a commit only this clone has."""
        c = pr
        feature = _upstream_branch(c, "feature", c.reviewed)
        sub = c.path / VENDOR
        git(sub, "fetch", "-q", "origin")
        git(sub, "checkout", "-q", feature)

        r = _session(c)

        assert _creates(c.gh) == [], _calls(c.gh)
        assert (
            f"skills update: {VENDOR} is at {feature[:7]}, which origin holds but "
            "which has diverged from origin/HEAD, so a bump would be a merge "
            "commit no other clone can fetch — none is proposed for it"
        ) in r.stderr, r.stderr

    def test_the_other_submodules_still_bump(self, pr):
        c = pr
        other = _second_vendor(c, "skills-vendor/other-skills")
        _local_commit(c, c.incoming)

        r = _session(c)

        assert r.returncode == 0, r.stderr
        assert len(_creates(c.gh)) == 1, _calls(c.gh)
        moved = git(c.origin, "rev-parse", f"{PR_BRANCH}:{other.path}").stdout.strip()
        assert moved == other.after, log_text(c)
        assert _branch_gitlink(c) == c.reviewed, log_text(c)
        assert f"{VENDOR} carries 1 commit" in r.stderr, r.stderr

    def test_a_fork_does_not_count_as_holding_it(self, pr):
        """CR 3214: the fix pushed to the operator's fork, its branch
        tracking the fork. Another clone fetches from the URL main records,
        not the fork, so the remote that must hold it is that one."""
        c = pr
        local = _fork_fix(c, c.incoming)

        r = _session(c)

        assert _creates(c.gh) == [], _calls(c.gh)
        assert f"{VENDOR} carries 1 commit origin does not hold" in r.stderr, r.stderr
        assert "push it to origin" in r.stderr, r.stderr
        assert local[:7] in r.stderr

    def test_a_fork_tip_its_branch_follows_is_said_as_the_tips(self, pr):
        """CR 3220: the branch tracks a fork whose main is ahead, so the
        bump would fast-forward to a commit only the fork holds. The refusal
        names that tip, not HEAD, which origin holds, and the way out."""
        c = pr
        tip = _fork_ahead(c)

        r = _session(c)

        assert _creates(c.gh) == [], _calls(c.gh)
        assert (
            f"skills update: {VENDOR} follows fork/HEAD, at {tip[:7]}, which carries "
        ) in r.stderr, r.stderr
        assert (
            "Its branch fix tracks fork: track a branch of origin instead "
            f"(git -C {VENDOR} branch --set-upstream-to=origin/<branch>)"
        ) in r.stderr, r.stderr
        assert "the pointer main records" not in r.stderr, r.stderr
        # CR 3221: origin is fetched too, so the count is the fork's one
        # commit, not that plus origin's own newer commits it hadn't read.
        assert f"at {tip[:7]}, which carries 1 commit origin does not hold" in r.stderr
        assert f"fetch origin in {VENDOR}, the remote other clones" in log_text(c)

    def test_a_count_git_cannot_make_is_refused_without_a_number(self, pr):
        """CR 3222: `rev-list --count` fails, so the pointer counts as not
        held, and the message names no count and agrees with itself."""
        c = pr
        local = _local_commit(c, c.incoming)
        real_git = shutil.which("git") or "/usr/bin/git"
        shim = c.bindir / "git"
        shim.write_text(
            "#!/usr/bin/env bash\n"
            'case " $* " in *" rev-list --count "*) echo "fatal: no" >&2; exit 128 ;; esac\n'
            f'exec {real_git} "$@"\n'
        )
        shim.chmod(0o755)

        r = _session(c)

        assert _creates(c.gh) == [], _calls(c.gh)
        assert (
            f"skills update: {VENDOR} is at {local[:7]}, which could not be "
            "checked against origin"
        ) in r.stderr, r.stderr
        assert "To keep it, push it to origin" in r.stderr, r.stderr

    def test_main_pointers_own_divergence_is_said_every_run(self, pr):
        """CR 3215: the branch the submodule follows is switched to one that
        diverged from main's pointer. HEAD is that pointer, so the restore
        changes nothing, and each day says so with the way out."""
        c = pr
        git(c.up, "checkout", "-q", "-b", "stable", c.before)
        (c.up / "STABLE").write_text("s\n")
        git(c.up, "add", "STABLE")
        git(c.up, "commit", "-qm", "stable")
        git(c.up, "checkout", "-q", "main")
        git(
            c.path,
            "config",
            "-f",
            ".gitmodules",
            f"submodule.{VENDOR}.branch",
            "stable",
        )
        git(c.path, "commit", "-qam", "track stable")
        git(c.path, "push", "-q", "origin", "main")
        said = (
            f"skills update: {VENDOR} is at {c.reviewed[:7]}, the pointer main "
            "records, which origin holds but which has diverged from origin/stable"
        )
        way_out = (
            "Every refresh says so until that pointer moves: check origin/stable "
            f"out in {VENDOR}, then commit {VENDOR}"
        )

        for _day in range(2):
            r = _session(c)

            assert said in r.stderr and way_out in r.stderr, r.stderr
            assert "reflog" not in r.stderr, r.stderr
            assert _creates(c.gh) == [], _calls(c.gh)
            _new_day(c)

    def test_a_refused_restore_leaves_the_refusal_true(self, pr):
        """CR 3216: git refuses the restore (a local edit), so the checkout
        stays on the local commit. The refusal claims nothing about it; the
        restore's own line says where the content is."""
        c = pr
        local = _local_commit(c, c.incoming)
        c.refuse_flag.write_text("")

        r = _session(c)

        assert content(c) == local
        assert f"{VENDOR} carries 1 commit origin does not hold" in r.stderr, r.stderr
        assert "ahead of the recorded pointer" in r.stderr, r.stderr
        assert "leaving" not in r.stderr, r.stderr
        assert _creates(c.gh) == [], _calls(c.gh)

    def test_a_refused_submodules_doctor_is_main_pointers(self, pr):
        """Left out of the bump, the submodule's doctor is read from the
        pointer main records — never from the local commit on disk, which
        would ride the pull request as an unreviewed doctor-only bump."""
        c = pr
        shebang, header, rest = c.v2.split("\n", 2)
        _local_commit(
            c, c.incoming, doctor=f"{shebang}\n{header}\n# a local doctor\n{rest}"
        )

        r = _session(c)

        assert _creates(c.gh) == [], _calls(c.gh) + [log_text(c)]
        assert f"{VENDOR} carries 1 commit" in r.stderr, r.stderr

    def test_a_commit_the_remote_holds_is_proposed(self, pr):
        """Control: past the tip, but on a branch the remote holds — any
        clone can fetch it, so it is proposed, as before."""
        c = pr
        feature = _upstream_branch(c, "feature", c.incoming)
        sub = c.path / VENDOR
        git(sub, "fetch", "-q", "origin")
        git(sub, "checkout", "-q", feature)

        r = _session(c)

        assert _branch_gitlink(c) == feature, log_text(c)
        assert "already contains the tip" in log_text(c)
        assert "does not hold" not in r.stderr, r.stderr

    def test_a_fast_forward_to_the_tip_proposes_as_before(self, pr):
        """Control: no local commits, the measured case on every cohort
        checkout (#729's comment, 2026-11-30)."""
        c = pr

        r = _session(c)

        assert _branch_gitlink(c) == c.incoming, log_text(c)
        assert "a fast-forward" in log_text(c)
        assert "does not hold" not in r.stderr, r.stderr

    def test_a_local_commit_that_would_conflict_is_left_out_not_failed(self, pr):
        """Diverged is left out before any merge is tried, so a conflict no
        longer fails the update: no merge is ever built here (#729)."""
        c = pr
        sub = c.path / VENDOR
        git(sub, "checkout", "-q", c.reviewed)
        _write(sub / RENDERER, "#!/usr/bin/env bash\necho mine\n")
        git(sub, "commit", "-qam", "local renderer")

        r = _session(c)

        assert "skills update failed" not in r.stderr, r.stderr
        assert f"{VENDOR} carries 1 commit origin does not hold" in r.stderr, r.stderr
        assert _creates(c.gh) == []


def test_init_on_a_half_healed_checkout(pr):
    """#176: the registration is gone and the directory empty. The path is
    initialised at main's pointer, never the tip, then fetched."""
    c = pr
    git(c.path, "submodule", "deinit", "-f", "-q", "--", VENDOR)
    c.probe_flag.write_text("")

    r = _session(c)

    assert r.returncode == 0, r.stderr
    assert _branch_gitlink(c) == c.incoming, log_text(c)
    assert content(c) == gitlink(c) == c.reviewed
    assert _ran(c) == [], _detail(c)
    assert f"init {VENDOR} at the recorded pointer" in log_text(c)


def _second_vendor(c, path: str) -> SimpleNamespace:
    """Another vendored submodule at `path`, its upstream one commit ahead."""
    up = c.path.parent / f"up-{path.replace('/', '-')}"
    git(c.path.parent, "init", "-q", "-b", "main", str(up))
    (up / "f").write_text("1\n")
    git(up, "add", "-A")
    git(up, "commit", "-qm", "1")
    before = git(up, "rev-parse", "HEAD").stdout.strip()
    git(c.path, "submodule", "add", "-q", str(up), path)
    git(c.path, "commit", "-qm", f"vendor {path}")
    git(c.path, "push", "-q", "origin", "main")
    (up / "f").write_text("2\n")
    git(up, "commit", "-qam", "2")
    after = git(up, "rev-parse", "HEAD").stdout.strip()
    return SimpleNamespace(path=path, before=before, after=after)


def _remote_main(c, path: str) -> str:
    out = git(c.path / path, "rev-parse", "-q", "--verify", "refs/remotes/origin/main")
    return out.stdout.strip()


def test_pins_and_paths_outside_skills_vendor_are_never_fetched(pr):
    c = pr
    held = _second_vendor(c, "skills-vendor/held-skills")
    outside = _second_vendor(c, "vendor-elsewhere/lib")
    (c.path / ".skills" / "skills-pin").write_text(f"{held.path} {held.before}\n")
    git(c.path, "add", ".skills/skills-pin")
    git(c.path, "commit", "-qm", "pin")
    git(c.path, "push", "-q", "origin", "main")

    r = _session(c)

    assert r.returncode == 0, r.stderr
    assert _branch_gitlink(c) == c.incoming, log_text(c)
    for other in (held, outside):
        moved = git(c.origin, "rev-parse", f"{PR_BRANCH}:{other.path}").stdout.strip()
        assert moved == other.before, other.path
        assert _remote_main(c, other.path) == other.before, f"{other.path} fetched"
        assert content_of(c, other.path) == other.before


def content_of(c, path: str) -> str:
    return git(c.path / path, "rev-parse", "HEAD").stdout.strip()


# --- the review's findings (CR 3114, CR 3116) --------------------------------------


def test_a_refused_checkout_over_an_earlier_runs_bump_proposes_nothing(pr):
    """CR 3114: content ahead of the index's pointer, with no marker — a hook
    from before #727 whose restore git refused, or a direct run's rollback
    git refused. A pr run's checkout onto the pointer is refused again (a
    local edit): the tree on disk may be the bump, so nothing is proposed,
    and nothing is pushed through the consumer's pre-push hooks over it."""
    c = pr
    sub = c.path / VENDOR
    git(sub, "fetch", "-q", "origin")
    git(sub, "checkout", "-q", c.incoming)
    with (sub / MS_SCRIPTS / "doctor.sh").open("a") as f:
        f.write("# a local edit\n")

    r = _session(c)

    assert r.returncode == 0, r.stderr
    assert content(c) == c.incoming, "fixture: the checkout was not refused"
    assert "ahead of the recorded pointer" in r.stderr, r.stderr
    assert _creates(c.gh) == [] and _branch_gitlink(c) == "", _calls(c.gh)
    log = log_text(c)
    assert "ahead of its pointer — nothing proposed this run" in log, log
    assert "doctor not reinstalled" in log, log


def test_unrelated_histories_are_left_out(pr):
    """CR 3116 named merge-tree's exit for unrelated histories. An unrelated
    root is a commit the remote doesn't hold: left out, never merged (#729)."""
    c = pr
    sub = c.path / VENDOR
    git(sub, "checkout", "-q", "--orphan", "elsewhere")
    git(sub, "commit", "-qm", "an unrelated root")

    r = _session(c)

    assert "skills update failed" not in r.stderr, r.stderr
    assert f"{VENDOR} carries 1 commit origin does not hold" in r.stderr, r.stderr
    assert "its branch elsewhere keeps" in r.stderr, r.stderr
    assert _creates(c.gh) == []
