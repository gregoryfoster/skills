"""#729 in `direct` mode — the hook never commits a pointer the remote lacks.

`direct` mode runs `git submodule update --init --remote --merge` in place,
then commits and pushes the gitlink to the default branch. Over a vendored
checkout that carries local commits, that gitlink is one only this clone
holds (measured at 57d4448a: ahead, diverged, and a tip that never moved
each pushed it), and it reaches the default branch with no review between:
every other clone's `git submodule update` fails on it.

So `direct` refuses as `pr` does (test_refresh_hook_pr_fetch_only.py): the
submodule is left out of the commit and the push, stderr names it, the count
and the two remedies, and the other submodules still bump. The checkout keeps
what `--merge` made in place, as it always has; only what is recorded changes.
"""

from __future__ import annotations

import sys

from tests.structural.test_refresh_hook_pr_fetch_only import _fork_fix, _second_vendor
from tests.utils.refresh_hook_consumer import (
    VENDOR,
    ahead,
    build,
    content,
    git,
    lock,
    log_text,
    origin_gitlink,
    run_hook,
)

sys.dont_write_bytecode = True


def _local(c, at: str, *, branch: str = "") -> str:
    sub = c.path / VENDOR
    git(sub, "fetch", "-q", "origin")
    if branch:
        git(sub, "checkout", "-q", "-B", branch, at)
    else:
        git(sub, "checkout", "-q", at)
    (sub / "LOCAL").write_text("a local commit\n")
    git(sub, "add", "LOCAL")
    git(sub, "commit", "-qm", "local")
    return git(sub, "rev-parse", "HEAD").stdout.strip()


def _refusal(path: str, n: int, at: str) -> str:
    noun = "commit" if n == 1 else "commits"
    return (
        f"skills update: {path} carries {n} {noun} origin does not hold "
        f"(at {at[:7]}), so committing its pointer would record one no other "
        "clone can fetch — this run leaves it out of the commit and the push"
    )


def test_commits_past_the_tip_are_left_out(tmp_path):
    c = build(tmp_path)
    local = _local(c, c.after)

    r = run_hook(c)

    assert r.returncode == 0, r.stderr
    assert origin_gitlink(c) == c.before, log_text(c)
    assert _refusal(VENDOR, 1, local) in r.stderr, r.stderr
    remedy = f"git -C {VENDOR} reset --hard origin/HEAD"
    assert "push it to origin" in r.stderr and remedy in r.stderr, r.stderr
    assert f"{local[:7]} stays checked out, detached" in r.stderr, r.stderr
    # What `--merge` left in place stays: only the record changes.
    assert content(c) == local
    assert ahead(c) == 0
    assert lock(c).exists()


def test_diverged_is_left_out_with_the_merge_it_made(tmp_path):
    """`--merge` merges in the checkout, on its branch: that merge is a
    second commit the remote lacks."""
    c = build(tmp_path)
    _local(c, c.before, branch="work")

    r = run_hook(c)

    merged = content(c)
    assert origin_gitlink(c) == c.before, log_text(c)
    assert _refusal(VENDOR, 2, merged) in r.stderr, r.stderr
    assert "stays checked out, on its branch work" in r.stderr, r.stderr
    sub = c.path / VENDOR
    assert git(sub, "rev-parse", "work").stdout.strip() == merged


def test_the_other_submodules_still_bump(tmp_path):
    c = build(tmp_path)
    other = _second_vendor(c, "skills-vendor/other-skills")
    _local(c, c.after)

    r = run_hook(c)

    assert r.returncode == 0, r.stderr
    moved = git(c.origin, "rev-parse", f"main:{other.path}").stdout.strip()
    assert moved == other.after, log_text(c)
    assert origin_gitlink(c) == c.before, log_text(c)
    assert f"{VENDOR} carries 1 commit" in r.stderr, r.stderr


def test_a_fork_does_not_count_as_holding_it(tmp_path):
    """CR 3214: pushed to the operator's fork and tracking it."""
    c = build(tmp_path)
    local = _fork_fix(c, c.after)

    r = run_hook(c)

    assert origin_gitlink(c) == c.before, log_text(c)
    assert _refusal(VENDOR, 1, local) in r.stderr, r.stderr
    assert "push it to origin" in r.stderr, r.stderr


def test_a_failed_commit_leaves_the_left_out_checkout_alone(tmp_path):
    """CR 3216: the failed commit's restore puts the bump's paths back, and
    the left-out submodule was never part of the bump."""
    c = build(tmp_path)
    _second_vendor(c, "skills-vendor/other-skills")
    local = _local(c, c.after)
    hook = c.path / ".git" / "hooks" / "pre-commit"
    hook.parent.mkdir(parents=True, exist_ok=True)
    hook.write_text("#!/bin/sh\nexit 1\n")
    hook.chmod(0o755)

    r = run_hook(c)

    assert "the commit failed" in r.stderr, r.stderr
    assert content(c) == local, log_text(c)
    assert origin_gitlink(c) == c.before


def test_with_a_pin_the_left_out_path_is_still_left_out(tmp_path):
    """Pinned, COMMIT_PATHS is the unpinned paths by name already."""
    c = build(tmp_path)
    other = _second_vendor(c, "skills-vendor/other-skills")
    (c.path / ".skills" / "skills-pin").write_text(f"{other.path} {other.before}\n")
    git(c.path, "add", ".skills/skills-pin")
    git(c.path, "commit", "-qm", "pin")
    git(c.path, "push", "-q", "origin", "main")
    local = _local(c, c.after)

    r = run_hook(c)

    assert _refusal(VENDOR, 1, local) in r.stderr, r.stderr
    assert origin_gitlink(c) == c.before, log_text(c)
    held = git(c.origin, "rev-parse", f"main:{other.path}").stdout.strip()
    assert held == other.before


def test_a_commit_the_remote_holds_is_committed(tmp_path):
    """Control: past the tip, on a branch the remote holds."""
    c = build(tmp_path)
    git(c.up, "checkout", "-q", "-b", "feature", c.after)
    (c.up / "FEATURE").write_text("on the remote\n")
    git(c.up, "add", "FEATURE")
    git(c.up, "commit", "-qm", "feature")
    feature = git(c.up, "rev-parse", "HEAD").stdout.strip()
    git(c.up, "checkout", "-q", "main")
    sub = c.path / VENDOR
    git(sub, "fetch", "-q", "origin")
    git(sub, "checkout", "-q", feature)

    r = run_hook(c)

    assert origin_gitlink(c) == feature, log_text(c)
    assert "does not hold" not in r.stderr, r.stderr


def test_a_fast_forward_is_committed_as_before(tmp_path):
    """Control: no local commits."""
    c = build(tmp_path)

    r = run_hook(c)

    assert origin_gitlink(c) == c.after, log_text(c)
    assert "does not hold" not in r.stderr, r.stderr
