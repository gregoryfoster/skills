"""Frontmatter schema validation for all SKILL.md files.

These tests verify that every skill has the required fields, correct types,
and meets length/format constraints. No API calls required.
"""

import re

import pytest
import yaml

from tests.utils.skill_loader import Skill, all_skills

SEMVER_RE = re.compile(r"^\d+\.\d+(\.\d+)?$")


@pytest.fixture(params=all_skills(), ids=lambda s: s.dir_name)
def skill(request) -> Skill:
    return request.param


class TestRequiredTopLevelFields:
    def test_name_present(self, skill):
        assert "name" in skill.frontmatter, "Missing required field: name"

    def test_name_is_string(self, skill):
        assert isinstance(skill.name, str) and skill.name, (
            "name must be a non-empty string"
        )

    def test_description_present(self, skill):
        assert "description" in skill.frontmatter, "Missing required field: description"

    def test_description_is_string(self, skill):
        assert isinstance(skill.description, str) and skill.description, (
            "description must be a non-empty string"
        )

    def test_description_max_length(self, skill):
        assert len(skill.description) <= 1024, (
            f"description exceeds 1024 chars (got {len(skill.description)})"
        )

    def test_compatibility_present(self, skill):
        assert "compatibility" in skill.frontmatter, (
            "Missing required field: compatibility"
        )

    def test_compatibility_is_string(self, skill):
        assert isinstance(skill.compatibility, str) and skill.compatibility, (
            "compatibility must be a non-empty string"
        )


class TestMetadataBlock:
    def test_metadata_block_present(self, skill):
        assert "metadata" in skill.frontmatter, "Missing required block: metadata"

    def test_metadata_is_dict(self, skill):
        assert isinstance(skill.skill_metadata, dict), "metadata must be a mapping"

    def test_author_present(self, skill):
        assert skill.skill_metadata.get("author"), (
            "metadata.author must be present and non-empty"
        )

    def test_version_present(self, skill):
        assert skill.skill_metadata.get("version") is not None, (
            "metadata.version must be present"
        )

    def test_version_is_semver(self, skill):
        version = str(skill.skill_metadata.get("version", ""))
        assert SEMVER_RE.match(version), (
            f"metadata.version '{version}' does not match semver (e.g. '1.0' or '1.2.3')"
        )

    def test_triggers_present(self, skill):
        assert skill.skill_metadata.get("triggers"), (
            "metadata.triggers must be present and non-empty"
        )

    def test_triggers_is_string(self, skill):
        assert isinstance(skill.skill_metadata.get("triggers"), str), (
            "metadata.triggers must be a string of comma-separated phrases"
        )


class TestOverridesConsistency:
    def test_override_reason_required_when_overrides_set(self, skill):
        if skill.skill_metadata.get("overrides"):
            assert skill.skill_metadata.get("override-reason"), (
                "metadata.override-reason is required when metadata.overrides is set"
            )


class TestBody:
    def test_body_not_empty(self, skill):
        assert skill.body and skill.body.strip(), "SKILL.md body must not be empty"

    def test_body_length_guideline(self, skill):
        line_count = len(skill.body.splitlines())
        assert line_count <= 500, (
            f"SKILL.md body is {line_count} lines; consider moving detail to references/"
            " (spec guideline: <= 500 lines)"
        )


def _frontmatter_text(skill: Skill) -> str:
    text = skill.skill_file.read_text(encoding="utf-8")
    m = re.match(r"---\r?\n(.*?)\r?\n---\r?\n", text, re.S)
    assert m, "no frontmatter block"
    return m.group(1)


def _cut_scalars(fm: str, path: str = "") -> list[str]:
    """Each frontmatter scalar that a YAML comment cut short (#709).

    In a plain scalar, " #" starts a comment, so `triggers: a, I finished #N, b`
    parses as "a, I finished". The parsed length can't tell: a quoted value
    with \\" escapes parses shorter than its line with nothing lost. The node's
    own span can: a "#" after a plain scalar on its last line is a comment YAML
    cut off. Only a plain scalar is read so (CR 2970): a quoted one ends at its
    quote, so a comment after it loses nothing, and a "," or "]" after a value
    in a flow collection is punctuation. A comment meant to follow a plain value
    is flagged too, since YAML can't tell it from cut text: quote the value. A
    block scalar (| or >) holds no comment, and its span ends on the next line.
    """
    out: list[str] = []

    def walk(node: yaml.Node, where: str) -> None:
        if isinstance(node, yaml.MappingNode):
            for k, v in node.value:
                walk(v, f"{where}.{k.value}" if where else k.value)
        elif isinstance(node, yaml.SequenceNode):
            for i, v in enumerate(node.value):
                walk(v, f"{where}[{i}]")
        elif isinstance(node, yaml.ScalarNode) and node.style is None:
            rest = fm[node.end_mark.index :].split("\n", 1)[0].strip()
            if rest.startswith("#"):
                out.append(f"{where}: {rest!r} follows the value")

    walk(yaml.compose(fm), path)
    return out


class TestFrontmatterNotCutByComments:
    """A value YAML cut at " #" loads short in every consumer's listing (#709)."""

    def test_no_scalar_is_cut_by_a_comment(self, skill):
        cut = _cut_scalars(_frontmatter_text(skill))
        assert not cut, (
            "frontmatter value cut by a YAML comment; quote it, or use a folded"
            " scalar: " + "; ".join(cut)
        )

    @pytest.mark.parametrize(
        "fm, want",
        [
            ("description: a, I finished #N, b\n", ["description"]),
            ("metadata:\n  triggers: x, I finished #N, y\n", ["metadata.triggers"]),
            ('description: "a \\"q\\" b"\n', []),
            ('description: "a, I finished #N, b"\n', []),
            ("description: >-\n  a, I finished #N,\n  b\n", []),
            ("description: a\n  b #c\n", ["description"]),
            ("description: C#5 and v#2\n", []),
            # CR 2970: punctuation in a flow collection, and a comment after a
            # quoted value, cut nothing.
            ("metadata: {a: b, c: d}\n", []),
            ("tags: [x, y]\n", []),
            ('version: "0.1"  # bump on release\n', []),
            ("version: 0.1  # bump on release\n", ["version"]),
        ],
    )
    def test_the_guard_reads_the_span(self, fm, want):
        assert [c.split(":", 1)[0] for c in _cut_scalars(fm)] == want
