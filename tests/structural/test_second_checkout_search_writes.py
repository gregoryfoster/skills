"""A context search from a second checkout is a write, and the docs say so (#961).

`codebase_context_search` syncs the shared store to the calling checkout's
manifest before it answers, comparing each artifact's path as resolved there.
From another path — a clone, or a git worktree — it re-embeds every artifact.
`external-store.md` called such a checkout a reader. Nothing in the server
refuses the call, so the docs are the only thing that stops it.
"""

from pathlib import Path

from .test_socraticode_policy_split import DOC_REF, _template

EXTERNAL_REF = DOC_REF.parent / "external-store.md"


def _section(text: str, heading: str) -> str:
    start = text.index(f"\n## {heading}")
    end = text.find("\n## ", start + 1)
    return " ".join(text[start : end if end != -1 else len(text)].split())


def _external(heading: str) -> str:
    return _section(Path(EXTERNAL_REF).read_text(), heading)


def test_the_opted_out_checkout_is_told_the_search_writes() -> None:
    section = _external("One host per `projectId`")
    assert "tool still writes, and so does `codebase_context_search`" in section, (
        f"{EXTERNAL_REF.name} must name `codebase_context_search` as a write "
        "from an opted-out checkout: neither variable stops it (#961)"
    )
    assert "open its file" in section, "the section must say what to do instead"


def test_a_stub_path_is_ruled_out() -> None:
    """With a global manifest on the host, a stub's search replaces the store."""
    section = _external("One host per `projectId`")
    assert "Never pass it a stub's path" in section
    assert "SOCRATICODE_GLOBAL_CONFIG_DIR" in section


def test_the_worktree_case_names_the_search_and_the_remedy() -> None:
    section = _external("Namespace")
    assert "context search re-embeds them" in section
    assert "`projectPath`" in section


def test_the_generated_doc_carries_the_worktree_rule() -> None:
    """The copy an agent working in a worktree actually reads."""
    body = " ".join(_template(DOC_REF.read_text()).split())
    note = body[body.index("- **`codebase_context_search`**") :]
    note = note[: note.index(" - **", 1)]
    assert "In a worktree, pass the main checkout's path as `projectPath`" in note, note
