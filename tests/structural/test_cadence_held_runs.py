"""What the cadence says about a `GITHUB_TOKEN` PR's checks is what GitHub does (#751).

`pr` mode (#560) said, at four sites, that a PR opened with `GITHUB_TOKEN`
starts no `pull_request` workflow. Measured on three cohort repos and six PRs,
GitHub does create the run, then holds it for a maintainer's approval
(`action_required`, no jobs). Unapproved, it expires as `failure` when the PR
closes, merged or closed to reopen. So the remedy pointed one way while the
operator, on watcher, took another (a push to the branch), and every cadence PR
left a red run nothing explained.

Since #803 the workflow approves its own held runs, so the human ways out
are the fallback, and the text says so.

The sentence lives once, in `install-cadence.sh`: the PR body the rendered
workflow opens is spliced from it, and the installer's pr note is folded from
it. `cadence/pr-mode.md` states it in prose, and this repo's own render carries the
body, so each is compared with the body as rendered, not with a copy here.
"""

from __future__ import annotations

import re
import shlex
from pathlib import Path

import pytest

from tests.structural.test_cadence_merge_mode import (
    REPO_ROOT,
    THIS_REPOS_WORKFLOW,
    _init,
    _install,
)

# Split out of cadence.md with the rest of `pr` mode in v1.32 (#794).
CADENCE_DOC = (
    REPO_ROOT / "skills" / "curating-context" / "references" / "cadence" / "pr-mode.md"
)
CRON = ("--cron", "0 15 * * 1")
ADOPTER = "https://github.com/CannObserv/processor.git"
# The claim #751 retires, in any of the four spellings it had.
NO_RUN = re.compile(
    r"starts\s+no\s+pull_request\s+workflow"
    r"|no\s+pull_request\s+workflow\s+runs"
    r"|neither\s+does\s+a\s+later\s+run's\s+push",
    re.IGNORECASE,
)
# Where the held-run text starts and ends, at every site.
START = "A PR opened with GITHUB_TOKEN"
END = "close and reopen the PR."


def _flat(text: str) -> str:
    """Prose as a reader sees it: markdown emphasis and code marks gone, and
    every run of whitespace one space, so a wrapped doc line and the PR body's
    one line compare equal."""
    text = re.sub(r"[`*]", "", text)
    return re.sub(r"\s+", " ", text)


def _held(text: str, where: str) -> str:
    flat = _flat(text)
    i = flat.find(START)
    assert i >= 0, f"{where} carries no held-run text starting {START!r}"
    j = flat.find(END, i)
    assert j >= 0, f"{where}'s held-run text does not end {END!r}"
    return flat[i : j + len(END)]


def _pr_render(tmp_path: Path) -> str:
    repo = _init(tmp_path / "render", ADOPTER)
    r = _install(repo, "--print", *CRON, "--merge-mode", "pr")
    assert r.returncode == 0, r.stderr
    return r.stdout


def _pr_body(rendered: str) -> str:
    """The `--body` argument of the `gh pr create` the render runs, parsed the
    way the runner's shell parses it."""
    line = next(
        (ln for ln in rendered.splitlines() if ln.lstrip().startswith("--body ")),
        None,
    )
    assert line is not None, "the pr render opens no PR with a --body"
    words = shlex.split(line.strip().rstrip("\\"))
    assert words[0] == "--body" and len(words) == 2, words
    return words[1]


def _pr_note(tmp_path: Path) -> str:
    """What a pr install prints for the operator: the note is on stdout."""
    repo = _init(tmp_path / "install", ADOPTER)
    r = _install(repo, *CRON, "--merge-mode", "pr")
    assert r.returncode == 0, r.stdout + r.stderr
    return r.stdout


def _sites(tmp_path: Path) -> dict[str, str]:
    return {
        "the pr render": _pr_render(tmp_path),
        "the installer's pr note": _pr_note(tmp_path),
        "references/cadence/pr-mode.md": CADENCE_DOC.read_text(),
        "this repo's context-cadence.yml": THIS_REPOS_WORKFLOW.read_text(),
    }


def test_no_site_says_a_token_pr_gets_no_run(tmp_path):
    said = {
        where: [m.group(0) for m in NO_RUN.finditer(_flat(text))]
        for where, text in _sites(tmp_path).items()
    }
    said = {k: v for k, v in said.items() if v}
    assert not said, (
        "GitHub creates the run and holds it for approval (#751); these sites "
        f"still say no run is created: {said}"
    )


def test_the_pr_body_says_the_run_is_held_and_how_to_start_it(tmp_path):
    held = _held(_pr_body(_pr_render(tmp_path)), "the PR body")
    for fact in (
        "holds them for a maintainer's approval",
        "expire as failure when the PR closes",
        "This workflow approves the held runs",
        "A green start-checks job doesn't prove that checks started",
        "read the PR's own checks",
        "approve the held runs",
        "push to the branch",
        "close and reopen the PR",
    ):
        assert fact in held, f"the PR body lost {fact!r}:\n{held}"
    # The workflow approves first (#803); the human ways out are the fallback,
    # the one measured to work in a click first.
    order = [
        held.find(w)
        for w in (
            "This workflow approves",
            "approve the",
            "push to",
            "close and reopen",
        )
    ]
    assert order == sorted(order), held


def test_the_body_is_safe_inside_the_runners_double_quotes(tmp_path):
    """Spliced into `--body "..."`, a quote, `$`, backtick or backslash in the
    sentence would end the string or expand on the runner."""
    body = _pr_body(_pr_render(tmp_path))
    assert not set(body) & set('"$`\\'), body


@pytest.mark.parametrize(
    "where", ["the installer's pr note", "references/cadence/pr-mode.md"]
)
def test_every_site_says_what_the_pr_body_says(tmp_path, where):
    sites = _sites(tmp_path)
    ours = _held(_pr_body(sites["the pr render"]), "the PR body")
    assert _held(sites[where], where) == ours


def test_this_repos_render_opens_its_pr_with_the_same_body(tmp_path):
    """The own-render test holds the whole file; this names the failure."""
    assert _pr_body(THIS_REPOS_WORKFLOW.read_text()) == _pr_body(_pr_render(tmp_path))
