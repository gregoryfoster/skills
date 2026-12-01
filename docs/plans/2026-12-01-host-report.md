---
title: patching-hosts' scheduled host report (#486)
date: 2026-12-01
status: draft
---

# patching-hosts' scheduled host report (#486)

## Problem

A host's update facts exist only inside an owner-approved session, so "is this
host affected?" means a session on every host. The cohort's inventory service
accepts a daily reading over the tailnet, and its executor plans nothing for a
host with no reading in 36 hours. A move (CannObserv/provisioner#229) carries
neither the reporter nor its key, so a moved host goes stale. #486 asks the
skill to carry the host side once, for every consuming repo. The contract is
#486's public text, as completed by the service's model on #486
(issuecomment-7314948327, 2026-12-01), confirmed with two additions
(issuecomment-7315482995) and the service's live release
(issuecomment-7326789228): every path, requirement and pattern the schema
copies is those comments', and the 12-01 amendment.

## Approach

A new `scripts/report.sh` (with `_report-lib.sh`) builds the report key by key
in bash, as the probe builds its JSON, and either prints it (`--print`) or
sends it. The probe-sourced facts come from one new probe output,
`probe.sh --report-facts FILE`: a line file, one fact per line, as the dry
run's `summary` already is for `apply.sh`. The reporter never parses the
probe's JSON. Everything outside the probe is read by the reporter itself:
`tailscale`, `disk_gc`, `disk` and `runtimes`. Configuration is one knob
directive. Fixed units are rendered from `assets/report/` by an idempotent
`install-report.sh`. The contract ships as a JSON Schema asset with fixture
reports. Docs go to a new `references/report.md`; `executor.md` gains the
cutover steps.

**1. Reads.** The reporter runs `probe.sh --refresh-into <tmp> --no-language
--host <vm's knob host> --report-facts <tmp>/facts`. `<tmp>` is `mktemp -d`
under the unit's `PrivateTmp`, and a trap removes it, lists and all.
- **`candidates`:** `read_simulation` already classes each `Inst` line with
  `inst_class` (`probe.sh:2339`), so `PK_CLASS` is the probe's own key. The
  facts file writes `candidate=<name> <version> <class>` from that loop, with
  the version read off the same `Inst` line. `class_of` is never called
  directly. The classes are only those the simulation read against the
  refreshed lists. When `lists_refreshed` isn't true, `candidates` is null, as
  the 11-24 comment does.
- **From the facts file:** `privilege`, `live`, `profile`, `generation`,
  `markers` (8 today: the 64 cap is checked, not assumed), `lists_refreshed`,
  `maps` (each unit's `unit` and `packages` only), `pid1_deleted_maps`, and
  the two keys the model requires under `probe.pending`: `packages` (the five
  class lists, from `pending.packages`) and `reboot_required` (from
  `impact.reboot.required`).
- **The report's `probe` nests the probe's block:** `probe` = `{probe:
  {version, privilege, live, skill}, profile, generation, markers, pending}`.
  `skill` is `{commit, dirty}`, both present and nullable, from the probe's
  `SKILL_COMMIT` (40 or 64 hex, `_probe-lib.sh:285`) and `SKILL_DIRTY`, as two
  facts lines. The run-only keys (`bulk_commit`, `notice`, `probe.run`) are
  never sent.
- **`image_conf`:** the probe reads only `created`, `revision` and `version`
  (`probe.sh:1045`). Its reader gains `source` and `ref_name`
  (`org.opencontainers.image.source`, `.ref.name`), additively, in both the
  JSON and the facts.
- **`tailscale`:** null when no `tailscale` binary is on the path, and
  otherwise always the object. `tailscaled_enabled` / `_active` are
  systemctl's stdout as printed, even on a non-zero exit. The rest comes from
  `tailscale version --daemon`'s `daemonLong` and `tailscale status --json
  --peers=false`, read by a bounded line reader (each key once, inside `Self`,
  or null), each null when the read fails. `dns_name` loses its trailing dot,
  and `ipv4` is the first IPv4 in `Self.TailscaleIPs`.
- **`disk_gc`:** `VERSION` at the path maintaining-host-disk installs, and
  `/var/lib/cannobserv-disk-gc/sensor.json`'s hold, with the GC's own null rules
  (#486's table). Those rules are matched to the GC at the pin (VERSION 5),
  pulled read-only with `pull-disk-gc.sh` from its public release, and cited
  by behaviour. The `disk_gc` object is null when the GC isn't installed.
- **`disk`:** `df -B1 /`. **`runtimes`:** in the 11-13 read order, with
  `apt-cache policy` against the same refreshed lists as `candidates`, so both
  read one moment. A version lagging the fresh lists reads `origin: dpkg`,
  which 11-13 defines.
- **Light mode: none.** #486's figure (28 s for the whole read on a throwaway,
  11-24) [stated] is under the 86.6 s full probe, which audited languages
  [stated]. I'll measure wall time and max RSS of `report.sh --print` in the
  systemd container [to measure], and propose a light mode only if it runs
  past 120 s or 256 MB.

**2. The allowlist and the caps** live in `_report-lib.sh`. Every string goes
through one checker:
- **At most 256 characters, no NUL, never truncated.** A string over its cap
  is null where the table allows null, and fails the report where it doesn't.
- **The runtimes grammars,** whole or not at all: `version` null, `origin`
  kept.
- **Numbers** go through `jaddn`, so they're integers only, never NaN.
- **`schema` is the literal `1`.** No probe JSON is ever filtered.
- **Lists:** `candidates` over 2,048 is null, and `maps` over 256 is null.
- **The model's patterns are checked per field.** A field is all or nothing,
  and it's nulled, never sent failing: one failure refuses the whole push.
  - a failing candidate's name, version or class nulls `candidates`;
  - a failing package name nulls `packages`, and `candidates` with it;
  - a failing `unit` nulls `maps`.
  The unit doesn't fail on any of these. The journal line names the field and
  the pattern class (name, class or unit), never the value.
- **The body: 262,144 bytes or less, checked last** (the service's live cap,
  issuecomment-7326789228). Over it, drop `maps` (it costs a reboot), then
  `candidates` (it costs the day's run), then fail the unit. A full set of
  2,048 candidates, names and 256 maps measured 215,407 bytes compact on the
  service's side [stated], so the ladder is for the pathological case.

What's never sent: an apt URI, a cmdline, a PID, a path, a finding, or any of
the probe's other keys.

**3. Sending.** `report.sh` reads the key from
`$CREDENTIALS_DIRECTORY/inventory-key` (`LoadCredential=`) and pipes it to
curl as `{ printf 'X-API-Key: '; cat "$f"; } | curl -H @- --data-binary
@<body> -o <resp> -w '%{http_code}' --max-time 60
<url>/api/v1/inventory/<vm>/readings`. The key never reaches argv or the
environment.
- **The answers:** 200 and 201 exit 0. Every other code exits non-zero with
  #486's meaning for it. A 422's path and problem go to the journal, capped.
- **One retry,** after 60 s, on a 5xx or a curl transport error.
- `report.sh` refuses to send when `CREDENTIALS_DIRECTORY` is unset.

**4. Configuration: one knob directive,
`report <vm> <url> <key-file>`.** It's a one-value directive in the knob's
table.
- **`<vm>`:** `[a-z0-9][a-z0-9-]*`, at most 63 characters.
- **`<url>`:** `http://` or `https://`, with no userinfo, query or fragment.
- **`<key-file>`:** an absolute path, as `rebuild-secret`'s is.
- **`_knob-lib.sh` parses it,** and `read-knob.sh` prints `report:
  {vm, url, key_file, line}`, or null. It prints the path, never the key.
- **The VM name never comes from `hostname`.** The probe and `read-knob.sh`
  resolve sections by `hostname`, and on `<name>-next` that misses
  `[host <name>]`. So the install takes `--host <name>`, and the unit pins
  `--host` for both the probe and the knob read.
- **The grammar goes in one row of `knob.md`'s directive table** (about
  120 tokens on 8,378), and its detail in `report.md`.

**5. The units:** `patching-hosts-report.service` and `.timer`, in
`/etc/systemd/system`, rendered from `assets/report/*.tmpl`.
- **The service:** `Type=oneshot`, `User=root`, and `ProtectSystem=strict`,
  `ProtectHome=read-only` and `PrivateTmp=yes`. It takes
  `LoadCredential=inventory-key:<key-file>` and `TimeoutStartSec=15min`.
  `ExecStart=` is `/bin/bash <checkout>/…/report.sh --host <name> --config
  <checkout>/.skills/patching-hosts`.
- **The timer:** `OnCalendar=daily`, `RandomizedDelaySec=1h` and
  `Persistent=true`.

**6. The install.** Run it as root from the checkout:
`install-report.sh --host <name> [--config FILE]`.
- **It's non-interactive.** It refuses (exit 2) when the knob resolves no
  `report` line for `<name>`, so a missing line shows the day it's set up.
- **It's idempotent:** it renders, compares the bytes, writes only on a
  difference, and runs `daemon-reload` only then.
- **It never changes whether the timer is enabled.** A first install leaves
  it off, and a re-install leaves it as found.
- **It doesn't need the key file.** It prints JSON:
  `{service, timer, changed, timer_enabled, key_file, key_file_present}`.
- **Turning it on** is `systemctl enable --now patching-hosts-report.timer`,
  documented as a separate step.
- **For later scheduled jobs:** the render, compare, write and reload
  sequence is one small `_unit-lib.sh`, so #625 and #627 can reuse it.

**7. The contract test.** `assets/report/contract.schema.json` is JSON Schema
2020-12, encoding the public tables:
- `additionalProperties: false` everywhere;
- `maxLength` 256 and a no-NUL pattern on strings;
- the item caps and the runtimes grammars;
- nullability by `type` arrays.

What JSON Schema can't say is listed in its `$comment`, and the tests check
each one: the 64 KiB body, no NaN or infinity (parsed strictly), and
`read_at`'s offset.

`assets/report/fixtures/*.json` are **the reporter's own output** on fixture
hosts: a minimal host (every nullable null), a full one, one over the caps,
and one whose probe failed. `fixtures/*.invalid.json` are bodies the service
must refuse with a 422, one per refusal class, so the service's gate checks
both directions. A test regenerates each fixture and must
reproduce its bytes, with `read_at` pinned by `--read-at`, which only
`--print` takes.

The tests also cover:
- every fixture passes the schema;
- every mutation fails it: an unknown key at each object, 257 characters, a
  NUL, `schema: 2`, NaN, a bad version (a runtime's or a candidate's), a bad
  origin, 2,049 candidates, a `skill` missing `dirty`, a 41-hex `commit`, and
  `probe.skill` as a sibling of `probe.probe` (a 64-hex `commit` passes);
- the reporter never emits a key the schema lacks.

`jsonschema` is pinned in `requirements-test.txt` (D4). The service's test
globs `skills-vendor/gregoryfoster-skills/skills/patching-hosts/assets/report/fixtures/*.json`
and `*.invalid.json` through its vendored pin.

**8. The executor's cutover**, written in `executor.md`'s rebuild section, in
about 200 tokens on 4,371:
- in the rehearsal on `<name>-next`, run `install-report.sh --host <name>`,
  and carry the knob's key file with its mode and owner, as a
  `rebuild-secret` is carried;
- the timer stays off until the cutover renames the VM;
- after the cutover, `systemctl enable patching-hosts-report.timer`, then
  `systemctl start patching-hosts-report.service` as the move's last check.
  A non-zero exit stops the move.

## Tradeoffs / alternatives

- **The reporter parses the probe's JSON** (jq or python3): rejected. The
  skill depends on neither and a host needn't have them, and a bash JSON
  reader is fragile and slow on a large reading.
- **`pending.candidates` in the probe's JSON too:** rejected for now. No
  reader in this repo would use it, and it costs `readings.md` (8,465)
  tokens. It's a few lines from the same loop if the operator wants it.
- **A whole report mode inside `probe.sh`** (6,421 lines): rejected. The
  reporter's reads (tailscale, the GC, df, runtimes) and its sender aren't
  the probe's job.
- **Three knob lines** (`report-vm`, `report-url`, `report-key`): rejected.
  One line can't be half-configured.
- **A stdlib-only validator in the tests,** instead of `jsonschema`: rejected.
  The test would then trust our own reading of the schema it checks. It's a
  fallback if the operator wants no new test dependency.

## Steps

Three chains, stacked, each `--no-ff` onto a fresh `origin/main`.

1. **Chain A, the probe and the knob.**
   - `--report-facts FILE`, and `image_conf`'s `source` and `ref_name`;
   - the `report` directive in `_knob-lib.sh` and `read-knob.sh`;
   - the probe's `--help`;
   - tests in `test_patching_hosts_report_facts.py` and
     `test_patching_hosts_report_knob.py`.
   - **Done when:** they pass, and a knob carrying `report` doesn't make a
     host report-only.
2. **Chain B, the reporter.**
   - `_report-lib.sh` and `report.sh`: the reads, the allowlist, the caps,
     `--print`, and the sender;
   - the contract asset and the fixtures;
   - tests in `test_patching_hosts_report.py` and
     `test_patching_hosts_report_contract.py`, against a fake curl and a
     local fake service.
   - **Done when:** each answer code maps as #486 says, and every fixture and
     mutation behaves as its test says.
3. **Chain C, the units and the install.**
   - the templates, `_unit-lib.sh` and `install-report.sh`;
   - its tests, against a fake systemctl under a root;
   - docs: `report.md` (new), the cutover in `executor.md`, a row in
     `knob.md`, a pointer and trigger in SKILL.md (4,704), and no text in
     `run.md`.
   - **Done when:** a re-install is a no-op and the timer is never enabled.
4. **Systemd container.** A throwaway privileged `ubuntu:24.04` with
   systemd, and a fake service that answers 201, 200, 401, 403, 413, 422 and
   503 (twice).
   - `install-report.sh`, then `systemctl start` once per code, recording
     the exit status and the journal;
   - the timer installed but off;
   - the reporter's cost measured.
   - Never the live service.
5. **The review:** CR 3314–3363 on each chain, and fixes.
6. **The gate.** The forced gate on the merged tree, against 13,008 / 485 /
   `8a3af1d5fc47`. Also:
   - the patching-hosts tests on Linux (`ubuntu:24.04`, `--init`, non-root,
     mawk forced, pytest 9.0.3, `origin` at the GitHub URL), with counts
     before and after;
   - the reporter and the install on bash 3.2 and 5.2;
   - exact tokens for each doc edited.
7. **The wrap-up on #486,** then a pause for the operator's go before the push:
   - the post-merge steps for an owner (the knob line, the install, the key,
     the timer) and for the executor through a move;
   - `For #625 / #627:`;
   - the verification skipped, and the limits accepted.

## Decided at review (2026-12-01)

- **D2:** the service accepts none of `2a303494`'s keys today. Only
  `probe.probe.skill` is proposed, and it's sent once the service's release is
  live and posted on #486.
- **D3:** a `report` line in a `[host <glob>]` section is a knob finding.
- **D4:** `jsonschema` is pinned.
- **D5:** the reporter lives in patching-hosts.
- **D1 (the cap):** 262,144 bytes, live on the service since
  2026-12-01T21:46Z (issuecomment-7326789228). The ladder stays: `maps`, then
  `candidates`, then fail.
- **`probe.probe.skill`** is live on the service, and the reporter sends it.
- **`report.md` states the planner's gates** (issuecomment-7314948327 and
  -7315482995), so an owner knows what costs a host its plan: `packages`
  absent, null or empty; `candidates` null; `lists_refreshed` not `true`;
  `read_at` over 36 hours old at launch; `tailscale` null, or a `dns_name`
  that isn't a MagicDNS name. So a host without Tailscale reports, but is
  never planned.

## Open questions / risks

- **The order on a consuming repo.** Today's `_knob-lib.sh` reads an unknown
  `report` line as malformed, which makes the host report-only. A repo must
  bump its vendored skill before it commits the line. The post-merge steps
  will say so.
- **Under the unit,** the probe runs as root with no `SUDO_USER`, so it
  refuses the knob's `health` commands. That's harmless for the report, which
  carries no findings, and it's stated in `report.md`.
- **`read_at`** is taken when the probe starts. A read near the 15-minute
  timeout stays inside the service's 5-minute-ahead rule, which only refuses
  the future.
