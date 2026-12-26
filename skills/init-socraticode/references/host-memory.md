# Host memory — the install peak, and the health hook's cap

Row U of [`troubleshooting.md`](troubleshooting.md), as procedures. The launch
installs, and that install is the measured peak, so don't install at launch;
beside a production service, give it memory the sessions cannot take, then
check that the setting does: [`production-memory.md`](production-memory.md).
`preflight.sh` reports total memory, swap, and whether a unit's `MemoryLow=`
can take effect here.

## Don't install at launch: the pinned pre-install

The plugin launches `npx -y --prefer-online socraticode@latest` unless
`SOCRATICODE_SPEC` says otherwise (below), and `mcp-driver.mjs` reused it
verbatim, so the health hook, `index`, `status` and `verify` each installed a
server first.
`--prefer-online` revalidates against the registry on *every* launch, so a warm
cache is not a warm path on any day the package moved.

Install once, deliberately, under a cap:

```bash
# Pick the version deliberately — a literal, never `latest`, or the pin floats
# and buys nothing. This is what the plugin's own command would have resolved:
npm view socraticode version
# --save-exact: the pin's package.json records that literal, not ^<version>,
# so a bare `npm update` there cannot move the pin (#495).

# Linux with user systemd — the cap is the point; on a small host, run it here
# and nowhere else. choom as in row U: a session at -1000
# (production-memory.md, §1) hands that score to the install, and at -1000 the
# cap stalls it instead of killing it.
# MemorySwapMax=0 because MemoryMax= bounds RAM only: with swap, a job past it
# pages out and runs on instead of being killed (#340).
systemd-run --user --scope -p MemoryHigh=1200M -p MemoryMax=1536M \
  -p MemorySwapMax=0 choom -n 500 -- \
  npm install --save-exact --prefix ~/.socraticode/pin socraticode@<version>

# Anywhere else (macOS, a host without user systemd): the install is the same,
# just uncapped. Size the host for ~1.2 G rather than hoping.
npm install --save-exact --prefix ~/.socraticode/pin socraticode@<version>
```

`resolveServerLaunch()` prefers that build over the plugin's command, so no
driver launch installs anything. Absent, the pin changes nothing.
`SOCRATICODE_PIN_DIR` moves it; `node "<SKILL_DIR>/scripts/mcp-driver.mjs"
resolve` says which path won, without launching a server.

**Unreviewed install scripts** ([#606](https://github.com/gregoryfoster/skills/issues/606),
[#679](https://github.com/gregoryfoster/skills/issues/679)). npm 11.20 added
`allowScripts`, but npm 11 still runs a dependency's script it has not
reviewed, and npm 12 blocks it — `npm install` warns, `npx` says nothing.
Parsers and the file watcher load prebuilds where the platform has one
(`tree-sitter-gdscript` 6.1.0: darwin, linux-x64, win32-x64); elsewhere a
blocked script loses that parser or the watcher silently, as linux/arm64 loses
GDScript on npm 12, or on npm 11 with no compiler. `preflight.sh` names them in
the pin and in the session's npx tree (`~/.npm/_npx/<key>`, which a pinned
session runs from too): `npm install-scripts ls --prefix <dir>`. Once each
loads (`require("<name>")` there; an `@ast-grep/lang-*`'s `libraryPath` must
exist), `npm install-scripts deny --all --prefix <dir>` records the review
by name, covering later versions in that directory, so re-run the load check
after every re-pin or new version. A pinned session spec's tree is new at each
re-pin: review it there again. Never approve: that runs `node-gyp` builds.

**Pin the session too: `SOCRATICODE_SPEC`.** The pin above covers the
driver's launches — the health hook, `index`, `status`, `verify`. The session's
server is the plugin's, and since upstream
[`0c33776`](https://github.com/giancarloerra/socraticode/commit/0c33776) (2026-09-20)
the plugin reads its package spec from a variable: its launch is
`npx -y --prefer-online ${SOCRATICODE_SPEC:-socraticode@latest}`. Set it to the
pin's version, so both launches are one build, **in Claude Code's environment
when it starts**:

| Claude Code runs from | Set it in |
|---|---|
| the VS Code extension | `claudeCode.environmentVariables` — a machine-scoped setting, so your user `settings.json`, or on a remote `~/.vscode-server/data/Machine/settings.json`; never a committed workspace setting |
| a terminal | an export in the shell that launches `claude` |

```json
{ "claudeCode.environmentVariables": [{ "name": "SOCRATICODE_SPEC", "value": "socraticode@<version>" }] }
```

**The repo's settings `env` block is not enough on its own.** On watcher,
notifier and address-validator (Claude Code 2.1.280, VS Code, after a full
reconnect) it reached the server's environment but not its launch: the
plugin's args were expanded before the block was merged, so the server ran
`npm exec socraticode@latest` with `SOCRATICODE_SPEC=socraticode@1.14.0` in its
environment. The machine setting pinned all three — though each reconnect also
moved the extension to 2.1.281, so whether the block alone works there is not
measured. On co-replicator (#327) the block alone worked, and why the hosts
differ is not known. Keep the block as the declared value, which preflight
compares against, but not as the mechanism
([#332](https://github.com/gregoryfoster/skills/issues/332)).

**The first launch of a new exact spec installs.** npx keys its cache on the
spec string, so a warm `socraticode@latest` tree does not serve
`socraticode@1.14.0`, and the first session to launch it does a full, uncapped
install at an unattended start — #295's peak, once. Warm it deliberately,
under the cap; this builds the tree the plugin's pinned launch then uses:

```bash
systemd-run --user --scope -p MemoryHigh=1200M -p MemoryMax=1536M \
  -p MemorySwapMax=0 choom -n 500 -- \
  npm exec --yes --prefer-online --package=socraticode@<version> -- true
```

From then on an exact version resolves from the npx cache without installing.
`preflight.sh` reports both pins, names a pinned spec no npx cache tree holds,
and says when the installed plugin does not read the variable
([#327](https://github.com/gregoryfoster/skills/issues/327)).

**Read the launched command, never a manifest.** The plugin ships three launch
manifests, and only the one `.claude-plugin/plugin.json` names is live:

| File | Launches | Live under Claude Code? |
|---|---|---|
| `.claude-plugin/mcp.json` | `${SOCRATICODE_SPEC:-socraticode@latest}` | **yes** — `plugin.json`'s `mcpServers` names it |
| `.mcp.json`, `mcp.json` (plugin root) | hardcoded `socraticode@latest` | no — since `0c33776`; before it, `plugin.json` named `./.mcp.json` |

The variable landed after the 1.14.0 release with no version bump, so a
cache directory labelled `1.14.0` can predate it: its `plugin.json` names `./.mcp.json`, and the variable does nothing there.
`claude plugin update` can report success and keep reusing that directory;
move it aside and update again.

The process table is the only evidence of what launched — the server whose
parent is the session's own `claude`, which is `$PPID` in the Bash tool's shell:

```bash
ps -eo pid,ppid,args | awk -v p="$PPID" '$2 == p && $3 == "npm" && $4 == "exec"'   # e.g. `npm exec socraticode@1.14.0`
```

`claude mcp list` from a session shell is not evidence. It starts a server of
its own with that shell's environment, which carries the variable, so it
prints what a launch *with* it runs; in a folder the CLI has not trusted it
ignores the project block altogether. Nor is the variable in the session's
environment, which the block reaches either way. `preflight.sh` and
`health-check` read the process table themselves, and report a pin they could
not observe as not observed ([#332](https://github.com/gregoryfoster/skills/issues/332)).

**A pinned driver beside a floating session is a divergence.**
`health-check` measures it, and splits on how wide the gap is, because a pin is
*meant* to lag:

| Gap between the pin and what `@latest` resolves to | Reported as |
|---|---|
| Same version, or a patch (`1.14.0` vs `1.14.3`) | **note** — the intended steady state; a daily defect here would be crying wolf about the design working |
| A minor or major release (`1.13.2` vs `1.14.0`) | **defect** — two feature releases writing one store, the shape [`troubleshooting.md`](troubleshooting.md) row S is about. Re-pin deliberately |
| The registry did not answer, or no server version was recorded | **note**, worded as *NOT measured* — never silence, which would read as "no drift" |

Re-pinning is the same `npm install --save-exact --prefix` line with the new version —
and the same version in `SOCRATICODE_SPEC`, its npx tree warmed first. Do it
as a decision, not on a schedule: the reason to pin was to stop an unattended
launch from installing.

## The health hook caps itself

`socraticode-health.sh` is the one launch nobody watches — SessionStart, once
a UTC day — and until
[#330](https://github.com/gregoryfoster/skills/issues/330) nothing capped it: on
co-replicator (3.82 GiB, no swap, a production co-tenant) it was the host's
only uncapped launcher. It now runs its check in [row U](troubleshooting.md)'s
scope wherever the host can create one. The probe is the same
`systemd-run --user --scope` command with the same properties, because a bare
probe succeeds where the properties are unsupported and the real call then
fails closed. Its payload asks systemd, from inside the scope, for the scope's
`MemoryCurrent`: without a memory controller — cgroup v1, or none delegated to
the user manager — `MemoryMax=` is accepted and never enforced, and on systemd
255 a 320 MB payload outlived a 64M cap. Where the host cannot cap — macOS, no
user systemd, no memory controller — the check runs uncapped as before, and
silently; a failed probe leaves a line in its log. A check the cap stops is
reported as stopped by its cap, and never re-run uncapped. So is one it
throttles past `MemoryHigh=` ([#527](https://github.com/gregoryfoster/skills/issues/527)):
with no swap to reclaim into, the kernel slows the scope rather than killing
it, and the check ends unfinished, with no kill recorded. The scope's
`memory.events`, read from inside it before it ends (`high` above 0,
`oom_kill` 0), is what says it was throttled at its memory cap. The cap is
unchanged until an install is measured under `MemoryMax=` alone.
`SOCRATICODE_HEALTH_CAP` sets the properties, or `off`. Set it in
`.claude/settings.local.json`'s `env` block, since a ceiling belongs to the
host, not to every clone of the repo. A value the probe rejects runs uncapped
too; the log line names systemd's reason. A refused `MemorySwapMax=` is the
exception: dropped alone, and logged, so it never turns the cap off.

It is defence in depth, not the fix. Pinned, the hook's launch installs nothing
and peaks near 75 MB; the cap is for a host that never pinned, a pin that broke
(the pin directory removed, a re-pin mid-install), and an index that grew.

**A hand-rolled wrapper can go** (CannObserv/replicator `fb73b74..fba4cd9`):
the installer rebuilds the hook's command from its constants on every run
([#259](https://github.com/gregoryfoster/skills/issues/259)), so the next Step C
re-run removes it silently, which is why the cap lives in the script.
