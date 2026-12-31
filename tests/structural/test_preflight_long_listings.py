"""preflight's `claude` listings are read whole, however long they are (#963).

Under `set -o pipefail`, `producer | grep -q` loses a match: grep exits at the
first one, a producer still writing dies of SIGPIPE, the pipeline fails, and
"found" reads as "not found". It needs more output after the match than a pipe
holds, so every stub elsewhere in the suite, a few lines each, passes either
way. These listings put the match first and far more than a pipe's 64 KiB
after it.

shellcheck's SC2337 holds the shape across every script; this holds what the
operator reads.
"""

from pathlib import Path

import pytest

from .test_socraticode_claude_age import _run, _stub_bin
from .test_socraticode_node_gate import requires_bash

# About 400 KB: several pipes' worth, so the producer is always still writing.
FILLER_LINES = 8000
FILLER = "another-marketplace-entry-with-a-long-description"

REGISTERED = "Marketplace 'socraticode' registered"
NOT_REGISTERED = "Marketplace 'socraticode' not registered"
CONNECTED = "Plugin MCP server connected"
DUPLICATE = "Duplicate config: a standalone 'socraticode' server"


def _claude(
    binv: Path, *, markets: str = "", servers: str = "", markets_rc: int = 0
) -> None:
    """A `claude` whose two listings are `<first lines>` then the filler.

    awk writes the filler: one process that meets SIGPIPE as the real CLI would,
    where a shell loop of `echo` builtins could report the error and carry on.
    """
    filler = (
        f"awk 'BEGIN {{ for (i = 0; i < {FILLER_LINES}; i++) print \"{FILLER}\", i }}'"
    )
    (binv / "claude").write_text(
        "#!/bin/sh\n"
        'case "$*" in\n'
        "  --version) echo '2.1.278 (Claude Code)' ;;\n"
        f"  'plugin marketplace list') printf '%b' '{markets}'; {filler} || exit; "
        f"exit {markets_rc} ;;\n"
        f"  'mcp list') printf '%b' '{servers}'; {filler} ;;\n"
        "esac\n"
    )
    (binv / "claude").chmod(0o755)


@requires_bash
class TestALongListingWithTheMatchFirst:
    def test_the_marketplace_is_found(self, tmp_path: Path) -> None:
        binv = _stub_bin(tmp_path, claude="2.1.278")
        _claude(binv, markets="socraticode\\n")
        out = _run(tmp_path, binv).stdout
        assert REGISTERED in out and NOT_REGISTERED not in out, (
            "the marketplace is the listing's first line and preflight said it "
            f"is not registered (#963):\n{out}"
        )

    def test_the_plugin_server_and_the_duplicate_are_found(
        self, tmp_path: Path
    ) -> None:
        binv = _stub_bin(tmp_path, claude="2.1.278")
        _claude(
            binv,
            servers=(
                "socraticode: npx -y socraticode - Connected\\n"
                "plugin:socraticode:socraticode: npx - Connected\\n"
            ),
        )
        out = _run(tmp_path, binv).stdout
        assert CONNECTED in out, out
        assert DUPLICATE in out, out


@requires_bash
class TestWhatDidNotChange:
    @pytest.mark.parametrize(
        ("markets", "rc"),
        [("", 0), ("socraticode\\n", 1)],
        ids=["absent", "listing-failed"],
    )
    def test_it_still_reads_as_not_registered(
        self, tmp_path: Path, markets: str, rc: int
    ) -> None:
        """An absent marketplace, and a listing that printed it but failed."""
        binv = _stub_bin(tmp_path, claude="2.1.278")
        _claude(binv, markets=markets, markets_rc=rc)
        out = _run(tmp_path, binv).stdout
        assert NOT_REGISTERED in out, out
