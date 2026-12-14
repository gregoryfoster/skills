"""`pr-merge.sh merge`: a merge subject a host chooses (#762).

`merge` always took GitHub's default subject, `Merge pull request #<m> from
<owner>/<branch>`. A host whose history or CI depends on its merge subjects
kept those PRs out of merge on green: one runbook merges a release PR with
`--subject "release: vX.Y.Z (PR #<m>)"`, and its CI skips the default
branch's push run on a `release:` subject. So:

- `--subject` and `--body` pass straight through to `gh pr merge`; with
  neither and no template, the argv is exactly what it was;
- `.skills/pr_merge_subject`, read from the primary checkout, holds a
  one-line template with `{number}` and `{title}`; any other placeholder,
  an empty file or a second line is exit 2, before anything is read or
  waited on;
- an explicit `--subject` beats the template;
- a rebase makes no merge commit: `--subject`/`--body` with it is exit 2,
  and the template is not applied to it.

The fake `gh` and the `World` are test_pr_merge.py's.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from tests.structural.test_pr_merge import SHA, World, _pr, _pr_rule

TITLE = "Add a thing & more: with spaces"


@pytest.fixture
def world(tmp_path: Path) -> World:
    if shutil.which("jq") is None:
        pytest.skip("the fake gh applies --jq with jq")
    return World(tmp_path)


def _template(world: World, text: str) -> None:
    (world.root / ".skills").mkdir(exist_ok=True)
    (world.root / ".skills" / "pr_merge_subject").write_text(text)


def _argv(world: World) -> list[str]:
    merges = world.merges()
    assert len(merges) == 1, merges
    return merges[0].split("\t")


BASE = ["gh", "pr", "merge", "42", "--merge", "--match-head-commit", SHA]


def test_no_subject_body_or_template_leaves_the_argv_alone(world):
    result = world.merge()
    assert result.returncode == 0, result.stderr
    assert _argv(world) == BASE


def test_subject_and_body_pass_straight_through(world):
    result = world.merge(
        "--subject", "release: v1.2.3 (PR #42)", "--body", "Signed off."
    )
    assert result.returncode == 0, (result.returncode, result.stderr)
    assert _argv(world) == [
        *BASE,
        "--subject",
        "release: v1.2.3 (PR #42)",
        "--body",
        "Signed off.",
    ]


def test_the_template_renders_number_and_title(world):
    _template(world, "# the host's convention\n\nMerge PR #{number}: {title}\n")
    result = world.merge()
    assert result.returncode == 0, (result.returncode, result.stderr)
    assert _argv(world) == [*BASE, "--subject", f"Merge PR #42: {TITLE}"]


def test_a_title_that_holds_a_placeholder_is_not_rendered_again(world):
    world.answer("pr", _pr(title="Rename {number} to {title}"))
    _template(world, "{title} (#{number})")
    result = world.merge()
    assert result.returncode == 0, result.stderr
    assert _argv(world) == [*BASE, "--subject", "Rename {number} to {title} (#42)"]


def test_an_explicit_subject_beats_the_template(world):
    _template(world, "Merge PR #{number}: {title}")
    result = world.merge("--subject", "release: v2.0.0 (PR #42)")
    assert result.returncode == 0, result.stderr
    assert _argv(world) == [*BASE, "--subject", "release: v2.0.0 (PR #42)"]


@pytest.mark.parametrize(
    "text",
    ["{branch}: {title}\n", "Merge {Number}\n", "\n# only a comment\n", "", "a\nb\n"],
    ids=["unknown placeholder", "wrong case", "no line", "empty", "two lines"],
)
def test_an_unusable_template_is_exit_2_before_anything_is_read(world, text):
    _template(world, text)
    result = world.merge()
    assert result.returncode == 2, (result.returncode, result.stderr)
    assert world.merges() == []
    assert world.calls() == [], world.calls()
    assert "pr_merge_subject" in result.stderr, result.stderr


def test_subject_with_rebase_is_exit_2(world):
    result = world.merge("--method", "rebase", "--subject", "x")
    assert result.returncode == 2, result.stderr
    assert world.calls() == []


def test_the_template_is_not_applied_to_a_rebase(world):
    world.answer("rules", [_pr_rule(methods=["rebase"])])
    _template(world, "Merge PR #{number}: {title}")
    result = world.merge()
    assert result.returncode == 0, result.stderr
    assert _argv(world) == [
        "gh",
        "pr",
        "merge",
        "42",
        "--rebase",
        "--match-head-commit",
        SHA,
    ]
    assert "rebase" in result.stderr and "pr_merge_subject" in result.stderr


@pytest.mark.parametrize("flag", ["--subject", "--body"])
def test_an_empty_subject_or_body_is_exit_2(world, flag):
    result = world.merge(flag, "")
    assert result.returncode == 2, result.stderr
    assert world.calls() == []


def test_the_template_is_trimmed_and_takes_an_indented_comment(world):
    """CR 4173: `merge_mode`'s grammar, as the `mode` reader applies it."""
    _template(world, "  # the host's convention\n\tMerge PR #{number}: {title}  \n")
    result = world.merge()
    assert result.returncode == 0, (result.returncode, result.stderr)
    assert _argv(world) == [*BASE, "--subject", f"Merge PR #42: {TITLE}"]
