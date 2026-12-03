# Usage telemetry: a user-scope opt-in

A cohort that counts how its agents use SocratiCode can turn on Claude Code's
own OpenTelemetry export on every host where sessions run. It is optional, and
it is the cohort's choice, not the repo's. A run of this skill neither sets it
nor checks it.

What follows was confirmed by a pilot on one host from 2026-11-23 to
2026-12-03, on the VS Code extension 2.1.330 to 2.1.334 (CannObserv/index#34,
posted to [#574](https://github.com/gregoryfoster/skills/issues/574)).

## The block

It goes in `~/.claude/settings.json`, as that file's `env`. It never goes in a
repo's `.claude/settings.json` or `settings.local.json`, because Claude Code
ignores `OTEL_*` exporter variables in repo settings. If the file already has
an `env`, add these keys to it.

```json
{
  "env": {
    "CLAUDE_CODE_ENABLE_TELEMETRY": "1",
    "OTEL_LOGS_EXPORTER": "otlp",
    "OTEL_METRICS_EXPORTER": "otlp",
    "OTEL_METRIC_EXPORT_INTERVAL": "300000",
    "OTEL_EXPORTER_OTLP_PROTOCOL": "http/protobuf",
    "OTEL_EXPORTER_OTLP_ENDPOINT": "http://<collector-host>:4318",
    "OTEL_LOG_TOOL_DETAILS": "1",
    "OTEL_METRICS_INCLUDE_REPOSITORY": "true",
    "OTEL_METRICS_INCLUDE_VERSION": "true",
    "OTEL_METRICS_INCLUDE_ACCOUNT_UUID": "false",
    "OTEL_RESOURCE_ATTRIBUTES": "cohort.host=<vm>"
  }
}
```

Replace `<collector-host>` with the cohort's OTLP collector, and `<vm>` with
this host's name, so records can be split by host.

## What leaves the client

- **The content gates stay unset:** `OTEL_LOG_USER_PROMPTS`,
  `OTEL_LOG_ASSISTANT_RESPONSES`, `OTEL_LOG_TOOL_CONTENT` and
  `OTEL_LOG_RAW_API_BODIES`. Each one exports what a session reads and writes,
  not how it worked. Counting usage needs none of them.
- **Account IDs stay on the client:** `OTEL_METRICS_INCLUDE_ACCOUNT_UUID` is
  `false`. `user.email`, `organization.id`, `user.id` and `terminal.type` have
  no client switch, so the collector must drop them.
- **SocratiCode calls are told apart by `mcp_server_name`, never by
  `tool_name`.** Every MCP call reports `tool_name` as `mcp_tool`, with or
  without `OTEL_LOG_TOOL_DETAILS=1`. The flag adds `tool_parameters`
  (`{"mcp_server_name":…,"mcp_tool_name":…}`) and `tool_input`. The server is
  `plugin_socraticode_socraticode`, or `socraticode` for a standalone entry.
- **The client cuts some Bash `tool_input` short,** by no documented rule. In
  the pilot, 333 of 886 Bash records were cut, to at most 141 characters of
  command. Read the command from `tool_parameters`' `full_command` instead.

## Turning it on

- **Keep the protocol explicit.** `http/protobuf` became the default for an
  `http://` endpoint only in 2.1.323. The pilot confirmed its exports were
  `application/x-protobuf` on the wire.
- **Only sessions started after the change export.** Reload the editor window,
  or restart a CLI session.
- **2.1.310 or later is needed for `agent_id`.** Subagents share their parent's
  `session.id` and `prompt.id`, and `agent_id` is what tells them apart. No
  pilot record carried `parent_agent_id`.
- **The pilot confirmed the VS Code extension, not the CLI.** Its host's CLI
  was 2.1.309, though a loopback capture showed the CLI sending the same MCP
  shape.

To size a collector, start from the pilot's projection in CannObserv/index's
runbook
([`deploy/README.md` at `a86bdaf`](https://github.com/CannObserv/index/blob/a86bdafcd36cc439c47489b58726406ef3b90b9d/deploy/README.md),
"Sizes").
