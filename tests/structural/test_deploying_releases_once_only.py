"""deploying-releases' install.sh names a once-only test that lags its asset (#805).

A once-only file (a test the set ships, the core's hooks template) is written
when absent and never overwritten, since the consumer may extend it. So a test
that changes within a version never reaches a consumer through an install, and
``--check`` read ``current`` while broker's copy was 76 lines behind (broker#200).

The state and the exit code stay as they were. A copy that differs may be the
consumer's own. Under ``--check``, and on every install that leaves the set in
place, a stderr line names each once-only test that is absent or differs from
its asset. ``assets/once-only.sha256`` lists every copy the skill has shipped,
so that line can say which case applies: an older shipped copy is deleted and
re-installed, and anything else holds the consumer's edits and is merged by
hand. Only the files that list names are compared: the core's hooks template
and the harness's starter test are the consumer's to fill in, so they would
always differ, and are never compared (CR 5116). Portable: runs on macOS too.
"""

from __future__ import annotations

import hashlib
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.structural.deploying_releases_rig import INSTALL, SKILL, clean_env

ASSETS = SKILL / "assets"
SHIPPED = ASSETS / "once-only.sha256"

#: Each mode's compared once-only tests: (asset under assets/, path in the repo).
ONCE = {
    "co-pypi": [
        ("co-pypi/test_co_pypi.py", "tests/test_co_pypi.py"),
        ("co-pypi/test_co_pypi_wheels.py", "tests/test_co_pypi_wheels.py"),
        ("co-pypi/test_co_pypi_closure_diff.py", "tests/test_co_pypi_closure_diff.py"),
    ],
    "drift": [("drift/test_deploy_drift.py", "tests/deploy/test_deploy_drift.py")],
}
#: A starter test, written once for the repo to fill in, so never compared.
STARTER = ("harness/test_deploy_hooks.py", "tests/deploy/test_deploy_hooks.py")
#: Each mode's first marked file, whose line 2 is the set's version.
FIRST = {
    "co-pypi": "co-pypi/co-pypi.sh",
    "drift": "drift/deploy_drift.py",
    "harness": "harness/deploy_harness.py",
}
CASES = [(mode, asset, dest) for mode, pairs in ONCE.items() for asset, dest in pairs]
IDS = [Path(asset).name for _, asset, _ in CASES]


def version(mode: str) -> str:
    line = (ASSETS / FIRST[mode]).read_text().splitlines()[1]
    return re.search(r"version (\d+)$", line).group(1)


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def install(repo: Path, mode: str, *args: str, script: Path = INSTALL):
    return subprocess.run(
        ["bash", str(script), "--repo", str(repo), f"--{mode}", *args],
        capture_output=True,
        text=True,
        env=clean_env(),
        timeout=60,
    )


@pytest.fixture
def repo(tmp_path) -> Path:
    path = tmp_path / "repo"
    path.mkdir()
    subprocess.run(["git", "init", "-q", str(path)], check=True, env=clean_env())
    return path


def lines_naming(stderr: str, dest: str) -> list[str]:
    return [ln for ln in stderr.splitlines() if dest in ln]


@pytest.mark.parametrize(("mode", "asset", "dest"), CASES, ids=IDS)
class TestALaggingTest:
    def test_an_older_shipped_copy_is_named_with_delete_and_reinstall(
        self, repo, tmp_path, mode, asset, dest
    ):
        """A copy the skill once shipped, unedited: safe to replace."""
        skill = tmp_path / "skill"
        shutil.copytree(SKILL / "scripts", skill / "scripts")
        shutil.copytree(ASSETS, skill / "assets")
        older = (ASSETS / asset).read_bytes() + b"# an older shipped copy\n"
        with (skill / "assets" / "once-only.sha256").open("a") as listed:
            listed.write(f"{sha256(older)}  {asset}\n")
        script = skill / "scripts" / "install.sh"
        assert install(repo, mode, script=script).returncode == 0
        (repo / dest).write_bytes(older)
        v = version(mode)
        for args in (["--check"], []):
            result = install(repo, mode, *args, script=script)
            assert result.returncode == 0, result.stderr
            assert result.stdout == f"current\t{v}\t{v}\n"
            named = lines_naming(result.stderr, dest)
            assert len(named) == 1, result.stderr
            assert f"assets/{asset}" in named[0]
            assert "older copy" in named[0] and "unedited" in named[0]
            assert f"delete it and re-run install.sh --{mode}" in named[0]
        assert (repo / dest).read_bytes() == older, "an install never overwrites it"

    def test_a_copy_matching_nothing_shipped_is_named_as_the_repos_edit(
        self, repo, mode, asset, dest
    ):
        """broker's position after #788: its copy differs, and may be its own."""
        assert install(repo, mode).returncode == 0
        edited = (
            ASSETS / asset
        ).read_text() + "\n\ndef test_the_repos_own():\n    pass\n"
        (repo / dest).write_text(edited)
        v = version(mode)
        for args in (["--check"], []):
            result = install(repo, mode, *args)
            assert result.returncode == 0, result.stderr
            assert result.stdout == f"current\t{v}\t{v}\n"
            named = lines_naming(result.stderr, dest)
            assert len(named) == 1, result.stderr
            assert f"assets/{asset}" in named[0]
            assert "matches no copy" in named[0] and "merge" in named[0]
        assert (repo / dest).read_text() == edited

    def test_an_equal_copy_is_not_named(self, repo, mode, asset, dest):
        assert install(repo, mode).returncode == 0
        check = install(repo, mode, "--check")
        assert check.returncode == 0 and check.stderr == "", check.stderr
        again = install(repo, mode)
        assert again.returncode == 0 and not lines_naming(again.stderr, dest)

    def test_an_absent_copy_is_named_by_check_and_written_by_an_install(
        self, repo, mode, asset, dest
    ):
        assert install(repo, mode).returncode == 0
        (repo / dest).unlink()
        v = version(mode)
        check = install(repo, mode, "--check")
        assert check.returncode == 0 and check.stdout == f"current\t{v}\t{v}\n"
        named = lines_naming(check.stderr, dest)
        assert (
            len(named) == 1
            and f"install.sh --{mode} --repo {repo} writes it" in named[0]
        )
        assert not (repo / dest).exists(), "--check writes nothing"
        result = install(repo, mode)
        assert result.returncode == 0
        assert (repo / dest).read_bytes() == (ASSETS / asset).read_bytes()


def test_the_remedy_carries_the_repo_it_was_given(repo):
    """A drift install whose SERVICE_DIR isn't . runs with --repo <release
    root>, so the re-run it names does too (CR 5117)."""
    service = repo / "svc"
    service.mkdir()
    assert install(service, "drift").returncode == 0
    (service / "tests/deploy/test_deploy_drift.py").write_text("# the repo's own\n")
    named = lines_naming(
        install(service, "drift", "--check").stderr, "test_deploy_drift"
    )
    assert f"install.sh --drift --repo {service}" in named[0], named


def test_the_remedy_names_no_repo_when_none_was_given(repo):
    """Run from the repo's root, the re-run is the plain command."""
    assert install(repo, "co-pypi").returncode == 0
    (repo / "tests/test_co_pypi.py").write_text("# the repo's own\n")
    result = subprocess.run(
        ["bash", str(INSTALL), "--co-pypi", "--check"],
        cwd=repo,
        capture_output=True,
        text=True,
        env=clean_env(),
        timeout=60,
    )
    named = lines_naming(result.stderr, "tests/test_co_pypi.py")
    assert "--repo" not in named[0] and "install.sh --co-pypi to take" in named[0]


def test_a_once_only_path_that_is_not_a_file_is_named_as_such(repo):
    """Not a copy of anything: neither an older one nor the repo's edit (CR 5119)."""
    assert install(repo, "co-pypi").returncode == 0
    test = repo / "tests" / "test_co_pypi.py"
    test.unlink()
    test.mkdir()
    result = install(repo, "co-pypi", "--check")
    assert result.returncode == 0
    named = lines_naming(result.stderr, "tests/test_co_pypi.py")
    assert len(named) == 1 and "is not a file" in named[0], result.stderr
    assert len(result.stderr.splitlines()) == 1, "no tool's own error beside it"


def test_a_lagging_test_is_named_after_an_update(repo):
    """An install that updates the set names a test it left behind."""
    assert install(repo, "co-pypi").returncode == 0
    (repo / "scripts" / "co_pypi_token.py").unlink()
    (repo / "tests" / "test_co_pypi.py").write_text("# the repo's own\n")
    result = install(repo, "co-pypi")
    v = version("co-pypi")
    assert result.returncode == 0 and result.stdout == f"updated\t{v}\t{v}\n"
    assert len(lines_naming(result.stderr, "tests/test_co_pypi.py")) == 1


@pytest.mark.parametrize("mode", list(ONCE))
def test_check_with_none_of_the_set_names_no_test(repo, mode):
    """``missing`` already says to install: a line per test would be noise."""
    result = install(repo, mode, "--check")
    assert result.returncode == 1 and result.stdout.startswith("missing\t")
    for _, dest in ONCE[mode]:
        assert not lines_naming(result.stderr, dest), result.stderr


def test_a_refused_install_names_no_test(repo):
    """A refusal changes nothing, so it has nothing to say about the tests."""
    (repo / "scripts").mkdir()
    (repo / "scripts" / "co-pypi.sh").write_text("#!/usr/bin/env bash\n")
    (repo / "tests").mkdir()
    (repo / "tests" / "test_co_pypi.py").write_text("# the repo's own\n")
    result = install(repo, "co-pypi")
    assert result.returncode == 2 and not lines_naming(result.stderr, "tests/test_")


@pytest.mark.parametrize("args", [["--check"], []], ids=["check", "install"])
def test_the_harness_starter_is_never_compared(repo, args):
    """The repo writes its cases into it (CR 5116): a line would fire forever."""
    assert install(repo, "harness").returncode == 0
    (repo / STARTER[1]).write_text("# the repo's own cases\n")
    result = install(repo, "harness", *args)
    assert result.returncode == 0 and not lines_naming(result.stderr, STARTER[1])


def test_the_hooks_template_is_never_compared(repo):
    """The core's once-only file is the consumer's to fill in."""
    core = ["bash", str(INSTALL), "--repo", str(repo)]
    assert subprocess.run(core, capture_output=True, env=clean_env()).returncode == 0
    (repo / "scripts" / "deploy_hooks.sh").write_text("PROJECT=mine\n")
    check = subprocess.run(
        [*core, "--check"], capture_output=True, text=True, env=clean_env()
    )
    assert check.returncode == 0 and check.stderr == "", check.stderr


class TestTheShippedList:
    def entries(self) -> list[tuple[str, str]]:
        out = []
        for line in SHIPPED.read_text().splitlines():
            if not line.strip() or line.startswith("#"):
                continue
            match = re.fullmatch(r"([0-9a-f]{64})  (\S+)", line)
            assert match, f"once-only.sha256: not '<sha256>  <asset>': {line!r}"
            out.append((match.group(1), match.group(2)))
        return out

    @pytest.mark.parametrize(("mode", "asset", "dest"), CASES, ids=IDS)
    def test_each_test_assets_current_copy_is_listed(self, mode, asset, dest):
        """A changed test asset adds its digest here, or a consumer holding the
        new copy is later told it holds its own edits."""
        digest = sha256((ASSETS / asset).read_bytes())
        assert (digest, asset) in self.entries(), (
            f"assets/{asset} changed: append to assets/once-only.sha256:\n"
            f"{digest}  {asset}"
        )

    def test_it_lists_only_the_once_only_tests_and_no_line_twice(self):
        entries = self.entries()
        assert len(entries) == len(set(entries))
        assert {asset for _, asset in entries} == {asset for _, asset, _ in CASES}

    def test_the_once_only_tests_are_install_shs_own(self):
        """The test's table is install.sh's, so a new once-only test reaches both."""
        named = set(
            re.findall(r'"\$ASSETS/([\w./-]+/test_\w+\.py)"', INSTALL.read_text())
        )
        assert named == {asset for _, asset, _ in CASES} | {STARTER[0]}
