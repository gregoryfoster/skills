"""init-socraticode: the user-scope usage-telemetry block (#574 part 2).

CannObserv/index#34 piloted Claude Code's OpenTelemetry export on one host
(2026-11-23 to 2026-12-03, VS Code extension 2.1.330 to 2.1.334) and posted the
confirmed block to #574. `references/usage-telemetry.md` carries it, and these
tests hold the parts a later edit could drop without anyone noticing:

- **the scope.** Claude Code ignores `OTEL_*` exporter variables in repo
  settings, so the block belongs in `~/.claude/settings.json`'s `env`, and a
  reader told to put it in the repo would export nothing;
- **the content gates.** All four stay unset. Setting one exports what a
  session reads and writes, which counting usage does not need;
- **the account switch** and the identity fields that have no client switch;
- **the placeholders.** The skill is global, so the block names no host.

The opt-in is the cohort's, per user and per host, so a run of the skill never
raises it: the one mention is SKILL.md's link from Phase 2, and the completion
table carries no row for it.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
SKILL = REPO_ROOT / "skills" / "init-socraticode"
SKILL_MD = SKILL / "SKILL.md"
DOC = SKILL / "references" / "usage-telemetry.md"

CONTENT_GATES = (
    "OTEL_LOG_USER_PROMPTS",
    "OTEL_LOG_ASSISTANT_RESPONSES",
    "OTEL_LOG_TOOL_CONTENT",
    "OTEL_LOG_RAW_API_BODIES",
)
NO_CLIENT_SWITCH = ("user.email", "organization.id", "user.id", "terminal.type")


def _flat(path: Path) -> str:
    return " ".join(path.read_text().split())


def _block() -> dict[str, str]:
    fences = re.findall(r"```json\n(.*?)```", DOC.read_text(), re.S)
    assert len(fences) == 1, f"one json block, the one a reader copies: {fences}"
    env = json.loads(fences[0])["env"]
    assert all(isinstance(v, str) for v in env.values()), (
        f"settings env values are strings: {env}"
    )
    return env


def _section(text: str, start: str, end: str) -> str:
    i = text.index(start)
    return text[i : text.index(end, i + len(start))]


class TestTheScope:
    def test_the_doc_names_the_user_settings_env(self) -> None:
        flat = _flat(DOC)
        assert "`~/.claude/settings.json`, as that file's `env`" in flat, flat
        assert "never goes in a repo's `.claude/settings.json`" in flat, flat
        assert "ignores `OTEL_*` exporter variables in repo settings" in flat, flat

    def test_skill_md_links_it_from_phase_2_only(self) -> None:
        flat = _flat(SKILL_MD)
        link = "(references/usage-telemetry.md)"
        assert flat.count(link) == 1, "one link, and nowhere else"
        phase2 = _section(flat, "### Phase 2", "### Phase 3")
        assert link in phase2, phase2
        assert "user-scope" in phase2 and "never in repo settings" in phase2, phase2

    def test_the_completion_report_does_not_raise_it(self) -> None:
        report = _section(_flat(SKILL_MD), "Present a completion table:", "## Re-run")
        assert "telemetry" not in report.lower(), report


class TestTheContentGatesStayUnset:
    def test_each_gate_is_named_unset(self) -> None:
        gates = _section(_flat(DOC), "**The content gates stay unset:**", "- **")
        for gate in CONTENT_GATES:
            assert f"`{gate}`" in gates, gate

    def test_no_gate_is_in_the_block(self) -> None:
        env = _block()
        for gate in CONTENT_GATES:
            assert gate not in env, f"{gate} must stay unset: {env}"


class TestTheBlock:
    def test_account_ids_stay_on_the_client(self) -> None:
        assert _block()["OTEL_METRICS_INCLUDE_ACCOUNT_UUID"] == "false"

    def test_the_fields_with_no_switch_are_named(self) -> None:
        flat = _flat(DOC)
        for field in NO_CLIENT_SWITCH:
            assert f"`{field}`" in flat, field
        assert "the collector must drop them" in flat, flat

    def test_the_protocol_is_explicit(self) -> None:
        assert _block()["OTEL_EXPORTER_OTLP_PROTOCOL"] == "http/protobuf"

    def test_tool_details_tell_socraticode_apart(self) -> None:
        assert _block()["OTEL_LOG_TOOL_DETAILS"] == "1"
        flat = _flat(DOC)
        assert "`mcp_server_name`, never by `tool_name`" in flat, flat
        assert "`plugin_socraticode_socraticode`" in flat, flat

    def test_it_names_no_host(self) -> None:
        env = _block()
        assert env["OTEL_EXPORTER_OTLP_ENDPOINT"] == "http://<collector-host>:4318"
        assert env["OTEL_RESOURCE_ATTRIBUTES"] == "cohort.host=<vm>"


class TestTheRolloutNotes:
    def test_each_is_kept(self) -> None:
        flat = _flat(DOC)
        for needle in (
            "Reload the editor window",
            "2.1.310 or later is needed for `agent_id`",
            "`full_command`",
            "not the CLI",
        ):
            assert needle in flat, needle
