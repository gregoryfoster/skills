"""`measure-context.sh --gate-docs` lets a commit hook hold the reference docs (#967).

`--gate` judges the policy file alone, so a commit could take a reference doc
over its budget and nothing stopped it. The contract pinned here:

1. Exit 5, naming the doc, its estimate, the margin and the budget. 4 keeps its
   meaning and wins when both gates fail; `--gate` alone never looks at a doc.
2. The offline estimate can run low, so it gets a margin: `--doc-margin`, then
   `CONTEXT_DOC_MARGIN`, then `.skills/context-doc-margin`, then 50. An exact
   count gets none, including one recorded at the doc's current size. Without
   that, `--exact` could never settle a close call for an offline hook.
3. Only a doc the commit grew fails, so a repo with a doc already over budget
   can still commit. In a merge, grown means bigger than in every parent.
4. An untracked draft is not in the commit, so it is not judged.
5. It works from a real pre-commit hook, with no credential.

No API calls: every run drops ANTHROPIC_API_KEY, and the exact counts are rows
in `.skills/context-token-counts`.
"""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPTS = (
    Path(__file__).resolve().parents[2] / "skills" / "curating-context" / "scripts"
)
MEASURE = SCRIPTS / "measure-context.sh"
LIB = SCRIPTS / "_context-lib.sh"

POLICY_EXIT = 4
DOCS_EXIT = 5

# The library's default divisor: 2.70 bytes per token.
BPT_X100 = 270


def _env(**extra: str) -> dict:
    """No GIT_* (a commit hook exports them), no credential, no knobs."""
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("GIT_", "CONTEXT_", "CTX_", "ANTHROPIC_"))
    }
    return {**env, **extra}


def _git(repo: Path, *args: str, check: bool = True, **env: str):
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        check=check,
        capture_output=True,
        text=True,
        env=_env(**env),
        timeout=120,
    )


def _size(tokens: int) -> int:
    """The smallest byte count the estimator prices at `tokens`."""
    return -(-tokens * BPT_X100 // 100)


def _doc(repo: Path, name: str, tokens: int) -> Path:
    path = repo / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("x" * (_size(tokens) - 1) + "\n")
    return path


def _commit(repo: Path, message: str = "c") -> None:
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "--no-verify", "-m", message)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A repo with one commit: a small policy file linking docs/A.md."""
    r = tmp_path / "repo"
    r.mkdir()
    _git(r, "init", "-q", "-b", "main")
    _git(r, "config", "user.email", "t@example.com")
    _git(r, "config", "user.name", "t")
    _git(r, "config", "commit.gpgsign", "false")
    _git(r, "config", "core.hooksPath", str(r / ".git" / "hooks"))
    (r / "AGENTS.md").write_text("# Policy\n\n[a](docs/A.md)\n")
    _doc(r, "docs/A.md", 9_000)
    _commit(r)
    return r


def _gate(repo: Path, *args: str, **env: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["bash", str(MEASURE), "--no-write", *(args or ("--gate-docs",))],
        capture_output=True,
        text=True,
        cwd=str(repo),
        env=_env(**env),
        timeout=120,
    )


def _count(repo: Path, name: str, tokens: int, size: int | None = None) -> None:
    """Record an exact count for a doc, at its current size unless told."""
    size = (repo / name).stat().st_size if size is None else size
    knobs = repo / ".skills"
    knobs.mkdir(exist_ok=True)
    (knobs / "context-token-counts").write_text(f"{size} {tokens} {name}\n")


class TestTheVerdict:
    def test_a_doc_grown_over_budget_exits_5_and_names_the_numbers(self, repo):
        _doc(repo, "docs/A.md", 10_100)
        _git(repo, "add", "-A")
        r = _gate(repo)
        assert r.returncode == DOCS_EXIT, r.stderr
        line = next(ln for ln in r.stderr.splitlines() if ln.startswith("GATE"))
        for part in ("docs/A.md", "~10100", "margin 50", "10150", "10000", "+1100"):
            assert part in line, line
        assert "--exact --anchor" in r.stderr
        assert '"over_budget": true' in r.stdout, "the measurement must still print"

    def test_a_doc_with_no_count_is_said_to_be_possibly_far_off(self, repo):
        """A repo-wide estimate can be hundreds of tokens out (CR 7511)."""
        _doc(repo, "docs/A.md", 10_900)
        _git(repo, "add", "-A")
        r = _gate(repo)
        assert r.returncode == DOCS_EXIT, r.stderr
        assert "no count of its own" in r.stderr
        assert "If it is close" not in r.stderr

    def test_a_doc_counted_at_another_size_is_only_close(self, repo):
        size = (repo / "docs/A.md").stat().st_size
        _count(repo, "docs/A.md", 9_000, size)
        _doc(repo, "docs/A.md", 10_100)
        _git(repo, "add", "-A")
        r = _gate(repo)
        assert r.returncode == DOCS_EXIT, r.stderr
        assert "If it is close" in r.stderr
        assert "no count of its own" not in r.stderr

    def test_the_command_it_offers_keeps_the_run_s_scope(self, repo):
        """Unscoped, it would never count the doc it refused (CR 7513)."""
        _doc(repo, "my refs/B.md", 10_100)
        _git(repo, "add", "-A")
        r = _gate(repo, "--gate-docs", "--file", "AGENTS.md", "--docs-dir", "my refs")
        assert r.returncode == DOCS_EXIT, r.stderr
        assert r"--exact --anchor --file AGENTS.md --docs-dir my\ refs" in r.stderr, (
            r.stderr
        )
        _doc(repo, "docs/plans/C.md", 10_100)
        _git(repo, "add", "-A")
        r = _gate(repo, "--gate-docs", "--archival", "")
        assert r.returncode == DOCS_EXIT, r.stderr
        assert "--exact --anchor --archival ''" in r.stderr, r.stderr

    def test_a_doc_under_budget_and_margin_passes(self, repo):
        _doc(repo, "docs/A.md", 9_950)
        _git(repo, "add", "-A")
        r = _gate(repo)
        assert r.returncode == 0, r.stderr
        assert "GATE" not in r.stderr

    @pytest.mark.parametrize("estimate", [10_079, 9_964, 9_989, 10_000])
    def test_the_four_docs_in_the_issue_fail_at_the_default(self, repo, estimate):
        """Real breaches whose estimates read 0 to 45 tokens low."""
        _doc(repo, "docs/A.md", estimate)
        _git(repo, "add", "-A")
        assert _gate(repo).returncode == DOCS_EXIT

    def test_a_linked_doc_outside_the_docs_dir_is_judged(self, repo):
        (repo / "AGENTS.md").write_text("# Policy\n\n[d](deploy/README.md)\n")
        _doc(repo, "deploy/README.md", 10_100)
        _git(repo, "add", "-A")
        r = _gate(repo)
        assert r.returncode == DOCS_EXIT, r.stderr
        assert "deploy/README.md" in r.stderr
        assert "(new or renamed file)" in r.stderr

    def test_without_the_flag_nothing_changes(self, repo):
        _doc(repo, "docs/A.md", 10_100)
        _git(repo, "add", "-A")
        for args in (("--gate",), ("--proximity-pct", "90")):
            r = _gate(repo, *args)
            assert r.returncode == 0, r.stderr
            assert "GATE" not in r.stderr


class TestBesideThePolicyGate:
    def _both_over(self, repo: Path) -> None:
        _doc(repo, "docs/A.md", 10_100)
        _doc(repo, "AGENTS.md", 6_100)
        _git(repo, "add", "-A")

    def test_4_wins_and_both_verdicts_print(self, repo):
        self._both_over(repo)
        r = _gate(repo, "--gate", "--gate-docs")
        assert r.returncode == POLICY_EXIT, r.stderr
        assert "AGENTS.md is over budget" in r.stderr
        assert "GATE docs/A.md" in r.stderr

    def test_gate_docs_alone_leaves_the_policy_file_out(self, repo):
        _doc(repo, "AGENTS.md", 6_100)
        _git(repo, "add", "-A")
        r = _gate(repo)
        assert r.returncode == 0, r.stderr

    def test_the_policy_file_gets_no_margin(self, repo):
        _doc(repo, "AGENTS.md", 6_000)
        _git(repo, "add", "-A")
        r = _gate(repo, "--gate", "--gate-docs")
        assert r.returncode == 0, r.stderr


class TestOnlyADocTheCommitGrewFails:
    @pytest.fixture
    def over(self, repo: Path) -> Path:
        _doc(repo, "docs/A.md", 10_500)
        _commit(repo)
        return repo

    def test_an_unrelated_commit_passes(self, over):
        (over / "code.py").write_text("x = 1\n")
        _git(over, "add", "-A")
        assert _gate(over).returncode == 0

    def test_a_shrinking_edit_passes(self, over):
        _doc(over, "docs/A.md", 10_400)
        _git(over, "add", "-A")
        assert _gate(over).returncode == 0

    def test_a_growing_edit_is_refused(self, over):
        _doc(over, "docs/A.md", 10_510)
        _git(over, "add", "-A")
        r = _gate(over)
        assert r.returncode == DOCS_EXIT, r.stderr
        assert "+10 since HEAD" in r.stderr

    def test_a_new_doc_counts_as_grown(self, over):
        _doc(over, "docs/B.md", 10_100)
        _git(over, "add", "-A")
        r = _gate(over)
        assert r.returncode == DOCS_EXIT, r.stderr
        assert "docs/B.md" in r.stderr and "docs/A.md" not in r.stderr

    def test_an_untracked_draft_does_not_block_a_commit(self, over):
        _doc(over, "docs/DRAFT.md", 12_000)
        assert _gate(over).returncode == 0
        _git(over, "add", "docs/DRAFT.md")
        assert _gate(over).returncode == DOCS_EXIT

    def test_the_first_commit_is_judged(self, tmp_path):
        r = tmp_path / "new"
        r.mkdir()
        _git(r, "init", "-q")
        (r / "AGENTS.md").write_text("# Policy\n")
        _doc(r, "docs/A.md", 10_100)
        _git(r, "add", "-A")
        assert _gate(r).returncode == DOCS_EXIT

    def test_an_index_git_cannot_read_is_exit_2_with_no_json(self, repo):
        """Read as "not in the index", it would pass the doc unjudged."""
        _doc(repo, "docs/A.md", 10_100)
        _git(repo, "add", "-A")
        (repo / ".git" / "index").write_bytes(b"not an index")
        r = _gate(repo)
        assert r.returncode == 2, r.stderr
        assert "index" in r.stderr
        assert r.stdout == ""


class TestAMerge:
    def _conflict(self, repo: Path, ours: int, theirs: int) -> None:
        """Both branches change A.md and conflict, leaving MERGE_HEAD set."""
        _git(repo, "checkout", "-q", "-b", "side")
        _doc(repo, "docs/A.md", theirs)
        _commit(repo, "theirs")
        _git(repo, "checkout", "-q", "main")
        _doc(repo, "docs/A.md", ours)
        _commit(repo, "ours")
        assert _git(repo, "merge", "side", check=False).returncode != 0
        assert (repo / ".git" / "MERGE_HEAD").exists()

    def test_a_doc_the_other_branch_grew_passes(self, repo):
        self._conflict(repo, ours=9_100, theirs=10_200)
        _doc(repo, "docs/A.md", 10_200)
        _git(repo, "add", "-A")
        r = _gate(repo)
        assert r.returncode == 0, r.stderr

    def test_growth_neither_branch_had_is_refused(self, repo):
        self._conflict(repo, ours=9_900, theirs=9_800)
        _doc(repo, "docs/A.md", 10_200)
        _git(repo, "add", "-A")
        r = _gate(repo)
        assert r.returncode == DOCS_EXIT, r.stderr
        assert "+300 over its largest merge parent" in r.stderr


class TestAnExactCountNeedsNoMargin:
    def test_a_count_at_the_current_size_settles_a_close_one(self, repo):
        _doc(repo, "docs/A.md", 9_980)
        _git(repo, "add", "-A")
        assert _gate(repo).returncode == DOCS_EXIT
        _count(repo, "docs/A.md", 9_990)
        r = _gate(repo)
        assert r.returncode == 0, r.stderr

    def test_a_count_over_budget_is_refused_as_exact(self, repo):
        _doc(repo, "docs/A.md", 9_980)
        _count(repo, "docs/A.md", 10_001)
        _git(repo, "add", "-A")
        r = _gate(repo)
        assert r.returncode == DOCS_EXIT, r.stderr
        assert "10001 tokens (exact count)" in r.stderr
        assert "margin" not in r.stderr and "--anchor" not in r.stderr

    def test_a_count_at_another_size_is_still_an_estimate(self, repo):
        doc = _doc(repo, "docs/A.md", 9_980)
        _count(repo, "docs/A.md", 9_979, size=doc.stat().st_size - 1)
        _git(repo, "add", "-A")
        r = _gate(repo)
        assert r.returncode == DOCS_EXIT, r.stderr
        assert "file estimate" in r.stderr

    def test_a_duplicate_row_the_estimator_passed_over_does_not_vouch(self, repo):
        doc = _doc(repo, "docs/A.md", 9_980)
        size = doc.stat().st_size
        _count(repo, "docs/A.md", 9_979, size=size - 1)
        counts = repo / ".skills" / "context-token-counts"
        counts.write_text(counts.read_text() + f"{size} 9000 docs/A.md\n")
        _git(repo, "add", "-A")
        assert _gate(repo).returncode == DOCS_EXIT


class TestTheMarginKnob:
    def _margin(self, root: Path, override: str = "", **env: str):
        return subprocess.run(
            [
                "bash",
                "-c",
                '. "$1"; ctx_doc_margin "$2" "$3"',
                "x",
                LIB,
                root,
                override,
            ],
            capture_output=True,
            text=True,
            env=_env(**env),
            timeout=30,
        )

    def test_flag_then_env_then_file_then_50(self, tmp_path):
        assert self._margin(tmp_path).stdout == "50"
        (tmp_path / ".skills").mkdir()
        (tmp_path / ".skills" / "context-doc-margin").write_text("70 # wider\n")
        assert self._margin(tmp_path).stdout == "70"
        assert self._margin(tmp_path, CONTEXT_DOC_MARGIN="80").stdout == "80"
        assert self._margin(tmp_path, "90", CONTEXT_DOC_MARGIN="80").stdout == "90"

    def test_zero_is_a_margin_and_a_leading_zero_is_not_octal(self, tmp_path):
        assert self._margin(tmp_path, "0").stdout == "0"
        assert self._margin(tmp_path, "050").stdout == "50"

    def test_a_value_that_would_wrap_warns_and_falls_back(self, tmp_path):
        r = self._margin(tmp_path, CONTEXT_DOC_MARGIN="9223372036854775807")
        assert r.stdout == "50"
        assert "WARN" in r.stderr

    def test_the_gate_reads_the_knob(self, repo):
        _doc(repo, "docs/A.md", 9_950)
        (repo / ".skills").mkdir()
        (repo / ".skills" / "context-doc-margin").write_text("51\n")
        _git(repo, "add", "-A")
        assert _gate(repo).returncode == DOCS_EXIT
        assert _gate(repo, "--gate-docs", "--doc-margin", "0").returncode == 0

    @pytest.mark.parametrize("bad", ["lots", "-5", "1234567"])
    def test_a_bad_flag_is_refused(self, repo, bad):
        r = _gate(repo, "--gate-docs", "--doc-margin", bad)
        assert r.returncode == 1, r.stderr
        assert "--doc-margin" in r.stderr


class TestARefusedWriteNamesTheCodeItExitsWith:
    def test_gate_docs_outranks_it(self, repo):
        """No credential, so --anchor persists nothing: 2 alone, 5 here."""
        _doc(repo, "docs/A.md", 10_100)
        _git(repo, "add", "-A")
        r = subprocess.run(
            ["bash", str(MEASURE), "--exact", "--anchor", "--gate-docs"],
            capture_output=True,
            text=True,
            cwd=str(repo),
            env=_env(ANTHROPIC_API_KEY="x", ANTHROPIC_BASE_URL="http://127.0.0.1:9"),
            timeout=120,
        )
        assert r.returncode == DOCS_EXIT, r.stderr
        assert "Exit 5, not 2" in r.stderr


class TestARealCommitHook:
    HOOK = '#!/bin/sh\nexec bash "{measure}" --gate --gate-docs >/dev/null\n'

    def _install(self, repo: Path) -> None:
        hook = repo / ".git" / "hooks" / "pre-commit"
        hook.parent.mkdir(exist_ok=True)
        hook.write_text(self.HOOK.format(measure=MEASURE))
        hook.chmod(0o755)

    def _try(self, repo: Path, *args: str) -> subprocess.CompletedProcess:
        return _git(repo, "commit", "-q", "-m", "c", *args, check=False)

    def test_it_refuses_the_breach_and_nothing_else(self, repo):
        self._install(repo)
        _doc(repo, "docs/A.md", 10_100)
        _git(repo, "add", "-A")
        r = self._try(repo)
        assert r.returncode != 0
        assert "GATE docs/A.md" in r.stderr

        _doc(repo, "docs/A.md", 9_500)
        _git(repo, "add", "-A")
        r = self._try(repo)
        assert r.returncode == 0, r.stderr

    def test_it_holds_from_a_linked_worktree_and_for_commit_a(self, repo, tmp_path):
        """A worktree's hook also gets GIT_DIR, and `-a` a temporary index."""
        self._install(repo)
        wt = tmp_path / "wt"
        _git(repo, "worktree", "add", "-q", "-b", "wt", str(wt))
        _doc(wt, "docs/A.md", 10_100)
        r = self._try(wt, "-a")
        assert r.returncode != 0
        assert "GATE docs/A.md" in r.stderr

    @pytest.mark.skipif(shutil.which("pre-commit") is None, reason="no pre-commit")
    def test_it_holds_under_the_pre_commit_framework(self, repo, tmp_path, monkeypatch):
        """The wiring references/continuous-surfaces.md shows."""
        monkeypatch.setenv("PRE_COMMIT_HOME", str(tmp_path / "pre-commit-home"))
        (repo / ".pre-commit-config.yaml").write_text(
            "repos:\n  - repo: local\n    hooks:\n"
            "      - id: doc-budget-gate\n        name: Doc Budget Gate\n"
            f"        entry: bash -c 'bash \"{MEASURE}\" --gate-docs >/dev/null'\n"
            "        language: system\n        pass_filenames: false\n"
            "        always_run: true\n        stages: [pre-commit]\n"
        )
        _commit(repo)
        _git(repo, "config", "--unset", "core.hooksPath")
        subprocess.run(
            ["pre-commit", "install"],
            cwd=str(repo),
            env=_env(),
            check=True,
            capture_output=True,
            timeout=60,
        )
        _doc(repo, "docs/DRAFT.md", 12_000)
        _doc(repo, "docs/A.md", 10_100)
        _git(repo, "add", "docs/A.md")
        r = self._try(repo)
        assert r.returncode != 0
        out = r.stdout + r.stderr
        assert "GATE docs/A.md" in out and "DRAFT" not in out
