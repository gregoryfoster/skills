# External store — a Qdrant this repo does not host

Read this when `STORE=external`: the project is a client of a Qdrant it does
not run — a store one VM serves to a cohort, or Qdrant Cloud. Upstream calls it
`QDRANT_MODE=external`. Every phase still applies. This one changes what Phase
1 gates, adds Phase 3's client config, and makes Phase 5's `validate-store`
gate load-bearing ([#287](https://github.com/gregoryfoster/skills/issues/287)).

## What to collect

| Value | Where it goes | Why it matters |
|---|---|---|
| `QDRANT_URL` | `.claude/settings.json` `env` | `https://<full host name>:6333`. The full name, because that is what the certificate names — on a tailnet the MagicDNS FQDN `<host>.<tailnet>.ts.net`, never the short name. A lowercase scheme and no path: the server's Qdrant client refuses any other scheme and drops a path, and an `http://` URL needs its port. Never `QDRANT_HOST`: a URL built from a host alone uses `QDRANT_PORT`, whose default is 16333, not Qdrant's 6333, and the mistake reads as a network fault. |
| `QDRANT_API_KEY` | `.claude/settings.local.json` `env` (git-ignored), or user settings | Never the tracked file. With a key, the URL must be https: upstream refuses to send it over plain http to anything but loopback. |
| `OLLAMA_MODE`, `OLLAMA_URL` | `.claude/settings.json` `env` | `external` and the store's Ollama. Left at `auto`, a host with no native Ollama on localhost:11434 starts an Ollama container — Docker after all. |
| `EMBEDDING_MODEL`, `EMBEDDING_DIMENSIONS` | `.claude/settings.json` `env` | What every other client of the store uses: a collection holds vectors from one model at one dimension. |
| `PROJECT_ID` | `.socraticode.json` | Default: the repo name, with characters outside `[a-zA-Z0-9_-]` replaced by `-` (upstream throws on them rather than sanitize). Unique in the store. |

## Before Phase 1: the key, and the values preflight needs

The one write `SKILL.md`'s HARD-GATE allows before preflight, in this order:

1. **The ignore rule, first.** `.claude/settings.local.json` must be ignored by
   a rule the repo tracks — a global excludes file protects one machine, not
   the repo, and a secret written before the check is one `git add -A` from a
   commit. The block that writes and stages the rule is in
   [`linked-projects.md`](linked-projects.md#make-sure-settingslocaljson-is-git-ignored);
   a `STOP` from it holds the key back until the operator clears it.
2. **Then the key**, into the `env` block of `.claude/settings.local.json` —
   never on a command line, where `ps` and shell history keep it, and never in
   the tracked file. Where the operator delivers it out of band, wait for it
   rather than asking for it in the conversation.
   From a worktree, write it to the main checkout's file, and only once
   `git -C <main checkout> check-ignore .claude/settings.local.json` prints the
   path: the rule from step 1 may be on the worktree's branch alone.

The key alone addresses nothing: no `QDRANT_MODE` travels with it.

Preflight reads each value from the environment, then
`.claude/settings.local.json`, then `.claude/settings.json`, then user settings.
In a worktree, the main checkout's `settings.local.json` comes before its own.
A value holding a JSON escape is refused, with a warning, rather than misread.
Before Phase 3 has written the rest, pass them to the Phase 1 run:

```bash
QDRANT_MODE=external QDRANT_URL=https://<full host name>:6333 \
  OLLAMA_MODE=external OLLAMA_URL=http://<host>:11434 \
  bash "<SKILL_DIR>/scripts/preflight.sh"
```

## Phase 3: `projectId` first, the `env` block second, never the block alone

1. **`.socraticode.json`** with `projectId`, and `linkedProjects` if any (step
   4). Commit it.
2. **Only then the `env` block** (step 5), merged into `.claude/settings.json` —
   never clobbered, since the file also carries hooks and permissions:

   ```json
   {
     "env": {
       "QDRANT_MODE": "external",
       "QDRANT_URL": "https://<full host name>:6333",
       "OLLAMA_MODE": "external",
       "OLLAMA_URL": "http://<host>:11434",
       "EMBEDDING_MODEL": "nomic-embed-text",
       "EMBEDDING_DIMENSIONS": "768"
     }
   }
   ```

**Why this order.** With no `projectId`, the id is `sha256(<absolute path>)[:12]`,
and where hosts check repos out at the same path it is not per-host: broker's
VM and notifier's clone of broker both resolved to `d4eab3ecb321`. And a
session writes before anyone asks it to — the server's startup auto-resume
runs an incremental update of its cwd project whenever that project's
collection exists, and status and query calls start the file watcher on the
same condition. So the block alone becomes a two-host write the moment a
session starts, under an index lock that is host-local
(`os.tmpdir()/socraticode-locks`). Nothing stops it and nothing reports it.

`mcp-driver.mjs validate-store` fails on that state, and the driver's `index`,
`status` and `verify` refuse to launch a server into it.

## Confirm trust before the first index

The `env` block reaches the server only in a session Claude Code started in a
**trusted** folder after the block reached this checkout. Otherwise `QDRANT_MODE` reverts
to managed and `OLLAMA_MODE` to auto, and the server does not report missing
configuration: it starts a local Docker stack, through the socket if the host
has one.

So any session started before the block reached this checkout, whether
written there or pulled, cannot index; its server started without it. The
writing session is one. An editor session left open while a branch carrying
the block is merged and pulled is another — the cohort's usual flow, and one
Phase 1 never sees unless the skill is re-run in that checkout
([#626](https://github.com/gregoryfoster/skills/issues/626)). After the block
(step 2 above), restart Claude Code in the repo — trusting
the folder if it asks; an already-trusted folder does not — and re-run the
skill in the new session, which remembers nothing of this one. Phases 1–4 are
idempotent, so it converges on what is already written, and its Phase 1
preflight must show `This session carries .claude/settings.json's env block` ✓
before Phase 5. That ✓ is also how the re-run knows it is the new session: it
goes on to Phase 5 instead of restarting again.

Run that preflight **bare**. The inline values of a first install would stand
in for the block and pass the trust line whether or not the session carries
it.

**Then ask the server, before the first `codebase_index`.** The preflight ✓ is
the client's side, read from the session's environment. On the native path,
Phase 5 first calls `codebase_health`, and goes on only when it reports
`Qdrant mode: external` and the store's endpoint, and no container — from the
server that will index, where nothing stands in. Anything else is a session
that predates the block: restart Claude Code (reload the editor window) and
ask again. On the fallback path, `mcp-driver.mjs index` launches its own
server, and its `validate-store` guard refuses a process that lacks the block
or predates it — but that guard reads only the driver's own environment. The
index lock is host-local and keyed on the `projectId`
(`os.tmpdir()/socraticode-locks/<projectId>-index`), so a correctly configured
driver still waits behind a stale editor session's lock. So on either path,
reload or close every session in this checkout that predates the block before
`mcp-driver.mjs index` or `codebase_index`. Phase 6 asks again after the index;
on the fallback path `mcp-driver.mjs verify` makes that check and fails
without it.

**What indexing from a stale session looks like.** Its server runs managed but
reads the new `projectId` live from `.socraticode.json`, so collections under
the new names appear in the **local** store, and it holds their index locks
(host-local, as above). A driver `index` then waits behind those locks until
`INDEX_TIMEOUT_MS`, and nothing reaches the shared store. It is silent where
the local containers remain, and loud — the server cannot reach Docker —
where they are gone. Restart the session. Don't clean them up with the remove
tools: the strays share their names with the shared store's collections, so
`codebase_remove` and its siblings, run from the restarted session, delete the
**shared** collections. Either remove them from the local Qdrant itself, or
leave them.

Trust is checked by its effect because it cannot be read reliably from outside:
it is inherited from a parent folder, and IDE and SDK sessions skip the prompt.

## One host per `projectId`

A shared store has no shared lock, so each `projectId` is indexed from one
host — the repo's own. Nothing enforces that: it is a convention, and a clone
on another host that holds the key breaks it without being asked, since its
session's startup auto-resume updates the collection and its status and query
calls start the watcher. A checkout that must exist there — a second VM, a
laptop — opts out of both writers in its git-ignored
`.claude/settings.local.json`:

```json
{ "env": { "SOCRATICODE_AUTO_RESUME": "off", "SOCRATICODE_WATCHER": "off" } }
```

It still searches code, and with both variables `off` that only reads. **Every
index and update tool still writes, and so does `codebase_context_search`**
([#961](https://github.com/gregoryfoster/skills/issues/961)): don't run them
there. To read an artifact, open its file, which the checkout has.

The context search syncs the store to this checkout's manifest before it
answers, and neither variable stops that. It compares each artifact's path as
resolved here, so from any other path than the home checkout's it re-embeds
every artifact, and the home checkout's next update or context search
re-embeds them all back. An artifact this checkout's manifest lacks is deleted
from the store. At the same absolute path, unchanged content is left alone
(all measured on 1.16.2).

Other hosts reach a project through `linkedProjects` and a one-file stub, never
by indexing a clone:

```text
../<sibling>/.socraticode.json    →  {"projectId": "<sibling>"}
```

The linked path only selects which collection to query; no source is read from
it. A stub naming a collection that does not exist yet is skipped by search,
silently.

Links carry code search only: `codebase_context_search` follows none. Given a
stub's own path it finds no manifest and says so, unless the host has a global
one (`.socraticodecontextartifacts.json` in `~/.claude/arch`, or in
`SOCRATICODE_GLOBAL_CONFIG_DIR`). Then it replaces the linked project's
artifacts in the store with the global manifest's. Never pass it a stub's path.

**A stub is a host step, not this skill's.** It sits outside the repo, so the
skill writes none. Instead the completion table's Store config row prints the
step for each link this run added that does not resolve here, rather than
leaving the daily health check to find the gap a day later
([#574](https://github.com/gregoryfoster/skills/issues/574)). On every host
this repo is searched from, at the repo root:

```bash
mkdir -p "<entry>" && printf '{"projectId": "%s"}\n' "<sibling-id>" > "<entry>/.socraticode.json"
```

`<entry>` is the link exactly as `linkedProjects` holds it. `<sibling-id>` is
the `projectId` the sibling's own repo commits — by this skill's default its
repo name, but read it there rather than guess. On a managed store a stub does
not help: it names a collection this host's Qdrant lacks, so the step there is
to check the sibling out on this host and index it
([`linked-projects.md`](linked-projects.md)). Any other entry that does not
resolve is named beside the `linkedProjects` count; the daily health check
names them too, and also a full clone where a stub would do and a link whose
collection is missing or empty. The stubs themselves are left to the operator.

## Adopting `projectId` on a repo already in the store

It renames the collections, and orphans any set already in the store under
this checkout's path hash (`validate-store` prints it as `pathHash`). The three
remove tools — `codebase_remove`, `codebase_graph_remove`,
`codebase_context_remove` — take only a `projectPath` and resolve the id the way
indexing does, `.socraticode.json` first. So the order decides what they delete:

- **Before** the `projectId` reaches the checkout that wrote the old set, run
  them there, on the host that wrote it: that checkout still resolves to the
  hash.
- **After**, the same calls delete the *new* collections. The old set is then
  reachable only by a server started with `SOCRATICODE_PROJECT_ID=<pathHash>`,
  which outranks the file: export it for one Claude Code session, run the
  three removals there, and end the session. Never persist it.

## Namespace

- `SOCRATICODE_PROJECT_ID` overrides the file for one process. Never persist it.
- `QDRANT_COLLECTION_PREFIX` also prefixes the store-wide
  `socraticode_metadata` collection, so one client setting it splits the
  namespace for all of them.
- `SOCRATICODE_BRANCH_AWARE` suffixes only a path-hash id; a `projectId`
  ignores it.
- With a `projectId`, every checkout of the repo addresses the same
  collections, worktrees included: a session started in a worktree updates
  them from that worktree's files, re-embedding every context artifact, before
  any tool is called. A call given a worktree's path writes too: a context
  search re-embeds them as above, and a code search starts the watcher there,
  whose next update does. So start the session in the primary checkout, and
  pass that checkout's path as `projectPath` even for work in a worktree: it
  reads the same collections.
- **A session in a worktree has the key**, so it can write to the store. Claude
  Code 2.1.211 and later reads the main checkout's `.claude/settings.local.json`
  there, its key and its opt-outs included
  ([#969](https://github.com/gregoryfoster/skills/issues/969)). If the key is
  missing, the folder isn't trusted or the session started before the key was
  written: don't copy the file into the worktree.
- A worktree's own `settings.local.json` is still read too, as the place older
  versions kept it. Where both files set a variable, the main checkout's value
  wins, so a worktree can add an opt-out the main checkout doesn't set, but
  can't undo one it does.
- A worktree reads only its own local file when the shared git directory isn't
  named `.git`: a bare `<repo>.git`, or a `--separate-git-dir` clone.
