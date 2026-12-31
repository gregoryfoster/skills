# Context artifacts — `.socraticodecontextartifacts.json`

SocratiCode indexes **code** by default. Context artifacts point it at a
project's **non-code knowledge** so `codebase_context` / `codebase_context_search`
can answer questions about schemas, API contracts, infra topology, and runbooks
— the things grep-over-source can't surface.

The manifest lives at the **repo root** as `.socraticodecontextartifacts.json`.
After `codebase_index` finishes embeddings + graph, run `codebase_context_index`
(or let the driver do it) to embed the artifacts (SKILL.md Phase 4 + Phase 5).

> **`codebase_context_index` is the install-time call, and it is the expensive
> one.** It re-embeds **every** artifact unconditionally — no content-hash skip
> — and awaits the whole run emitting no progress notifications, so from a
> Claude Code session the only bound on it is the 1800 s tool idle timeout.
> Measured on `CannObserv/watcher`: ~1,500 chunks against a shared CPU embedder
> ran 77 minutes, the session aborted at 30, and the server finished 47 minutes
> after that. **A timeout there is not evidence the index failed** — check the
> project's `lastIndexedAt` in the `socraticode_metadata` collection before
> re-running. Once the manifest is indexed, the repair for a *stale* artifact
> is `codebase_update`: its `ensureArtifactsIndexed` pass re-embeds only the
> artifacts whose content hash, or manifest `description` or `path`, changed
> ([#317](https://github.com/gregoryfoster/skills/issues/317),
> [#956](https://github.com/gregoryfoster/skills/issues/956)). It compares the
> path as resolved, so a second checkout sharing the `projectId` re-embeds them
> all.

> **Adapt, do not copy.** The acceptance criteria require the manifest to name
> the project's *actual* files. The canonical categories below are the taxonomy
> the configured cohort repos converged on — include each category **only when
> the project has the files**, fix every path, and verify each path resolves to
> a real file or directory before indexing.

## Manifest shape — one `path` string per artifact

**The top level must be an object with an `artifacts` array. A bare top-level
array is rejected** — the server throws `.socraticodecontextartifacts.json must
be a JSON object`. Legacy manifests written as a naked `[ … ]` are the common
inherited form, and they fail in the worst possible way (see below); migrate to:

```json
{ "artifacts": [ …the existing array… ] }
```

Each artifact is `{ "name", "path", "description" }` — all three **required
non-empty strings**. The server (`dist/services/context-artifacts.js`) validates
this on the first `codebase_context_index` call and rejects anything else, so
Phase 4 fails outright if the shape is wrong.

Validate before indexing rather than discovering this afterwards:

```bash
node "<SKILL_DIR>/scripts/mcp-driver.mjs" validate-manifest "<PROJECT_PATH>"
```

- **`path` is a single string, not an array.** There is no `paths` field. One
  artifact = one path.
- **`path` must be a literal file or directory that exists.** The server
  `stat()`s it; **globs do not work** — `docs/plans/**/*.md` is `stat()`'d
  verbatim and errors with *"path is neither a file nor a directory."*
- **A directory path indexes the files under it, recursively** — minus what the
  ignore chain drops, which since 1.13 is far more than the dotfiles and
  `node_modules`/`.git` this bullet used to name; see **Field notes**. This is
  how one artifact covers a multi-file category — point at `./docs/plans/`, not
  a glob.
- **One file per artifact otherwise.** To cover two unrelated files (e.g.
  `.env.example` and `pyproject.toml`), write two entries — each then carries a
  description specific to that file instead of a blended one.

## Canonical categories (cohort-converged)

Where a row lists more than one path, they are **alternatives or separate
entries** — pick whichever the project has and give each its own artifact. A
comma never means "combine into one `path`"; there is no multi-path `path`.

| Category | Typical path (file or dir) | Include when |
|---|---|---|
| `agent-guidelines` | `./AGENTS.md` | always — it is the project's agent policy file |
| `commands` | `./docs/COMMANDS.md` | the project keeps a command reference |
| `skills-doc` | `./docs/SKILLS.md` | the project vendors skills |
| `socraticode-doc` | `./docs/SOCRATICODE.md` | always (Phase 3 writes it) |
| `design-plans` | `./docs/plans/` (dir) | plans dir exists (writing-plans default) |
| `design-specs` | `./docs/specs/` and/or `./docs/research/` (dirs; one entry each) | separate spec/research trajectories exist |
| `architecture` | `./docs/ARCHITECTURE.md` and/or `./README.md` (one entry each) | an architecture doc exists |
| `schema-migrations` | `./alembic/versions/` (dir) | DB-backed (whichever is the schema source of truth) |
| `api-contracts` | `./openapi.yaml` or a vendored spec snapshot file | the project consumes/publishes specs |
| `systemd-unit` | `./deploy/` (dir) or a specific `./deploy/app.service` | DEPLOY_TARGET=releases |
| `infrastructure` | `./terraform/` or `./k8s/` (dirs) | IaC exists |
| `project-config` | `./pyproject.toml` and/or `./.env.example` (one entry each; never real secrets) | dep/tool config or env contract documented |
| `style-guide` | `./docs/STYLE.md` | a style doc exists |

## Template

```json
{
  "artifacts": [
    {
      "name": "agent-guidelines",
      "path": "./AGENTS.md",
      "description": "Agent working agreements, conventions, layout map"
    },
    {
      "name": "commands",
      "path": "./docs/COMMANDS.md",
      "description": "Canonical command reference (setup, test, deploy)"
    },
    {
      "name": "design-plans",
      "path": "./docs/plans/",
      "description": "Implementation plans and design docs (directory, indexed recursively)"
    },
    {
      "name": "schema-migrations",
      "path": "./alembic/versions/",
      "description": "SQL DDL / migrations — table shapes, columns, constraints"
    },
    {
      "name": "systemd-unit",
      "path": "./deploy/app.service",
      "description": "Deployment topology — systemd unit"
    },
    {
      "name": "env-example",
      "path": "./.env.example",
      "description": "Env var contract and example config (never real secrets)"
    },
    {
      "name": "pyproject",
      "path": "./pyproject.toml",
      "description": "Dependency and tool config — project contract"
    }
  ]
}
```

## Field notes

- **`path` is one literal file or directory — never a glob or array.** Point a
  category with many files at its **directory** (`./docs/plans/`); the server
  walks it recursively. Prefer a specific subtree (`./alembic/versions/`) over a
  broad top-level dir — a directory artifact pulls in everything under it the
  ignore chain does not drop, and inflates index time. The chain's defaults
  cover `node_modules/` and `vendor/`, but not a tree named anything else
  (`third_party/`, `external/`, a checked-in SDK), so scoping is still the
  lever that does not depend on guessing the name right.
- **A directory artifact runs the ignore chain — rooted at the ARTIFACT
  directory, not the repo.** Since socraticode **1.13** (`SocratiCode#117`) the
  walk in `dist/services/context-artifacts.js` puts every file through
  `createIgnoreFilter`/`shouldIgnore`: built-in defaults, then `.gitignore`
  (root + nested), then `.socraticodeignore`. The surviving
  `ignore: ["**/node_modules/**", "**/.git/**"]` in the glob is now only a
  subtree-pruning optimisation over two of the chain's own defaults, and the
  source says so. Through **1.12.x** none of this was true — the walk honoured
  no ignore file at all — so which half applies is a version question, and the
  boundary is 1.13.0.
- **Rooted at the artifact directory is the part that surprises.**
  `createIgnoreFilter` is called with the *artifact* path, so it reads
  `<artifact>/.gitignore` and `<artifact>/.socraticodeignore` — **the
  `.socraticodeignore` you add in Phase 4 at the repo root does not reach an
  artifact at `./alembic/versions/`.** Measured on 1.13.2: with `*.sql` in a
  repo-root `.socraticodeignore`, a `versions/` artifact still embedded
  `002_b.sql`; moving the same line into `versions/.socraticodeignore` dropped
  it, and a nested `versions/sub/.gitignore` dropped a file under `sub/` too.
  Re-measured on 1.14.0 with an artifact at `./docs/plans`
  ([#315](https://github.com/gregoryfoster/skills/issues/315)): a file listed in
  the project-root file was still embedded, and listed in
  `docs/plans/.socraticodeignore` it was dropped. Only that top-level
  `.socraticodeignore` is read — unlike `.gitignore`, a nested one is not
  (`dist/services/ignore.js`). Rooting it there is deliberate — it also keeps
  an artifact declared at `./build/openapi/` from ignoring *itself*, since the
  relative paths no longer start with `build/`.
- **The built-in defaults now apply INSIDE an artifact, which can drop content
  you wanted.** `__pycache__`, `*.pyc`, `dist`, `build`, `out`, `target`,
  `_build`, `deps`, `obj`, `coverage`, `vendor`, `.tox`, `*.lock`, `*.log`,
  `*.map`, `*.min.js` and the rest of `DEFAULT_IGNORE_PATTERNS`
  (`dist/services/ignore.js`) match at any depth below the artifact root;
  `/venv`, `/env`, `bin/Debug` and `bin/Release` are anchored to it. So an
  artifact pointed at `./docs/` silently loses a Sphinx `docs/build/`, and one
  pointed at a directory of generated `*.lock` fixtures embeds none of them.
  Nothing errors and nothing is logged above debug — the only visible trace is
  a chunk count lower than you expected. **Check the artifact subtree for
  default-ignored names you meant to keep.** To rescue one, negate the
  **directory itself** in an ignore file inside the artifact path — measured on
  1.13.2, `!build` re-includes `build/keep.md`, while `!build/keep.md` and
  `!build/**` do not: gitignore cannot re-include a file whose parent directory
  is excluded, and the `ignore` package enforces that. `node_modules` and
  `.git` cannot be rescued at all — the glob prunes those subtrees before the
  chain ever sees them.
- **The binary guard works now, and the bytecode hazard is gone with it.**
  Through 1.12.x the guard was present but could not fire: the server read each
  file with `fsp.readFile(filePath, "utf-8")` inside a `try/catch` commented
  *"skip unreadable files (binary, permissions, etc.)"*, and that call does not
  throw on binary input — it returns U+FFFD replacement characters — so every
  compiled file took the *success* branch. On CannObserv/observo an artifact at
  `./alembic/versions/` picked up the `__pycache__/` every test run drops
  there: **70 `.pyc` files, 32 of the artifact's 86 chunks compiled bytecode**,
  and a `codebase_context_search` for the migration head answered with
  decompiled bytecode as its top hit (filed as `giancarloerra/SocratiCode#116`,
  fixed in #117). On 1.13.x the file is read as a `Buffer` and sniffed with
  `isBinaryContent` before decoding, and `__pycache__`/`*.pyc` are in the
  default ignore list besides — so bytecode is excluded twice over. Measured on
  observo at 1.13.2: 72 `.pyc` under `./alembic/versions/` and the artifact
  indexes **57 chunks** — the without-bytecode figure plus the migrations added
  since, not the 86 that bytecode produced.
  `PYTHONPYCACHEPREFIX` is still worth setting for the *code index* and for a
  tidy tree, but it is no longer load-bearing for artifacts.
- **Staleness parity, and the residual that is left.** `mcp-driver.mjs
  health-check` judges a directory artifact by its **newest descendant** mtime
  (#225). Its walk mirrors the server's exclusions — `dot: false` plus the
  transcribed `DEFAULT_IGNORE_PATTERNS` (#270) — because anything counted that
  the server never embeds reports a byte-identical artifact `stale` with a
  remedy that cannot clear it: re-indexing does not bring in the file whose
  mtime moved (#235). A newer mtime only **nominates** an artifact, though:
  `git checkout`, a local merge, `git stash pop` or `touch` rewrite identical
  bytes, and `codebase_update` — which compares content hashes and manifest
  entries — then re-embeds nothing and the finding recurs daily (#326). So
  each nominee is hashed the way the server hashes it and compared with the
  `contentHash` on its `socraticode_metadata` point: equal is `touched`, and
  silent; different is `stale`. What the driver does **not** mirror is the
  chain's other two layers — artifact-local `.gitignore`/`.socraticodeignore`,
  and virtualenvs found by marker — so it refuses to hash a directory holding
  one, and a nominee it cannot hash, or whose stored hash it cannot read, is
  reported as a **note** ("content unverified"), not a defect.
  `codebase_update` settles it either way, and is a no-op when nothing moved.
  **A manifest edit can go unreported** (#956): only a source newer than the
  index nominates, so an edited `description` never does, nor a `path` pointed
  at an older file. The store then keeps the old description, which is never
  embedded, or the old file's chunks, until the next `codebase_update` or
  `codebase_context_search` re-embeds the artifact. The search does so before
  it ranks.
- **Store parity — listed is not present.** `codebase_context`'s
  `✓ indexed (N chunks, <time>)` is the server's per-artifact metadata, not
  its points. After a full rebuild on CannObserv/cannobserv#464 (1.14.0:
  `codebase_remove`, `codebase_context_remove`, then `codebase_index` twice)
  both status tools listed eight artifacts indexed while the context
  collection held points for two; three of the six empty ones had index times
  newer than their sources, so they passed every check above. So
  `health-check` counts each listed artifact's points in the store — one
  read-only `points/count` per artifact, filtered on `artifactName`, with the
  server's own environment — and names any with none as a defect (#333). An
  unreadable store, or a non-zero count that disagrees with the listing (a run
  in flight moves both), is a note. The repair is `codebase_context_remove`,
  then `codebase_context_index`, which re-embeds every artifact without a hash
  skip; `codebase_update` cannot help, since the metadata says nothing
  changed. The cause is not isolated: some metadata outlived
  `codebase_context_remove`, and the collection was recreated after artifacts
  were stamped. SocratiCode 1.15.0 fixes a collection-create race
  (giancarloerra/SocratiCode#176) that may be one cause.
- **Each `name` must be unique** (case-insensitive) — the server rejects
  duplicates at parse time, aborting the whole run. When you split one category
  into multiple entries, give each a distinct name (as the template's
  `env-example`/`pyproject` do), not the shared category label twice.
- **Never point at real secrets.** Include `.env.example`, never `.env`. If the
  project keeps secrets in a tracked file, don't add it as an artifact.
- **Exact schema shape may drift** between SocratiCode versions. If
  `codebase_context_index` rejects the manifest, run `codebase_status` — it
  reports how many artifacts it parsed — and reconcile against the installed
  version's docs. The `{name, path, description}` shape above matches the server
  resolved by `npx -y socraticode` as of 2026-07.

## Per-stack starting points

| Stack | Likely artifact sources (files / dirs) |
|---|---|
| FastAPI (this org) | `./alembic/versions/`, `./AGENTS.md`, `./docs/`, `./deploy/app.service`, `./pyproject.toml` |
| Click CLI | `./AGENTS.md`, `./docs/`, `./pyproject.toml`, a named config file (e.g. `./ruff.toml`) |
| PHP / WordPress (Bedrock) | `./composer.json`, `./config/`, a named SQL dump (e.g. `./db/schema.sql`), `./docs/`, a named theme layout (e.g. `./resources/views/layouts/app.blade.php`) |

## Three failure modes — shape aborts, shape aborts *silently*, a bad path skips

The server treats these differently, and the fix differs:

- **Shape errors abort the whole run.** A `paths` array, an empty/missing/
  non-string `path`, or a duplicate `name` throws at manifest-parse time — nothing
  indexes, `codebase_context_index` fails outright. This is the #76 bug.
- **…and the abort is invisible from `codebase_status`.** The status handler
  wraps its artifact block in a `try/catch` marked "non-critical", and
  `getArtifactStatusSummary()` returns null whenever `artifacts` is missing or
  empty — which is exactly what a rejected manifest looks like. So the
  `Context artifacts:` line is **omitted entirely**: `codebase_index` completes,
  `codebase_context_index` throws where nobody is looking, and the repo reads as
  a contented `artifacts 0/0` with zero context search. A legacy top-level array
  lands precisely here. Run `validate-manifest` (above) rather than trusting a
  green status — this is #85's gotcha K.
- **A well-formed but non-resolving `path` skips only that artifact.** The server
  `stat()`s each path inside a per-artifact `try/catch`; a path that doesn't exist
  is logged and skipped, and the *other* artifacts still index. It surfaces not as
  a hard error but as a **short count** — `artifacts N/N` reports fewer indexed
  than configured. This is exactly why Phase 5 gates on `artifacts N/N` matching.
  Under the **driver fallback** it's worse than a quiet undercount: the driver
  only completes when `indexed >= configured` and keeps re-nudging context
  indexing while artifacts lag, so a permanently-missing path never satisfies the
  predicate and the run **blocks until `INDEX_TIMEOUT_MS` (2h default)** — another
  reason to verify paths first.

So: get the *shape* right or Phase 4 dies; get every *path* right or Phase 5
quietly comes up short — no error, but `artifacts N/N` never reaches parity.
Verify each path resolves before committing:

```bash
# Each path in the manifest should exist:
for p in ./AGENTS.md ./docs/plans/ ./alembic/versions/; do
  test -e "$p" && echo "ok   $p" || echo "MISS $p"
done
```

Any `MISS` → drop that category from the manifest rather than shipping a path
that skips at index time and leaves `artifacts N/N` short.

### Reading an empty or stale context search

The generated doc's `codebase_context_search` note compresses this
([#329](https://github.com/gregoryfoster/skills/issues/329)). No answer has a
second cause a correct manifest cannot rule out: on CannObserv/power-map#454 the
path resolved, the run *completed*, and the artifact still was not indexed.
`codebase_status` gives a count and never a name, so `codebase_context`, which
lists each artifact's status, is the only way to tell the two apart
([#214](https://github.com/gregoryfoster/skills/issues/214)). A third case
*returns* an answer: the artifact is indexed and **stale** — an edited file, or
a new file under a directory artifact like `docs/plans/`, leaves the count at
N/N with superseded chunks embedded. Three of observo's fourteen artifacts were
behind their sources while the check reported `14/14`
([#225](https://github.com/gregoryfoster/skills/issues/225)). That usually
costs a wait, not a wrong answer: `codebase_context_search` re-indexes changed
artifacts before it searches, so the first search after an edit pays the
re-embed inline, and old chunks reach an answer only when that staleness check
itself errors — it is logged and the search proceeds anyway.
`codebase_context` does not re-index, which is why a listing can sit at N/N
while artifacts lag. It prints each artifact's index time: compare that with
the source — for a directory, its newest file, not the directory's own
timestamp — and read a newer source as a nominee rather than an edit, since a
checkout or merge restamps bytes it did not change. The daily check hashes
each nominee to settle it (**Staleness parity**, above), and `codebase_update`
settles it too, re-embedding nothing where neither the content nor the manifest
entry changed.

A fourth case answers nothing from an artifact every listing calls indexed:
`✓ indexed`, a fresh index time, and no chunks in the store. `codebase_context`
cannot show it, since its listing is the metadata that survived; the daily
check counts the store and names it (**Store parity**, above). The repair is
`codebase_context_remove` then `codebase_context_index`, not
`codebase_update`, which skips an artifact whose content and manifest entry
match its metadata
([#333](https://github.com/gregoryfoster/skills/issues/333)).

## Index exclusions — `.socraticodeignore`

Phase 4 writes this at the repo root, alongside the manifest.

It's layered on the built-in
defaults + `.gitignore` (gitignore syntax) and is essentially mandatory for any
repo that vendors skills via `managing-skills` — the submodule trees dominate the
index otherwise (on replicator: 301 files/1038 chunks → 28 files/42 chunks, ~70
min → 84 s once excluded). Every repo bootstrapped by `init-project-fastapi`
(Phase 9 adds those submodules) needs this. Mirror the `extend-exclude` that
`ruff`/`ty` already carry:

```gitignore
# .socraticodeignore — semantic-index exclusions (layered on defaults + .gitignore)
skills-vendor/
skills/
.claude/skills/
```

Here `skills/` and `.claude/skills/` are the `managing-skills` symlink dirs (all
vendored content). **If the project authors first-party skills under `skills/`,
exclude `skills-vendor/` (and `.claude/skills/`) only** — don't drop the project's
own skills from the index. Otherwise adapt to the project's own vendored trees;
add any large generated/data dirs that aren't already in `.gitignore`.

**Two stores, two controls.** This file governs the **code index and the
graph** — `indexer.js` and `code-graph.js` build their filter from the project
path. The **context store** is governed by the manifest. A path excluded from
one stays searchable in the other, which is what makes an exclusion safe to
reason about. The file reaches a directory artifact only when the artifact path
*is* the repo root: the artifact walk builds its filter from the artifact path,
so a subtree artifact reads ignore files inside itself and never this one. The
built-in defaults apply to both. See the Field notes above.

| To… | Change |
|-----|--------|
| Trim what code search and the graph see | this file, at the repo root |
| Trim a directory artifact | a `.gitignore` anywhere inside that artifact's directory, or a `.socraticodeignore` at its top — a nested one is not read |
| Drop an artifact | its entry in the manifest |

### Dated prose — ask whether it leaves the code index

Where the project keeps dated prose — `docs/plans/`, `docs/research/`, an ADR
archive — and the manifest registers it as a directory artifact, **ask the
operator** whether to add it to this file as well. Recommend yes: it stays
searchable through `codebase_context_search`, so nothing is lost, and it stops
competing with source in `codebase_search`. Where it is **not** an artifact,
excluding it makes it unsearchable, so recommend no. Report the answer either
way.

The case for asking, measured on `CannObserv/address-validator` (socraticode
1.14.0, [#315](https://github.com/gregoryfoster/skills/issues/315)): its plans
alone were **981 of 2,677 code-index chunks (36.6%)**, outranking first-party
source on questions the plans answer wrongly, and dated prose was **52% of
everything embedded across both stores**. After excluding plans and research
the code index fell to 1,672 chunks, and the context store stayed at 1,112 with
`design-plans` at 983. Kept in the context store, plans still answer an
unscoped context search: one about a `CHECK` constraint returned a value a
later migration had dropped, which is why the generated doc's schema row
scopes that search with `artifactName`
([`socraticode-doc.md`](socraticode-doc.md)). Crowd-out and staleness go together: plans
are voluminous where the design was iterated, which is where they are most
likely superseded.

## Migrating a legacy top-level array

Phase 4 does this first, as an idempotent audit. The server
requires a top-level **object**; a bare array is rejected outright. If the repo
already carries a manifest whose first non-whitespace character is `[`, rewrite
it as `{"artifacts": [ …the existing array… ]}` before going further, preserving
the entries as-is. This is the same normalize-in-place discipline Phase 3 applies
to the policy block, and it matters more than it looks: when the server rejects a
manifest, `codebase_status` silently omits the artifact line, so the repo indexes
"successfully" and reports `artifacts 0/0` while having **no context search at
all** (gotcha K).
