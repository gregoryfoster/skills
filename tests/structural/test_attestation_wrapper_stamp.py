"""A wrapper's own pass, recorded with gate-stamp.sh as attestation.md says (#725).

attestation.md tells a project `scripts/pre-ship.sh` that runs checks of its
own before it `exec`s the stock gate to record their pass: key with an
`--extra` text (and `--index` under a commit hook), check, run, key again and
write only on an unchanged key. Each step is a claim about gate-stamp.sh, so
this runs the recipe against the real script in a throwaway repo, and pins
the doc's wording to the facts it names.
"""

import os
import re
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SKILL = REPO_ROOT / "skills" / "shipping-work"
STAMP = SKILL / "scripts" / "gate-stamp.sh"
REFERENCE = SKILL / "references" / "attestation.md"

# The recipe, step by step. CHECKS_RAN counts how often the wrapper's own
# checks ran; it lives outside the repo, so the tree stays clean.
WRAPPER = r"""
set -euo pipefail
STAMP=$1 COUNTER=$2
args=()
if [[ "${PRE_COMMIT:-}" == "1" ]]; then args+=(--index); fi
rc=0
KEY=$(bash "$STAMP" key ${args[@]+"${args[@]}"} --extra "wrapper: php tiers") || rc=$?
if [[ $rc -ne 0 ]]; then KEY=""; fi
if [[ -n "$KEY" ]] && bash "$STAMP" check "$KEY" >/dev/null; then
  echo "hit"
  exit 0
fi
echo x >>"$COUNTER"
if [[ -n "$KEY" ]]; then
  AFTER=$(bash "$STAMP" key ${args[@]+"${args[@]}"} --extra "wrapper: php tiers") || AFTER=""
  if [[ "$AFTER" == "$KEY" ]]; then
    bash "$STAMP" write "$KEY" --label "wrapper"
    echo "recorded"
    exit 0
  fi
fi
echo "not recorded"
"""


def _env() -> dict:
    """No inherited GIT_*: a hook's GIT_INDEX_FILE would reach the real index."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.pop("PRE_COMMIT", None)
    env.pop("GATE_STAMP", None)
    env.pop("GATE_STAMP_INPUTS", None)
    return env


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args],
        cwd=repo,
        env=_env(),
        check=True,
        capture_output=True,
        text=True,
        timeout=60,
    ).stdout


def _repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "t@example.com")
    _git(repo, "config", "user.name", "t")
    (repo / "a.txt").write_text("a\n")
    (repo / ".gitignore").write_text(".env\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "base")
    return repo


def _wrapper(repo: Path, counter: Path, **env: str) -> str:
    r = subprocess.run(
        ["bash", "-c", WRAPPER, "_", str(STAMP), str(counter)],
        cwd=repo,
        env={**_env(), **env},
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _key(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["bash", str(STAMP), "key", *args],
        cwd=repo,
        env=_env(),
        capture_output=True,
        text=True,
        timeout=60,
    )


def _runs(counter: Path) -> int:
    return len(counter.read_text().splitlines()) if counter.exists() else 0


class TestTheRecipeRunsAgainstGateStamp:
    def test_a_recorded_pass_is_reused_on_the_same_tree(self, tmp_path):
        repo, counter = _repo(tmp_path), tmp_path / "ran"
        assert _wrapper(repo, counter) == "recorded"
        assert _wrapper(repo, counter) == "hit"
        assert _runs(counter) == 1

    def test_a_new_tree_runs_again(self, tmp_path):
        repo, counter = _repo(tmp_path), tmp_path / "ran"
        _wrapper(repo, counter)
        (repo / "a.txt").write_text("b\n")
        _git(repo, "commit", "-qam", "edit")
        assert _wrapper(repo, counter) == "recorded"
        assert _runs(counter) == 2

    def test_exit_3_runs_and_records_nothing(self, tmp_path):
        """The files on disk aren't the tree: run, and write no stamp."""
        repo, counter = _repo(tmp_path), tmp_path / "ran"
        (repo / "stray.txt").write_text("untracked\n")
        assert _key(repo, "--extra", "wrapper: php tiers").returncode == 3
        assert _wrapper(repo, counter) == "not recorded"
        assert _wrapper(repo, counter) == "not recorded"
        assert _runs(counter) == 2

    def test_the_extra_text_keeps_the_two_passes_apart(self, tmp_path):
        repo = _repo(tmp_path)
        mine = _key(repo, "--extra", "wrapper: php tiers")
        other = _key(repo, "--extra", "stacks uv")
        assert mine.returncode == other.returncode == 0
        assert mine.stdout != other.stdout

    def test_the_write_label_is_not_keyed(self, tmp_path):
        """`write --label` only annotates the record; any label's pass hits."""
        repo = _repo(tmp_path)
        key = _key(repo).stdout.strip()
        subprocess.run(
            ["bash", str(STAMP), "write", key, "--label", "one"],
            cwd=repo,
            env=_env(),
            check=True,
            timeout=60,
        )
        hit = subprocess.run(
            ["bash", str(STAMP), "check", key],
            cwd=repo,
            env=_env(),
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert hit.returncode == 0
        assert "\tone\t" in hit.stdout

    def test_under_a_commit_hook_it_keys_the_index(self, tmp_path):
        """A staged change: HEAD's tree isn't on disk, the index's is."""
        repo, counter = _repo(tmp_path), tmp_path / "ran"
        (repo / "a.txt").write_text("staged\n")
        _git(repo, "add", "a.txt")
        assert _key(repo).returncode == 3
        assert _key(repo, "--index").returncode == 0
        assert _wrapper(repo, counter, PRE_COMMIT="1") == "recorded"
        assert _wrapper(repo, counter, PRE_COMMIT="1") == "hit"

    def test_the_untracked_env_file_is_keyed(self, tmp_path):
        repo = _repo(tmp_path)
        before = _key(repo).stdout
        (repo / ".env").write_text("TOKEN=x\n")
        assert _key(repo).stdout != before

    def test_an_env_file_outside_the_tree_is_keyed_only_when_named(self, tmp_path):
        """A linked worktree loads the primary's `.env`; the default input
        is the work tree's, so the wrapper names the file it loaded (CR 3565)."""
        repo, outside = _repo(tmp_path), tmp_path / "primary.env"
        named = {**_env(), "GATE_STAMP_INPUTS": str(outside)}

        def key(env: dict) -> str:
            return subprocess.run(
                ["bash", str(STAMP), "key"],
                cwd=repo,
                env=env,
                capture_output=True,
                text=True,
                timeout=60,
                check=True,
            ).stdout

        before_default, before_named = key(_env()), key(named)
        outside.write_text("TOKEN=x\n")
        assert key(_env()) == before_default
        assert key(named) != before_named


class TestTheDocNamesWhatTheScriptDoes:
    def _text(self) -> str:
        return " ".join(REFERENCE.read_text().split())

    def test_the_flags_and_the_exit_code_exist(self):
        usage = subprocess.run(
            ["bash", str(STAMP), "--help"], capture_output=True, text=True, timeout=30
        ).stdout
        assert "--extra TEXT" in usage and "--index" in usage
        assert re.search(
            r"^\s*3\s+key: the files on disk are not the tree", usage, re.M
        )
        assert "--label TEXT" in usage

    def test_the_recipe_says_so(self):
        text = self._text()
        assert "`key --extra <text naming its checks>`" in text
        assert "`--index` when `PRE_COMMIT=1`" in text
        assert "Exit 3 means the files on disk aren't the tree" in text
        assert "If they passed, key again" in text
        assert "`write` only if the key is unchanged" in text
        assert "names it in `GATE_STAMP_INPUTS`" in text
        assert "still `exec` the stock gate" in text
        assert "`write --label` only annotates the record" in text

    def test_the_trap_list_points_at_it(self):
        gate = (SKILL / "scripts" / "pre-ship.sh").read_text()
        assert (
            "Checks the wrapper runs before the `exec` are outside this script's"
            in gate
        )
        assert '"A project `scripts/pre-ship.sh`"' in gate
