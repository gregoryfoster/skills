"""#537 — the doctor repoints a skill its vendor retired.

Folding the `shipping-work-*` variants into one `shipping-work` happens in two
releases. Release 1 ships the replacement and a `retired-skills` map at the
vendor's root (`<old> <new>` per line); release 2 deletes the old directories.
In between, every consumer's `.skills/doctor.sh` reads the map and moves both
links of the chain — `skills/<old>` → `../skills-vendor/<v>/skills/<old>` and
`.claude/skills/<old>` → `../../skills/<old>` — onto `<new>`.

What this file pins:

- **A whole-directory symlink into the vendor is repointed**, both links, and
  the report names the paths to commit. Exit code unchanged.
- **The notice says the repoint is the adoption** (#814): commit it alone,
  and until then undo it with the command it prints, which restores the tree.
- **Repointed before the dangling scan**, so a straggler whose old target is
  already gone (release 2) heals without a submodule init — and after one, so
  a fresh worktree whose vendor only appears with the init heals too.
- **A tracked file still naming `skills/<old>/` holds it** — a wrapper's
  `DELEGATE`, the scaffolded `load_env` line — because repointing under it
  would break the repo's gate. The doctor's own copy is not such a file. A
  link that already dangles is repointed regardless: nothing works through
  it, and the references are reported.
- **Never rewritten, only reported**: a directory at `skills/<old>` (an
  override, or per-file links), and a `skills/<new>` that is not the vendor's
  link. Silent for a link into another vendor.
- **`--check-only` changes nothing** and says what it would do.
- **A doctor that predates the map** repoints on the run after it syncs, and
  nothing dangles in between: release 1 keeps the old directories.

No API calls.
"""

import os
import shutil
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
SCRIPTS = REPO_ROOT / "skills" / "managing-skills" / "scripts"
DOCTOR = SCRIPTS / "doctor.sh"
INSTALLER = SCRIPTS / "install-doctor.sh"

VENDOR = "acme-skills"
OLD = "shipping-work-php"
NEW = "shipping-work"
OLD_TARGET = f"../skills-vendor/{VENDOR}/skills/{OLD}"
NEW_TARGET = f"../skills-vendor/{VENDOR}/skills/{NEW}"


def _clean_env() -> dict:
    """No inherited GIT_* vars: a fixture's git must not reach the real repo
    (#189)."""
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        env=_clean_env(),
    )


def _doctor(repo: Path, *args: str, doctor: Path = DOCTOR, path_prefix=None):
    env = _clean_env()
    if path_prefix is not None:
        env["PATH"] = f"{path_prefix}:{env.get('PATH', '/usr/bin:/bin')}"
    return subprocess.run(
        ["bash", str(doctor), "--no-preflight", *args],
        cwd=str(repo),
        capture_output=True,
        text=True,
        env=env,
        timeout=120,
    )


def _vendor_skill(repo: Path, name: str) -> None:
    d = repo / "skills-vendor" / VENDOR / "skills" / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "SKILL.md").write_text(f"---\nname: {name}\ndescription: x\n---\n")


def _vendor(repo: Path, map_text: str = f"{OLD} {NEW}\n", old=True) -> None:
    if old:
        _vendor_skill(repo, OLD)
    _vendor_skill(repo, NEW)
    (repo / "skills-vendor" / VENDOR / "retired-skills").write_text(map_text)


def _consumer(tmp_path: Path, claude=True, **vendor) -> Path:
    """A consumer linking OLD through both chains, vendor checked out."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.email", "t@example.com")
    _git(repo, "config", "user.name", "t")
    _vendor(repo, **vendor)
    (repo / "skills").mkdir()
    os.symlink(OLD_TARGET, repo / "skills" / OLD)
    if claude:
        (repo / ".claude" / "skills").mkdir(parents=True)
        os.symlink(f"../../skills/{OLD}", repo / ".claude" / "skills" / OLD)
    (repo / "README.md").write_text("consumer\n")
    _git(repo, "add", "README.md", "skills")
    if claude:
        _git(repo, "add", ".claude")
    _git(repo, "commit", "-q", "-m", "consumer")
    return repo


def _track(repo: Path, rel: str, text: str) -> None:
    path = repo / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    _git(repo, "add", rel)
    _git(repo, "commit", "-q", "-m", f"add {rel}")


def _link(repo: Path, rel: str):
    p = repo / rel
    return os.readlink(p) if p.is_symlink() else None


def _repointed(repo: Path) -> bool:
    return (
        _link(repo, f"skills/{NEW}") == NEW_TARGET
        and not (repo / "skills" / OLD).is_symlink()
    )


class TestRepoint:
    def test_both_links_move_to_the_new_skill(self, tmp_path):
        repo = _consumer(tmp_path)
        r = _doctor(repo)
        assert r.returncode == 0, r.stderr
        assert _repointed(repo), r.stderr
        assert _link(repo, f".claude/skills/{NEW}") == f"../../skills/{NEW}"
        assert not (repo / ".claude" / "skills" / OLD).is_symlink()
        assert (repo / ".claude" / "skills" / NEW / "SKILL.md").is_file()

    def test_the_report_names_what_to_commit(self, tmp_path):
        repo = _consumer(tmp_path)
        r = _doctor(repo)
        assert f"skills/{OLD} -> skills/{NEW}" in r.stderr
        assert "git add -A --" in r.stderr
        for rel in (f"skills/{OLD}", f"skills/{NEW}", f".claude/skills/{OLD}"):
            assert rel in r.stderr

    def test_the_named_paths_commit_cleanly(self, tmp_path):
        """The printed command is the commit: after it, the tree is clean."""
        repo = _consumer(tmp_path)
        r = _doctor(repo)
        cmd = next(
            line.split("commit it: ", 1)[1]
            for line in r.stderr.splitlines()
            if "commit it: " in line
        )
        subprocess.run(cmd, shell=True, cwd=repo, check=True, env=_clean_env())
        status = subprocess.run(
            ["git", "status", "--porcelain", "--", "skills", ".claude"],
            cwd=repo,
            capture_output=True,
            text=True,
            env=_clean_env(),
        ).stdout
        staged = subprocess.run(
            ["git", "diff", "--cached", "--name-status"],
            cwd=repo,
            capture_output=True,
            text=True,
            env=_clean_env(),
        ).stdout
        assert status.strip() and all(line[0] != "?" for line in status.splitlines())
        assert f"skills/{NEW}" in staged and f"skills/{OLD}" in staged

    def test_a_healthy_rerun_is_silent(self, tmp_path):
        repo = _consumer(tmp_path)
        _doctor(repo)
        r = _doctor(repo)
        assert r.returncode == 0
        assert "retired" not in r.stderr, r.stderr

    def test_without_claude_skills(self, tmp_path):
        repo = _consumer(tmp_path, claude=False)
        r = _doctor(repo)
        assert r.returncode == 0, r.stderr
        assert _repointed(repo)

    def test_a_claude_skills_dir_symlink_is_left_to_the_skills_link(self, tmp_path):
        """`.claude/skills -> ../skills` (this repo's own shape): repointing
        skills/ is all there is to do."""
        repo = _consumer(tmp_path, claude=False)
        (repo / ".claude").mkdir()
        os.symlink("../skills", repo / ".claude" / "skills")
        r = _doctor(repo)
        assert r.returncode == 0, r.stderr
        assert _repointed(repo)
        assert _link(repo, ".claude/skills") == "../skills"

    def test_the_new_skill_already_linked_just_drops_the_old(self, tmp_path):
        repo = _consumer(tmp_path)
        os.symlink(NEW_TARGET, repo / "skills" / NEW)
        os.symlink(f"../../skills/{NEW}", repo / ".claude" / "skills" / NEW)
        r = _doctor(repo)
        assert r.returncode == 0, r.stderr
        assert _repointed(repo)
        assert not (repo / ".claude" / "skills" / OLD).is_symlink()


def _printed(r, marker: str) -> str:
    """The command after `marker` on the doctor's stderr."""
    return next(
        line.split(marker, 1)[1] for line in r.stderr.splitlines() if marker in line
    )


def _porcelain(repo: Path) -> str:
    return subprocess.run(
        ["git", "status", "--porcelain", "--", "skills", ".claude"],
        cwd=repo,
        capture_output=True,
        text=True,
        env=_clean_env(),
    ).stdout


class TestTheNoticeSaysWhatItIs:
    """#814: the repoint is the adoption, and it sits unstaged in every tree
    the doctor runs in until it is committed. The notice says so, says to
    commit it on its own, and prints the undo for every run until then, so a
    `git commit -a` cannot sweep it into unrelated work."""

    def test_it_says_the_change_is_the_adoption_committed_alone(self, tmp_path):
        repo = _consumer(tmp_path)
        r = _doctor(repo)
        assert r.returncode == 0, r.stderr
        assert "adoption" in r.stderr, r.stderr
        assert "alone" in r.stderr, r.stderr
        assert "git commit -a" in r.stderr, r.stderr

    def test_the_printed_undo_restores_the_tree(self, tmp_path):
        repo = _consumer(tmp_path)
        r = _doctor(repo)
        assert _porcelain(repo).strip(), r.stderr
        cmd = _printed(r, "undo it: ")
        subprocess.run(cmd, shell=True, cwd=repo, check=True, env=_clean_env())
        assert _porcelain(repo) == ""
        assert _link(repo, f"skills/{OLD}") == OLD_TARGET
        assert _link(repo, f".claude/skills/{OLD}") == f"../../skills/{OLD}"

    def test_the_undo_when_the_new_skill_was_already_linked(self, tmp_path):
        """Only deletions to restore: nothing new to remove."""
        repo = _consumer(tmp_path)
        os.symlink(NEW_TARGET, repo / "skills" / NEW)
        os.symlink(f"../../skills/{NEW}", repo / ".claude" / "skills" / NEW)
        _git(repo, "add", "skills", ".claude")
        _git(repo, "commit", "-q", "-m", "link new")
        r = _doctor(repo)
        cmd = _printed(r, "undo it: ")
        assert "rm " not in cmd, cmd
        subprocess.run(cmd, shell=True, cwd=repo, check=True, env=_clean_env())
        assert _porcelain(repo) == ""

    def test_check_only_prints_neither_command(self, tmp_path):
        repo = _consumer(tmp_path)
        r = _doctor(repo, "--check-only")
        assert "commit it: " not in r.stderr
        assert "undo it: " not in r.stderr


class TestTheUndoReadsGit:
    """CR 5166–5168: the undo is built from what git tracks, not from what
    the run created, so a map's order, an ignored `.claude/skills/` and pairs
    that cancel all leave the tree as it was and the exit code at 0."""

    def _chain(self, tmp_path, names, map_text, ignore_claude=False):
        repo = tmp_path / "repo"
        repo.mkdir()
        _git(repo, "init", "-q", "-b", "main")
        _git(repo, "config", "user.email", "t@example.com")
        _git(repo, "config", "user.name", "t")
        for n in ("a", "b", "c"):
            _vendor_skill(repo, n)
        (repo / "skills-vendor" / VENDOR / "retired-skills").write_text(map_text)
        (repo / "skills").mkdir()
        (repo / ".claude" / "skills").mkdir(parents=True)
        for n in names:
            os.symlink(f"../skills-vendor/{VENDOR}/skills/{n}", repo / "skills" / n)
            os.symlink(f"../../skills/{n}", repo / ".claude" / "skills" / n)
        if ignore_claude:
            (repo / ".gitignore").write_text(".claude/skills/\n")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-q", "-m", "consumer")
        return repo

    def test_a_map_listing_the_chain_backwards(self, tmp_path):
        """`b c` before `a b`: b is deleted, then created again. It was
        tracked, so the undo restores it; removing it would delete it."""
        repo = self._chain(tmp_path, ["a", "b"], "b c\na b\n")
        r = _doctor(repo)
        assert r.returncode == 0, r.stderr
        subprocess.run(
            _printed(r, "undo it: "), shell=True, cwd=repo, check=True, env=_clean_env()
        )
        assert _porcelain(repo) == ""

    def test_an_ignored_claude_side(self, tmp_path):
        """git knows no `.claude/skills/` path, so neither command names one."""
        repo = self._chain(tmp_path, ["a"], "a b\n", ignore_claude=True)
        r = _doctor(repo)
        assert r.returncode == 0, r.stderr
        undo = _printed(r, "undo it: ")
        assert ".claude/skills/" not in _printed(r, "commit it: ")
        subprocess.run(undo, shell=True, cwd=repo, check=True, env=_clean_env())
        assert _porcelain(repo) == ""
        assert "no undo brings back: .claude/skills/a" in r.stderr, r.stderr

    def test_pairs_that_cancel_keep_the_exit_code(self, tmp_path):
        repo = self._chain(tmp_path, ["a"], "a b\nb a\n")
        r = _doctor(repo)
        assert r.returncode == 0, r.stderr
        assert "unbound variable" not in r.stderr
        # skills/b was created and deleted within the run: never there.
        assert "no undo brings back" not in r.stderr, r.stderr


class TestBeforeTheScan:
    def test_a_dangling_retired_link_heals_without_an_init(self, tmp_path):
        """Release 2: the vendor deleted OLD, the map still names it."""
        repo = _consumer(tmp_path, old=False)
        r = _doctor(repo)
        assert r.returncode == 0, r.stderr
        assert _repointed(repo)
        assert "initializing submodules" not in r.stderr

    def test_repointed_after_an_init_exposes_the_vendor(self, tmp_path):
        """A fresh worktree: the vendor appears only with the init, so the
        first pass found no map and the post-heal pass must."""
        repo = _consumer(tmp_path, old=False)
        shutil.rmtree(repo / "skills-vendor")
        bin_dir = tmp_path / "bin"
        bin_dir.mkdir()
        real_git = shutil.which("git") or "/usr/bin/git"
        vroot = repo / "skills-vendor" / VENDOR
        (bin_dir / "git").write_text(
            "#!/usr/bin/env bash\n"
            'if [ "$1" = "submodule" ] && [ "$2" = "update" ]; then\n'
            f'  mkdir -p "{vroot}/skills/{NEW}"\n'
            f'  printf -- "---\\nname: {NEW}\\n---\\n" > "{vroot}/skills/{NEW}/SKILL.md"\n'
            f'  printf "{OLD} {NEW}\\n" > "{vroot}/retired-skills"\n'
            "  exit 0\n"
            "fi\n"
            f'exec {real_git} "$@"\n'
        )
        (bin_dir / "git").chmod(0o755)
        r = _doctor(repo, path_prefix=bin_dir)
        assert r.returncode == 0, r.stderr
        assert _repointed(repo), r.stderr


class TestHeld:
    def test_a_tracked_reference_holds_the_link(self, tmp_path):
        repo = _consumer(tmp_path)
        _track(
            repo,
            "scripts/pre-ship.sh",
            f'DELEGATE="skills/{OLD}/scripts/pre-ship.sh"\n',
        )
        r = _doctor(repo)
        assert r.returncode == 0, r.stderr
        assert _link(repo, f"skills/{OLD}") == OLD_TARGET
        assert not (repo / "skills" / NEW).exists()
        assert "scripts/pre-ship.sh" in r.stderr
        # CR 1403: the report is where a consumer meets the rule.
        assert "managing-skills/references/the-doctor.md" in r.stderr

    def test_an_uncommitted_edit_releases_it(self, tmp_path):
        """git grep reads the working tree: fixing the reference is enough."""
        repo = _consumer(tmp_path)
        _track(repo, "AGENTS.md", f"run skills/{OLD}/scripts/pre-ship.sh\n")
        (repo / "AGENTS.md").write_text(f"run skills/{NEW}/scripts/pre-ship.sh\n")
        r = _doctor(repo)
        assert _repointed(repo), r.stderr

    def test_the_doctors_own_copy_does_not_hold(self, tmp_path):
        repo = _consumer(tmp_path)
        _track(repo, ".skills/doctor.sh", f"# once: skills/{OLD}/scripts/x.sh\n")
        r = _doctor(repo)
        assert _repointed(repo), r.stderr

    def test_a_dangling_link_is_repointed_despite_references(self, tmp_path):
        repo = _consumer(tmp_path, old=False)
        _track(repo, "AGENTS.md", f"run skills/{OLD}/scripts/pre-ship.sh\n")
        r = _doctor(repo)
        assert r.returncode == 0, r.stderr
        assert _repointed(repo)
        assert "AGENTS.md" in r.stderr
        # CR 1399: it was repointed, so it is reported with the repointed
        # ones, not under "not repointed".
        assert "not repointed" not in r.stderr, r.stderr
        done = r.stderr.split("repointed skills their vendor retired:", 1)[1]
        assert "AGENTS.md" in done.split("commit it:", 1)[0]

    def test_an_override_directory_is_reported_not_rewritten(self, tmp_path):
        repo = _consumer(tmp_path)
        os.unlink(repo / "skills" / OLD)
        (repo / "skills" / OLD).mkdir()
        (repo / "skills" / OLD / "SKILL.md").write_text(
            f"---\nname: {OLD}\nmetadata:\n  overrides: {VENDOR}/{OLD}\n---\n"
        )
        r = _doctor(repo)
        assert r.returncode == 0, r.stderr
        assert (repo / "skills" / OLD / "SKILL.md").is_file()
        assert not (repo / "skills" / NEW).exists()
        assert f"skills/{OLD}" in r.stderr and "directory" in r.stderr

    def test_a_local_new_skill_is_not_clobbered(self, tmp_path):
        repo = _consumer(tmp_path)
        (repo / "skills" / NEW).mkdir()
        (repo / "skills" / NEW / "SKILL.md").write_text("local\n")
        r = _doctor(repo)
        assert r.returncode == 0, r.stderr
        assert _link(repo, f"skills/{OLD}") == OLD_TARGET
        assert (repo / "skills" / NEW / "SKILL.md").read_text() == "local\n"
        assert f"skills/{NEW}" in r.stderr

    def test_a_blocked_claude_side_holds_both_links(self, tmp_path):
        """CR 1398: moving skills/<old> first and finding .claude/skills/<new>
        in the way left .claude/skills/<old> pointing at nothing."""
        repo = _consumer(tmp_path)
        (repo / ".claude" / "skills" / NEW).mkdir()
        r = _doctor(repo)
        assert r.returncode == 0, r.stderr
        assert _link(repo, f"skills/{OLD}") == OLD_TARGET
        assert not (repo / "skills" / NEW).exists()
        assert (repo / ".claude" / "skills" / OLD / "SKILL.md").is_file()
        assert f".claude/skills/{NEW}" in r.stderr

    def test_a_failed_reference_search_holds_and_says_why(self, tmp_path):
        """CR 1402: an unread reference is not taken for none, and git's own
        message reaches the operator, not just its exit code."""
        repo = _consumer(tmp_path)
        bin_dir = tmp_path / "bin"
        bin_dir.mkdir()
        real_git = shutil.which("git") or "/usr/bin/git"
        (bin_dir / "git").write_text(
            "#!/usr/bin/env bash\n"
            'if [ "$1" = "grep" ]; then echo "fatal: index file corrupt" >&2; exit 128; fi\n'
            f'exec {real_git} "$@"\n'
        )
        (bin_dir / "git").chmod(0o755)
        r = _doctor(repo, path_prefix=bin_dir)
        assert r.returncode == 0, r.stderr
        assert _link(repo, f"skills/{OLD}") == OLD_TARGET
        assert "exit 128" in r.stderr and "index file corrupt" in r.stderr

    def test_another_vendors_skill_of_that_name_is_left_alone(self, tmp_path):
        repo = _consumer(tmp_path)
        other = repo / "skills-vendor" / "other-skills" / "skills" / OLD
        other.mkdir(parents=True)
        (other / "SKILL.md").write_text("x\n")
        os.unlink(repo / "skills" / OLD)
        os.symlink(f"../skills-vendor/other-skills/skills/{OLD}", repo / "skills" / OLD)
        r = _doctor(repo)
        assert r.returncode == 0, r.stderr
        assert _link(repo, f"skills/{OLD}").endswith(f"other-skills/skills/{OLD}")
        assert "retired" not in r.stderr, r.stderr

    def test_a_malformed_line_is_reported_and_the_rest_applied(self, tmp_path):
        repo = _consumer(
            tmp_path,
            map_text=f"# comment\nBad_Name {NEW}\n{OLD} {NEW}  # trailing\n",
        )
        r = _doctor(repo)
        assert r.returncode == 0, r.stderr
        assert _repointed(repo)
        assert "Bad_Name" in r.stderr


class TestCheckOnly:
    def test_nothing_changes_and_it_says_what_it_would_do(self, tmp_path):
        repo = _consumer(tmp_path)
        r = _doctor(repo, "--check-only")
        assert r.returncode == 0, r.stderr
        assert _link(repo, f"skills/{OLD}") == OLD_TARGET
        assert not (repo / "skills" / NEW).exists()
        assert "would repoint" in r.stderr


class TestADoctorThatPredatesTheMap:
    def test_it_repoints_on_the_run_after_it_syncs(self, tmp_path):
        """The plan's ordering risk (#537): a consumer whose installed doctor
        has no map support. Its first run syncs the new doctor and leaves the
        link — which still resolves, since release 1 keeps OLD — and the next
        run repoints. The doctor ships with the map in release 1 so that this
        lag ends before release 2 deletes anything."""
        repo = _consumer(tmp_path)
        scripts = repo / "skills-vendor" / VENDOR / "skills" / "managing-skills"
        (scripts / "scripts").mkdir(parents=True)
        shutil.copy2(DOCTOR, scripts / "scripts" / "doctor.sh")
        shutil.copy2(INSTALLER, scripts / "scripts" / "install-doctor.sh")
        text = DOCTOR.read_text()
        assert text.count("\nrepoint_retired\n") == 1
        assert text.count("|| repoint_retired\n") == 1
        old = text.replace("\nrepoint_retired\n", "\n:\n").replace(
            "|| repoint_retired\n", "|| :\n"
        )
        installed = repo / ".skills" / "doctor.sh"
        installed.parent.mkdir()
        installed.write_text(old)
        installed.chmod(0o755)

        first = _doctor(repo, doctor=installed)
        assert first.returncode == 0, first.stderr
        assert "refreshed .skills/doctor.sh" in first.stderr
        assert _link(repo, f"skills/{OLD}") == OLD_TARGET
        assert (repo / "skills" / OLD / "SKILL.md").is_file()

        second = _doctor(repo, doctor=installed)
        assert second.returncode == 0, second.stderr
        assert _repointed(repo), second.stderr


class TestTheReviewFoldsBothLinkedConsumers:
    """#536: processor and provisioner link both `reviewing-code` and
    `reviewing-code-python-fastapi`. With the fold's map line, the doctor
    must drop the variant's links rather than repoint them: repointing would
    leave a `reviewing-code-python-fastapi` directory whose SKILL.md is named
    `reviewing-code`, a second discovery entry for one skill. The pair comes
    from this repo's own map, so a line that changed would fail here."""

    OLD_R, NEW_R = "reviewing-code-python-fastapi", "reviewing-code"

    def test_the_variant_links_are_dropped(self, tmp_path):
        line = next(
            ln
            for ln in (REPO_ROOT / "retired-skills").read_text().splitlines()
            if ln.split("#", 1)[0].split()[:1] == [self.OLD_R]
        )
        assert line.split() == [self.OLD_R, self.NEW_R]
        repo = tmp_path / "repo"
        repo.mkdir()
        _git(repo, "init", "-q", "-b", "main")
        _git(repo, "config", "user.email", "t@example.com")
        _git(repo, "config", "user.name", "t")
        vendor = repo / "skills-vendor" / VENDOR
        for name in (self.OLD_R, self.NEW_R):
            _vendor_skill(repo, name)
        (vendor / "retired-skills").write_text(line + "\n")
        (repo / "skills").mkdir()
        (repo / ".claude" / "skills").mkdir(parents=True)
        for name in (self.OLD_R, self.NEW_R):
            os.symlink(
                f"../skills-vendor/{VENDOR}/skills/{name}", repo / "skills" / name
            )
            os.symlink(f"../../skills/{name}", repo / ".claude" / "skills" / name)
        (repo / "README.md").write_text("consumer\n")
        _git(repo, "add", "README.md", "skills", ".claude")
        _git(repo, "commit", "-q", "-m", "consumer")

        r = _doctor(repo)
        assert r.returncode == 0, r.stderr
        for side in ("skills", ".claude/skills"):
            assert not (repo / side / self.OLD_R).is_symlink(), r.stderr
            assert not (repo / side / self.OLD_R).exists(), r.stderr
        assert _link(repo, f"skills/{self.NEW_R}") == (
            f"../skills-vendor/{VENDOR}/skills/{self.NEW_R}"
        )
        assert (
            _link(repo, f".claude/skills/{self.NEW_R}") == f"../../skills/{self.NEW_R}"
        )
        assert "already links" in r.stderr, r.stderr
