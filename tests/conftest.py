"""Session-wide test setup shared by every directory under tests/."""

import sys

import pytest

from tests.utils import unsigned_git

_ISOLATION = None
_CHANGED: list[str] = []


def pytest_configure(config):
    """Fixture commits must not sign with the caller's config (#546), and get a
    test identity instead of the caller's (#759)."""
    global _ISOLATION
    _ISOLATION = unsigned_git.isolate()


def pytest_sessionfinish(session, exitstatus):
    """A session that changed the real global git config fails, whatever its
    tests said (#759). Only the session that isolated checks: xdist workers
    and nested runs inherit the mirror and leave it to their parent. A
    status that already failed is kept (CR 4156): 2-5 say more than 1 does,
    and structural-tests.sh passes 5, nothing collected, through as its own."""
    _CHANGED[:] = unsigned_git.changes(_ISOLATION)
    if not _CHANGED:
        return
    if session.exitstatus == pytest.ExitCode.OK:
        session.exitstatus = pytest.ExitCode.TESTS_FAILED
    if session.config.pluginmanager.get_plugin("terminalreporter") is None:
        print("\n".join(_report()), file=sys.stderr)


def pytest_terminal_summary(terminalreporter):
    if _CHANGED:
        for line in _report():
            terminalreporter.write_line(line, red=True)


def _report() -> list[str]:
    return [
        "",
        "GLOBAL GIT CONFIG CHANGED during this test session (#759).",
        *_CHANGED,
        "The suite points HOME at a mirror so that no test writes the real",
        "global config. Either a test went past the mirror, or another process",
        "on this machine (another session, the operator, gh auth setup-git)",
        "wrote it while the suite ran: a clean re-run tells the two apart. If",
        "the change isn't yours, put back what it changed: every commit made",
        "under a changed identity carries it.",
    ]


def pytest_unconfigure(config):
    unsigned_git.restore(_ISOLATION)
