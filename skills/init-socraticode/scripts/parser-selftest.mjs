#!/usr/bin/env node
// >>> usage
// parser-selftest.mjs — pins mcp-driver.mjs's status PARSERS to fixtures.
//
// The driver decides "is the index done?" entirely by reading codebase_status
// text, so a server-side wording change silently turns completion detection
// into a 2h hang (#85, gotchas H/J). This selftest is the tripwire: run it
// after any server upgrade, or whenever a driver run behaves oddly.
//
// RUN AUTOMATICALLY since #107: tests/structural/test_socraticode_graph_yield.py
// shells out to this file (skipping loudly when node is absent), so the
// pre-commit structural suite pulls the tripwire. It used to be a manual check
// nothing ran, which is not a tripwire. Still run it by hand after a server
// upgrade — the fixtures are the thing that goes stale, and only a human
// comparing them to the new server's output can notice.
//
// Fixtures are synthesized line-for-line from the server's own formatter
// (src/tools/query-tools.ts, socraticode 1.6.1). If the server changes its
// strings, update BOTH the fixtures here and the PARSERS in mcp-driver.mjs.
//
// Usage:
//   node parser-selftest.mjs      # run all assertions; exit 0 all-pass, 1 on failure
//   node parser-selftest.mjs --help
//
// No flags, no network, no server: pure string parsing.
// <<< usage
import { readFileSync, writeFileSync, mkdtempSync, mkdirSync, rmSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import {
  parseEmbedPercent, parseArtifacts, graphReady, indexingInProgress,
  lastOperationFailed, parseLastOpError, indexIncomplete,
  anotherProcessIndexing, indexSettled, validateManifest, MANIFEST_NAME,
  indexStarted, indexAlreadyRunning, runningOperationIsFullIndex,
  contextIndexComplete, indexedZeroChunks,
  searchHasHits, listHasProjects,
  parseGraphCounts, graphYield, graphQueryEmpty, healthProblems,
  parseImportResolution, parseGraphBuilder, graphVerdict, builderFinding,
  compareVersions,
  versionGap, pluginSpecFloats, pinDriftFinding, SEVERITY,
  pinVersion, launchFromPin, resolveServerLaunch,
  pluginServerFromVersionDir, expandVars, launchFromPluginConfig, specVariableOf, pluginLaunchVersion, pluginLaunchRoot,
  GRAPH_YIELD_MIN_EDGES_PER_NODE, GRAPH_YIELD_MIN_NODES,
  GRAPH_UNRESOLVED_WARN_PCT,
  parseContextArtifacts, parseIndexedAt,
  sessionLaunchFromProcesses, isClaudeProcess, launchedSpecOf, exactSpecVersion,
  specDefaultOf, sessionServer, sessionPinFinding, sessionDuplicateFinding,
  storeParity,
} from './mcp-driver.mjs';

if (process.argv.includes('--help') || process.argv.includes('-h')) {
  const self = readFileSync(fileURLToPath(import.meta.url), 'utf8');
  const block = self.split('// >>> usage')[1].split('// <<< usage')[0];
  console.log(block.split('\n').slice(1, -1).map((l) => l.replace(/^\/\/ ?/, '')).join('\n'));
  process.exit(0);
}

let fails = 0;
const eq = (label, got, want) => {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  if (!ok) { fails++; console.log(`FAIL ${label}: got ${JSON.stringify(got)} want ${JSON.stringify(want)}`); }
  else console.log(`ok   ${label}`);
};

const IN_PROGRESS = `Project: /repo
Collection: socraticode_abc
Status: green
Indexed chunks: 300

⚠ Full index in progress
  Phase: embedding chunks
  Progress: 300/6019 chunks embedded (5%)
  Elapsed: 120s

Keep calling codebase_status to check progress until it reaches 100%.

File watcher: active (auto-updating on changes)

Code graph: pending — will be auto-built after indexing completes

Context artifacts: 7 configured, not yet indexed
  Run codebase_context_index or search with codebase_context_search to auto-index.`;

// The exact state the #85 reporter was stuck in: green, done, no percentage.
const COMPLETED = `Project: /repo
Collection: socraticode_abc
Status: green
Indexed chunks: 950

Last operation: Full index — completed
  Files: 120, Chunks: 950
  35s ago (took 812.4s)

File watcher: active (auto-updating on changes)

Code graph: 120 files, 430 edges
  Last built: 10s ago (cached in memory)

Context artifacts: 7 artifacts indexed (131 chunks)`;

const FAILED = `Project: /repo
Collection: socraticode_abc
Status: green
Indexed chunks: 12

Last operation: Full index — FAILED
  Error: Ollama embedding request timed out
  12s ago (ran for 300.0s)

File watcher: inactive

Code graph: not built`;

const INCOMPLETE = `Project: /repo
Collection: socraticode_abc
Status: green
Indexed chunks: 400

⚠ INDEX IS INCOMPLETE — a previous indexing run was interrupted before finishing.
  Files indexed: 40 of 120 discovered
  Chunks stored: 400 (partial)

  Run codebase_index to resume and complete the index.

File watcher: inactive

Code graph: not built`;

const OTHER_PROCESS = `Project: /repo
Collection: socraticode_abc
Status: green
Indexed chunks: 400

⚠ ANOTHER PROCESS (PID 4242) IS ACTIVELY INDEXING this project.
  Files indexed so far: 40 of 120 discovered
  Chunks stored: 400 (partial)

File watcher: inactive`;

// First poll of a RE-index: the server child is fresh (no last-operation record
// yet) but Qdrant still holds the previous run's chunks and the graph is on disk.
const REINDEX_FIRST_POLL = `Project: /repo
Collection: socraticode_abc
Status: green
Indexed chunks: 950

File watcher: active (auto-updating on changes)

Code graph: 120 files, 430 edges
  Last built: 86400s ago

Context artifacts: 7 artifacts indexed (131 chunks)`;

const PARTIAL_ARTIFACTS = `Context artifacts: 2/7 indexed (40 chunks)
  Some artifacts are not yet indexed. Run codebase_context_index to index all.`;

// A first index during infrastructure setup: the server reports 0/0 files for
// however long the Qdrant/Ollama image pulls take (gotcha D). Nothing here may
// read as "no work to do" or as complete.
const INFRA_PHASE = `Project: /repo

⚠ Full index in progress
  Phase: preparing infrastructure
  Progress: 0/0 files
  Elapsed: 40s

Code graph: pending — will be auto-built after indexing completes`;

// The file watcher auto-starts on the first status call and records its own
// completions in the same process. This must not satisfy a full-index gate.
const WATCHER_INCREMENTAL = `Project: /repo
Collection: socraticode_abc
Status: green
Indexed chunks: 950

Last operation: Incremental update — completed
  Files: 2, Chunks: 11
  3s ago (took 0.4s)

File watcher: active (auto-updating on changes)

Code graph: 120 files, 430 edges
  Last built: 10s ago`;

console.log('— in-progress —');
eq('inProgress', indexingInProgress(IN_PROGRESS), true);
eq('pct parsed', parseEmbedPercent(IN_PROGRESS), 5);
eq('not settled', indexSettled(IN_PROGRESS), false);
eq('artifacts "N configured, not yet indexed" → 0/0', parseArtifacts(IN_PROGRESS), { done: 0, total: 0 });

console.log('— completed (the #85 hang state) —');
eq('settled', indexSettled(COMPLETED), true);
eq('pct is null once done (old gate could never fire)', parseEmbedPercent(COMPLETED), null);
eq('artifacts 7/7', parseArtifacts(COMPLETED), { done: 7, total: 7 });
eq('graphReady(status) is FALSE — status never says READY', graphReady(COMPLETED), false);
eq('graphReady(graph_status) is TRUE', graphReady('Code Graph Status\nStatus: READY\nFiles: 120'), true);
eq('not failed', lastOperationFailed(COMPLETED), false);

console.log('— failure states —');
eq('failed detected', lastOperationFailed(FAILED), true);
eq('error message extracted', parseLastOpError(FAILED), 'Ollama embedding request timed out');
eq('failed is not settled', indexSettled(FAILED), false);
eq('incomplete detected', indexIncomplete(INCOMPLETE), true);
eq('incomplete is not in progress', indexingInProgress(INCOMPLETE), false);
eq('other pid detected', anotherProcessIndexing(OTHER_PROCESS), '4242');
eq('other-process not flagged incomplete-and-idle', indexIncomplete(OTHER_PROCESS), false);

console.log('— re-index false-positive guard —');
eq('durable chunks+graph must NOT read as settled', indexSettled(REINDEX_FIRST_POLL), false);

console.log('— infrastructure phase must not read as terminal (gotcha D: image pulls report 0/0 files) —');
eq('infra phase is in progress', indexingInProgress(INFRA_PHASE), true);
eq('infra phase is not settled', indexSettled(INFRA_PHASE), false);
eq('"0/0 files" carries no completed-chunk count', indexedZeroChunks(INFRA_PHASE), false);
eq('a settled run with an empty collection does read as zero-chunk',
  indexedZeroChunks('Status: green\nIndexed chunks: 0\n\nLast operation: Full index — completed'), true);
eq('…and 950 chunks does not', indexedZeroChunks(COMPLETED), false);

console.log('— only a full-index completion settles; a watcher incremental must not (gotcha J) —');
eq('incremental completion is not settled', indexSettled(WATCHER_INCREMENTAL), false);
eq('full-index completion still settles', indexSettled(COMPLETED), true);

console.log('— the READY token comes only from graph_status, never from status text —');
// Documents WHY the status-text fallback was removed rather than kept as
// "drift insurance": the token is absent from a healthy status (asserted
// above), while an unrelated path substring satisfies it.
eq('status text of a healthy index yields no READY token', graphReady(COMPLETED), false);
// The second reason the fallback was retired was that a bare `/READY/i` matched
// the "ready" inside a path like `/srv/already-migrated/…`. Anchoring graphReady
// to the status line (#207) closes that at the source, so the substring no
// longer matches and this now pins the hole SHUT rather than open. The fallback
// stays retired on the first reason alone, which was always the stronger one:
// the token is simply absent from a healthy status.
eq('…and the path substring that once retired the fallback no longer matches',
  graphReady('Project: /srv/already-migrated/api\nCode graph: 120 files, 430 edges'), false);

console.log('— tool replies that report failure by returning a string (gotcha M) —');
eq('index start confirmed', indexStarted('Indexing started in the background for: /repo\n\nIMPORTANT: …'), true);
eq('infra failure is not a start', indexStarted('Infrastructure setup failed:\n\nDocker daemon unreachable'), false);
eq('docker-unavailable is not a start', indexStarted('Docker is not available. Start Docker and retry.'), false);
eq('already-running is not a start…', indexStarted('⚠ Indexing is already in progress for: /repo'), false);
eq('…but is recognized as already running',
  indexAlreadyRunning('⚠ Indexing is already in progress for: /repo\nCannot run codebase_index — please wait'), true);
// Which run is underway decides whether waiting on it can ever finish: only a
// full index produces the completion the driver gates on.
eq('guard naming a full index → wait on it',
  runningOperationIsFullIndex('⚠ Indexing is already in progress for: /repo\n\nOperation: Full index\nPhase: embedding chunks'), true);
eq('guard naming an incremental → re-issue the index once it clears',
  runningOperationIsFullIndex('⚠ Indexing is already in progress for: /repo\n\nOperation: Incremental update\nPhase: scanning'), false);
eq('context index success confirmed', contextIndexComplete('Context Artifacts — Indexing Complete\n\n✓ agent-guidelines'), true);
eq('"No artifacts defined" is not success',
  contextIndexComplete('No artifacts defined in .socraticodecontextartifacts.json at /repo'), false);

console.log('— verification must be ABLE to fail: empty results are prose, not errors (gotchas K/L) —');
eq('real hits pass',
  searchHasHits('Search results for "config" (2 matches):\n\n--- src/app.py (lines 10-20) [python] score: 0.7123 ---\ncode here'), true);
eq('"No results found" fails',
  searchHasHits('No results found for "config" in project /repo.\nMake sure the project has been indexed first using codebase_index.'), false);
eq('"below score threshold" fails',
  searchHasHits('No results above score threshold 0.10 for "config" in project /repo.\n2 results were below the threshold.'), false);
eq('a populated project list passes', listHasProjects('Indexed projects (1):\n  - /repo\n    Collection: socraticode_abc'), true);
eq('the empty-list sentence fails', listHasProjects('No projects have been indexed yet. Use codebase_index to index a project.'), false);

console.log('— graph YIELD: READY is a status, not a result (#107) —');
// Verbatim from CannObserv/usa-wa's codebase_graph_status, the run that filed
// #107: a uv workspace with the standard src layout, where the resolver cannot
// follow packages/<dashed-name>/src/<underscored_module>/ and gives up.
const GRAPH_LOW = `Code Graph Status

Status: READY
Files (nodes): 374
Dependencies (edges): 3
Symbols: 3767
Call edges: 23237
Unresolved: 81.8%`;
const GRAPH_OK = `Code Graph Status

Status: READY
Files (nodes): 374
Dependencies (edges): 1512
Symbols: 3767
Call edges: 23237
Unresolved: 12.4%`;
const GRAPH_TINY = `Code Graph Status

Status: READY
Files (nodes): 6
Dependencies (edges): 0`;

eq('the #107 graph parses', parseGraphCounts(GRAPH_LOW),
  { nodes: 374, edges: 3, symbols: 3767, callEdges: 23237, unresolvedPct: 81.8 });
// The whole point: both of these are READY.
eq('READY does not distinguish them', [graphReady(GRAPH_LOW), graphReady(GRAPH_OK)], [true, true]);
eq('…yield does: the #107 graph is LOW', graphYield(GRAPH_LOW).verdict, 'low');
eq('…and a resolving graph is OK', graphYield(GRAPH_OK).verdict, 'ok');
// `unknown` must never be silently folded into `low`: writing the degraded
// policy asserts a repo's graph is broken, and a repo too small to judge, or a
// status string we could not read, is not evidence of that.
eq('a 6-file repo is UNKNOWN, not LOW', graphYield(GRAPH_TINY).verdict, 'unknown');
eq('an unparseable status is UNKNOWN, not LOW',
  graphYield('Code Graph Status\n\nStatus: BUILDING').verdict, 'unknown');
eq('the threshold is edges/node, and it is stated once',
  graphYield(GRAPH_LOW).edgesPerNode < GRAPH_YIELD_MIN_EDGES_PER_NODE, true);
// Reported beside the verdict, never as it: the share counts every captured
// symbol edge that matched no project symbol, edges into builtins and external
// libraries included, so it runs high on healthy code (#308).
eq('unresolved% is parsed, to report beside the verdict',
  graphYield(GRAPH_LOW).unresolvedPct > GRAPH_UNRESOLVED_WARN_PCT, true);
// v1.14.0 explains the figure on the same line, transcribed from
// CannObserv/cannabis.observer-wordpress. The number must still parse.
eq('…including v1.14.0\'s self-explaining line',
  graphYield('Unresolved: 70.0% of captured symbol edges did not match a project symbol\n'
    + '  Symbol edges are calls, imports, re-exports and type or value references.').unresolvedPct,
  70);
eq('a small graph is not judged by node count alone', GRAPH_YIELD_MIN_NODES, 20);

console.log('— the server-stated advisory and the builder stamp (#207) —');
// Transcribed from a live socraticode 1.13.1, not synthesized: the two below
// are `cannobserv` before and after a rebuild on that server, and the third is
// its sibling `cannabis.observer-wordpress`. That matters — the whole failure
// this gate prevents was reading one of these shapes as another.
const GRAPH_STALE_BUILDER = `Code Graph Status for: /repo

Status: READY
Files (nodes): 621
Dependencies (edges): 37
Last built: 2026-08-31T03:42:35.508Z (761060s ago)
Built by: unknown (persisted before the builder version was recorded)
  Run codebase_graph_build to rebuild with v1.13.1 and confirm this graph reflects the current resolvers.
In-memory cache: no (will load from storage on next query)

Symbol graph (Impact Analysis):
  Files: 621
  Symbols: 6298
  Call edges: 23448
  Unresolved: 79.3%`;
const GRAPH_REBUILT = `Code Graph Status for: /repo

Status: READY
Files (nodes): 627
Dependencies (edges): 2156
Last built: 2026-09-08T23:28:49.837Z (6s ago)
Built by: v1.13.1
In-memory cache: yes

Symbol graph (Impact Analysis):
  Files: 627
  Symbols: 6725
  Call edges: 24996
  Unresolved: 51.1%`;
// The advisory as the server renders it (src/tools/graph-tools.ts), on the
// pre-fix uv workspace measured in upstream #112.
const GRAPH_ADVISORY = `Code Graph Status for: /repo

Status: READY
Files (nodes): 618
Dependencies (edges): 35
Import resolution: 35 of 2959 captured imports resolved to project files (1.2%)
  Most imports did not resolve, so codebase_graph_query, codebase_graph_stats and codebase_impact will under-report dependencies — an empty answer there means unresolved, not independent.
  Expected when a project's imports are mostly external (stdlib, third-party); otherwise the resolver may not support this project's layout.
Last built: 2026-09-08T12:00:00.000Z (6s ago)
Built by: v1.13.1
In-memory cache: yes`;
const GRAPH_STALE_VERSION = GRAPH_REBUILT.replace(
  'Built by: v1.13.1',
  'Built by: v1.12.0 — STALE, this server is v1.13.1',
);

eq('the advisory parses to its three figures', parseImportResolution(GRAPH_ADVISORY),
  { resolved: 35, captured: 2959, pct: 1.2 });
eq('a status with no advisory yields null, not a zero',
  parseImportResolution(GRAPH_REBUILT), null);
// A zero here would assert a collapse the server never stated — the same
// degrade-to-false-verdict error parseGraphCounts exists to avoid.
eq('a truncated advisory yields null, never resolved:0',
  parseImportResolution('Import resolution: 35 of'), null);

eq('a current builder is recognised', parseGraphBuilder(GRAPH_REBUILT),
  { state: 'current', builtBy: '1.13.1', serverVersion: null });
eq('an unstamped graph is `unknown`', parseGraphBuilder(GRAPH_STALE_BUILDER),
  { state: 'unknown', builtBy: null, serverVersion: null });
eq('a stale builder keeps the version that cut the graph',
  parseGraphBuilder(GRAPH_STALE_VERSION),
  { state: 'stale', builtBy: '1.12.0', serverVersion: '1.13.1' });
eq('a pre-1.13.0 server prints no line at all', parseGraphBuilder(GRAPH_OK),
  { state: 'absent', builtBy: null, serverVersion: null });
// #207: the `v` must not be load-bearing. Dropping it is a cosmetic reformat;
// reading it as `unknown` would nag a current graph to rebuild every day.
eq('a version with no `v` prefix is still a version',
  parseGraphBuilder('Built by: 1.13.1'),
  { state: 'current', builtBy: '1.13.1', serverVersion: null });
eq('…and a prerelease keeps its identifier',
  parseGraphBuilder('Built by: v1.14.0-rc.2').builtBy, '1.14.0-rc.2');
eq('…while genuinely unreadable text is still unknown',
  parseGraphBuilder('Built by: some future wording').state, 'unknown');

// #297: the STALE token is believed when present and CHECKED when absent. The
// server volunteering it was the only thing that ever made a graph `stale`, so
// every way of not volunteering it certified an artifact older than the
// resolvers answering queries about it.
eq('a graph older than the running server is stale without the server saying so',
  parseGraphBuilder(GRAPH_REBUILT, '1.14.0'),
  { state: 'stale', builtBy: '1.13.1', serverVersion: '1.14.0' });
eq('…and the handshake version outranks the one the STALE line names',
  parseGraphBuilder(GRAPH_STALE_VERSION, '1.14.0').serverVersion, '1.14.0');
eq('a graph cut by the running server is current',
  parseGraphBuilder(GRAPH_REBUILT, '1.13.1').state, 'current');
// A downgrade, or a plugin cache behind `socraticode@latest`. The artifact is
// at least as good as anything the running resolvers would cut and no action
// repairs it, so it is not a finding.
eq('a builder NEWER than the server is not accused',
  parseGraphBuilder(GRAPH_REBUILT, '1.12.0').state, 'current');
// Null, never a guess: an unreadable version on either side must not
// manufacture the staleness this comparison exists to find.
eq('an unreadable server version compares to nothing',
  parseGraphBuilder(GRAPH_REBUILT, 'nightly').state, 'current');
eq('…and so does no server version at all',
  parseGraphBuilder(GRAPH_REBUILT, null).state, 'current');
eq('release ordering, where both sides are readable',
  [compareVersions('1.12.0', '1.13.1'), compareVersions('1.13.1', '1.13.1'),
    compareVersions('1.14.0', '1.13.1'), compareVersions('1.9.0', '1.10.0')],
  [-1, 0, 1, -1]);
eq('…and null, not 0, where either side is not',
  [compareVersions('nightly', '1.13.1'), compareVersions('1.13.1', null)],
  [null, null]);
// Ordering prereleases against their release is semver's problem, not this
// gate's; equal errs toward saying nothing, which is this file's direction.
eq('a prerelease contributes its numbers and nothing else',
  compareVersions('1.14.0-rc.2', '1.14.0'), 0);
// The finding is what a reader actually sees, and #297 is about it saying
// enough to be self-evident: both versions, and the command that repairs it.
eq('the stale finding names both versions and the repair',
  /v1\.13\.1.*v1\.14\.0.*codebase_graph_build/s.test(
    builderFinding(parseGraphBuilder(GRAPH_REBUILT, '1.14.0'))), true);
// The `unknown` arm renders a version too, and it renders it CONDITIONALLY —
// a graph with no stamp still sits on a server that named itself. Both spellings
// are pinned: an unreviewed string branch reaching a session's context daily is
// what the fixtures exist to stop.
eq('an unstamped graph names the server it is sitting on',
  builderFinding(parseGraphBuilder(GRAPH_STALE_BUILDER, '1.14.0')),
  'graph was persisted before the builder version was recorded, so its edges may '
  + 'predate the current resolvers running here (v1.14.0); run codebase_graph_build');
eq('…and says nothing about a server that named none',
  builderFinding(parseGraphBuilder(GRAPH_STALE_BUILDER)),
  'graph was persisted before the builder version was recorded, so its edges may '
  + 'predate the current resolvers; run codebase_graph_build');
// An un-indexed repo on a current server: the version is recorded, and the
// absence of a graph is still not a defect.
eq('a repo with no graph records the server without accusing anything',
  [parseGraphBuilder(GRAPH_OK, '1.14.0'), builderFinding(parseGraphBuilder(GRAPH_OK, '1.14.0'))],
  [{ state: 'absent', builtBy: null, serverVersion: '1.14.0' }, null]);

// #297's sharpest edge: staleness must not decide WHICH MEASURE RULES. Keying
// the advisory's trustworthiness on `state === 'current'` worked only while
// `current` meant "the server did not say STALE"; once staleness became ours to
// compute, every graph a release behind fell onto our edges/file floor, and an
// orphan-heavy repo the server had just certified would trip it and get variant
// B written into its AGENTS.md. Trust asks what the graph CARRIES; staleness is
// reported beside it.
const ORPHAN_STALE = `Status: READY
Files (nodes): 400
Dependencies (edges): 12
Built by: v1.13.1`;
eq('a graph one release behind keeps the server’s ruling',
  [graphVerdict(ORPHAN_STALE, '1.14.0').verdict, graphVerdict(ORPHAN_STALE, '1.14.0').source],
  ['ok', 'server']);
eq('…and is reported stale beside it, not instead of it',
  /codebase_graph_build/.test(
    builderFinding(graphVerdict(ORPHAN_STALE, '1.14.0').builder)), true);
// The mirror image, which must NOT move: a builder from before the advisory
// shipped recorded no import counts, so the server's silence proves nothing.
eq('a builder predating the advisory still falls back to our arithmetic',
  [graphVerdict(GRAPH_STALE_VERSION).verdict, graphVerdict(GRAPH_STALE_VERSION).source],
  ['ok', 'local']);

// The gate. Each branch is one of the three ways the advisory can be silent,
// plus the case where it speaks.
eq('the advisory rules when present', graphVerdict(GRAPH_ADVISORY).verdict, 'low');
eq('…and it is the server that ruled', graphVerdict(GRAPH_ADVISORY).source, 'server');
// #207: an advisory on a STALE graph judges the resolver that cut it, not the
// running one. Still `low` — the measurement is real — but a rebuild may clear
// it, so the reason must say so before the caller rewrites AGENTS.md.
const ADVISORY_STALE = GRAPH_ADVISORY.replace(
  'Built by: v1.13.1',
  'Built by: v1.13.1 — STALE, this server is v1.14.0',
);
eq('a stale graph’s advisory is still low', graphVerdict(ADVISORY_STALE).verdict, 'low');
eq('…but names the rebuild before variant B',
  /codebase_graph_build/.test(graphVerdict(ADVISORY_STALE).reason), true);
eq('…and a current graph’s advisory says no such thing',
  /codebase_graph_build/.test(graphVerdict(GRAPH_ADVISORY).reason), false);
// The live regression this issue exists for: 37 edges across 621 files reads
// LOW to our arithmetic, and the graph was merely STALE. Rebuilt: 2156 edges.
eq('an unstamped graph falls back to local arithmetic',
  graphVerdict(GRAPH_STALE_BUILDER).source, 'local');
eq('…and our arithmetic still calls that one LOW',
  graphVerdict(GRAPH_STALE_BUILDER).verdict, 'low');
eq('…while naming the staleness as why there was no advisory to read',
  /builder-version stamp/.test(graphVerdict(GRAPH_STALE_BUILDER).reason), true);
eq('a stale VERSION falls back too', graphVerdict(GRAPH_STALE_VERSION).source, 'local');
eq('a current builder with no advisory is OK, per the server',
  [graphVerdict(GRAPH_REBUILT).verdict, graphVerdict(GRAPH_REBUILT).source], ['ok', 'server']);
// The R1 hazard: the two thresholds do not nest, so a repo the server certified
// can still trip our edges/file floor. It must not write the degraded policy.
const ORPHAN_HEAVY = `Status: READY
Files (nodes): 400
Dependencies (edges): 12
Built by: v1.13.1`;
eq('an orphan-heavy repo the server certified is NOT called low',
  graphVerdict(ORPHAN_HEAVY).verdict, 'ok');
eq('…but the disagreement is recorded rather than discarded',
  graphVerdict(ORPHAN_HEAVY).disagreement != null, true);
eq('…and a repo with nothing to disagree about records nothing',
  graphVerdict(GRAPH_REBUILT).disagreement, null);
// #207: the tripwire must survive the composed gate. Every assertion above about
// an unreadable status tests `graphYield`, which is exactly why the regression
// this pins was invisible — the composed verdict is what health-check reports.
const GRAPH_RELABELLED = `Status: READY
Files (nodes): 374
Call edges: 23237
Built by: v1.13.1`;
eq('a status whose counts did not parse is UNKNOWN, never a server `ok`',
  graphVerdict(GRAPH_RELABELLED).verdict, 'unknown');
eq('…and it is not attributed to the server, which certified nothing',
  graphVerdict(GRAPH_RELABELLED).source, 'local');
// The small-repo `unknown` is a DIFFERENT case and does defer to the server: the
// counts parsed, there are simply too few files for our ratio to mean anything,
// and a current builder that saw no resolution problem is the better authority.
eq('a repo too small to judge still defers to a current builder',
  graphVerdict(`${GRAPH_TINY}\nBuilt by: v1.13.1`).verdict, 'ok');

// An absent `Built by:` line has two causes, and only one of them is about the
// server's version (#207). Blaming the version for the other states a falsehood
// about the user's install on every un-indexed repo.
const NO_GRAPH = 'No code graph found for: /repo\nRun codebase_graph_build or codebase_index to create one.';
eq('an un-indexed repo does not get blamed on the server version',
  /predates/.test(graphVerdict(NO_GRAPH).reason), false);
eq('…it is reported as having no graph to stamp',
  /no built graph/.test(graphVerdict(NO_GRAPH).reason), true);
eq('…and a build in progress reads the same way',
  /no built graph/.test(graphVerdict('Status: BUILDING\nProgress: 40%').reason), true);
eq('…while a READY graph from an old server IS the version case',
  /predates/.test(graphVerdict(GRAPH_LOW).reason), true);
// READY is read off the status line, not found anywhere in the text: `/READY/i`
// also matches the "ready" inside "already".
eq('"already" is not READY', graphReady('Graph already built'), false);
eq('…and the status line still is', graphReady('Status: READY'), true);

// A pre-1.13.0 server: no advisory, no stamp, so the local gate is all there is
// and must behave exactly as it did before #207.
eq('an old server still gets the #107 verdict unchanged',
  [graphVerdict(GRAPH_LOW).verdict, graphVerdict(GRAPH_LOW).source], ['low', 'local']);
eq('…and a resolving graph on an old server is still ok',
  graphVerdict(GRAPH_OK).verdict, 'ok');

// The builder stamp is a defect in its own right — it names codebase_graph_build,
// which is the #220 test for defect rather than note.
eq('an unstamped graph earns a rebuild finding',
  /codebase_graph_build/.test(builderFinding(parseGraphBuilder(GRAPH_STALE_BUILDER))), true);
eq('a stale builder names the version that cut it',
  /v1\.12\.0/.test(builderFinding(parseGraphBuilder(GRAPH_STALE_VERSION))), true);
eq('a current builder earns no finding',
  builderFinding(parseGraphBuilder(GRAPH_REBUILT)), null);
eq('…and neither does a server too old to stamp',
  builderFinding(parseGraphBuilder(GRAPH_OK)), null);
// `Call edges` is a different statistic and is three orders of magnitude larger
// on exactly the broken graph this gate exists to catch. If a relabelled build
// let it satisfy the dependency-edge matcher, the verdict would flip from `low`
// to a confident `ok` — the worst possible direction for this gate.
eq('"Call edges" must not be mistaken for dependency edges',
  parseGraphCounts('Status: READY\nFiles (nodes): 374\nCall edges: 23237').edges, null);
eq('…and a graph missing its dependency line is UNKNOWN, never ok',
  graphYield('Status: READY\nFiles (nodes): 374\nCall edges: 23237').verdict, 'unknown');
// The failure SHAPE is what makes this invisible: an ordinary sentence, no
// error, which an agent reads as a fact about the code.
eq('empty graph query is prose, not an exception',
  graphQueryEmpty('No dependency information found for this file.'), true);
eq('a real graph answer is not empty',
  graphQueryEmpty('Dependencies of src/app.py:\n  imports: src/db.py'), false);
eq('a stopped container is a health problem',
  healthProblems('Docker: ✓ running\nQdrant: ✗ container not running\nOllama: ✓').length, 1);
eq('an all-green health report has no problems',
  healthProblems('Docker: ✓ running\nQdrant: ✓ healthy\nOllama: ✓ nomic-embed-text present'), []);

console.log('— artifact shapes (gotcha H) —');
eq('partial 2/7', parseArtifacts(PARTIAL_ARTIFACTS), { done: 2, total: 7 });
eq('no line → 0/0', parseArtifacts('Project: /repo\nStatus: green'), { done: 0, total: 0 });
// Both of these parse to 0/0, which is why the MANIFEST is the denominator for
// the declared≠indexed check (#214) and this line never is.
eq('"N configured, not yet indexed" → 0/0 as well',
  parseArtifacts('Context artifacts: 7 configured, not yet indexed'), { done: 0, total: 0 });

// codebase_context, verbatim from a live 13-artifact reply (trimmed to two).
// This is the only per-artifact index status the server offers — the status
// line above counts, it never names.
const CONTEXT_LISTING = `Context Artifacts for: /repo
Config: .socraticodecontextartifacts.json (2 artifacts)

━━━ database-schema ━━━
  Path: ./docs/schema.sql
  Description: PostgreSQL schema.
  Status: ✓ indexed (42 chunks, 2026-08-09T04:46:34.264Z)

━━━ reference-docs ━━━
  Path: ./docs/
  Description: The docs tree.
  Status: ○ not yet indexed

Use codebase_context_search to search across artifacts.`;
eq('per-artifact status is parsed, and the name comes with it',
  parseContextArtifacts(CONTEXT_LISTING).map((a) => [a.name, a.indexed]),
  [['database-schema', true], ['reference-docs', false]]);
// Asymmetric on purpose: an unrecognised status must fall to NOT indexed, or
// the silent-green hole this check closes reopens on the next server reword.
eq('an unknown status is not indexed',
  parseContextArtifacts('━━━ x ━━━\n  Status: ✗ fetch failed')[0].indexed, false);
eq('no artifacts configured → nothing to compare',
  parseContextArtifacts('No context artifacts configured for: /repo'), []);
// The freshness half of the same reply (#225). `indexed` is a PRESENCE check;
// the index time beside it, and the source path above it, are what say whether
// an indexed artifact still matches the file it was built from.
eq('the index time is read off the status line',
  parseContextArtifacts(CONTEXT_LISTING).map((a) => a.lastIndexed),
  ['2026-08-09T04:46:34.264Z', null]);
eq('…and the source path comes with it',
  parseContextArtifacts(CONTEXT_LISTING).map((a) => a.path),
  ['./docs/schema.sql', './docs/']);
// A build that stops printing the timestamp must leave freshness UNJUDGED.
// Reading a missing time as "indexed just now" would rebuild the silent green;
// reading it as stale would make the line noise the cohort learns to skip.
// Listed ≠ present (#333): the chunk count is the server's metadata, and the
// store's own count per artifactName is what says it holds anything.
eq('the listed chunk count is read, null where none is printed',
  parseContextArtifacts(CONTEXT_LISTING).map((a) => a.chunks), [42, null]);
{
  const listed = [
    { name: 'agent-guidelines', indexed: true, chunks: 2 },
    { name: 'design-docs', indexed: true, chunks: 319 },
    { name: 'package-config', indexed: true, chunks: 2 },
    { name: 'pending', indexed: false, chunks: null },
    { name: 'uncounted', indexed: true, chunks: null },
  ];
  const counts = new Map([['agent-guidelines', 0], ['design-docs', 319], ['package-config', 1], ['uncounted', 0]]);
  const parity = storeParity(listed, { counts });
  eq('listed indexed with no points is empty, with or without a listed count',
    parity.empty.map((e) => e.name), ['agent-guidelines', 'uncounted']);
  eq('a non-zero disagreement is a miscount, not an absence',
    parity.miscounted, [{ name: 'package-config', listed: 2, stored: 1 }]);
  eq('a missing collection empties every listed-indexed artifact, and only those',
    storeParity(listed, { missing: true }).empty.map((e) => e.name),
    ['agent-guidelines', 'design-docs', 'package-config', 'uncounted']);
  eq('nothing counted, nothing concluded', storeParity(listed, { counts: null }), { empty: [], miscounted: [] });
}
eq('a status with no timestamp yields no index time',
  parseIndexedAt('✓ indexed'), null);
eq('a bare date is not an index time',
  parseIndexedAt('✓ indexed (42 chunks, 2026-08-09)'), null);

console.log('— manifest validation —');
const tmp = mkdtempSync(join(tmpdir(), 'socraticode-selftest-'));
const write = (obj) => {
  writeFileSync(join(tmp, 'AGENTS.md'), '# real file\n');
  writeFileSync(join(tmp, MANIFEST_NAME), typeof obj === 'string' ? obj : JSON.stringify(obj));
  return validateManifest(tmp);
};
try {
  const ok = write({ artifacts: [{ name: 'agent-guidelines', path: './AGENTS.md', description: 'conventions' }] });
  eq('well-formed manifest passes', [ok.errors.length, ok.count], [0, 1]);

  // The #85 shape: a bare top-level array. The server rejects it and
  // codebase_status then omits the artifact line, so anything that treats this
  // as "0 configured" reports green with no context search at all.
  const legacy = write([{ name: 'agent-guidelines', path: './AGENTS.md', description: 'conventions' }]);
  eq('legacy top-level array is rejected', legacy.errors.length > 0, true);
  eq('…with a migration hint', /wrap it/.test(legacy.errors[0]), true);

  const missingPath = write({ artifacts: [{ name: 'x', path: './nope.md', description: 'd' }] });
  eq('non-resolving path is an error', missingPath.errors.length, 1);

  const dupe = write({ artifacts: [
    { name: 'x', path: './AGENTS.md', description: 'd' },
    { name: 'X', path: './AGENTS.md', description: 'd' },
  ] });
  eq('duplicate name is case-insensitive', /duplicates/.test(dupe.errors.join()), true);

  const plural = write({ artifacts: [{ name: 'x', paths: ['./AGENTS.md'], description: 'd' }] });
  eq('plural "paths" key is caught', /there is no plural field/.test(plural.errors.join()), true);

  const glob = write({ artifacts: [{ name: 'x', path: './docs/**/*.md', description: 'd' }] });
  eq('glob path is caught', /looks like a glob/.test(glob.errors.join()), true);

  rmSync(join(tmp, MANIFEST_NAME));
  eq('absent manifest is not an error', validateManifest(tmp).present, false);
} finally {
  rmSync(tmp, { recursive: true, force: true });
}

// ── the pin, and the drift it trades the install spike for (#295) ───────────
// The severity split is the contract worth pinning. A pin is MEANT to lag, so
// a patch behind has to stay a note or the once-per-day hook cries wolf about
// the design working; a feature gap is a defect because that is where two
// writers can hold different ideas of one shared store's format. Both
// not-measured branches are notes that SAY not-measured — silence there would
// be indistinguishable from a check that never ran.
{
  eq('versionGap: identical', versionGap('1.13.2', '1.13.2'), 'same');
  eq('versionGap: patch only', versionGap('1.13.2', '1.13.9'), 'patch');
  eq('versionGap: minor bump', versionGap('1.13.9', '1.14.0'), 'feature');
  eq('versionGap: major bump', versionGap('1.14.0', '2.0.0'), 'feature');
  // The comparison this would get wrong as strings, and the one the plugin
  // cache actually held while #295 was written.
  eq('versionGap: 1.9 is below 1.13, not above', versionGap('1.9.0', '1.13.0'), 'feature');

  const at = (o) => pinDriftFinding({ pinPath: '/PIN', floatingSpec: 'socraticode@latest', ...o });
  eq('feature gap is a defect', at({ running: '1.13.2', resolves: '1.14.0' }).severity, SEVERITY.defect);
  eq('…and names the re-pin command', /npm install --save-exact --prefix \/PIN socraticode@1\.14\.0/.test(at({ running: '1.13.2', resolves: '1.14.0' }).message), true);
  eq('patch gap is only a note', at({ running: '1.13.2', resolves: '1.13.9' }).severity, SEVERITY.note);
  eq('no gap is still reported', at({ running: '1.14.0', resolves: '1.14.0' }).severity, SEVERITY.note);
  eq('silent registry says NOT measured', /NOT measured/.test(at({ running: '1.13.2', resolves: null }).message), true);
  eq('unknown server version says NOT measured', /NOT measured/.test(at({ running: null, resolves: '1.14.0' }).message), true);
  // Never null: reached only when a pin and a floating plugin both exist, so
  // "nothing printed" would read as "the check never ran".
  eq('every branch returns a finding', [
    at({ running: '1.13.2', resolves: '1.14.0' }), at({ running: '1.13.2', resolves: '1.13.9' }),
    at({ running: '1.14.0', resolves: '1.14.0' }), at({ running: '1.13.2', resolves: null }),
    at({ running: null, resolves: '1.14.0' }),
  ].every((f) => f && f.severity && f.message), true);

  // pluginSpecFloats reads a config tree, so it gets a written one rather than
  // this host's. A pin only diverges from a spec that resolves LATE.
  const cfg = (args, command = 'npx') => {
    const d = mkdtempSync(join(tmpdir(), 'sc-cfg-'));
    const v = join(d, 'plugins', 'cache', 'socraticode', 'socraticode', '9.9.9');
    mkdirSync(v, { recursive: true });
    writeFileSync(join(v, 'mcp.json'), JSON.stringify({ mcpServers: { socraticode: { command, args } } }));
    return d;
  };
  const floatsWith = (args, command) => {
    const d = cfg(args, command);
    const prev = process.env.CLAUDE_CONFIG_DIR;
    process.env.CLAUDE_CONFIG_DIR = d;
    try { return pluginSpecFloats(); } finally {
      if (prev === undefined) delete process.env.CLAUDE_CONFIG_DIR; else process.env.CLAUDE_CONFIG_DIR = prev;
      rmSync(d, { recursive: true, force: true });
    }
  };
  eq('@latest floats', floatsWith(['-y', '--prefer-online', 'socraticode@latest']), 'socraticode@latest');
  eq('a bare name floats too', floatsWith(['-y', 'socraticode']), 'socraticode');
  eq('a range floats', floatsWith(['-y', 'socraticode@^1.13.0']), 'socraticode@^1.13.0');
  eq('an exact version does not', floatsWith(['-y', 'socraticode@1.14.0']), null);
  eq('a recorded path does not', floatsWith(['/opt/socraticode/dist/index.js'], '/usr/bin/node'), null);

  // #742: a path definition's root is what preflight reads its install
  // scripts at; an npx definition has none, so its version is a spec's.
  {
    const d = mkdtempSync(join(tmpdir(), 'sc-root-'));
    const pkg = join(d, 'node_modules', 'socraticode');
    mkdirSync(join(pkg, 'dist'), { recursive: true });
    writeFileSync(join(pkg, 'package.json'), JSON.stringify({ name: 'socraticode', version: '1.16.2' }));
    const byPath = { command: '/usr/bin/node', args: [join(pkg, 'dist', 'index.js')] };
    try {
      eq('a path definition names its package root', pluginLaunchRoot(byPath), pkg);
      eq('…and fixes the version beside it', pluginLaunchVersion(byPath), '1.16.2');
      eq('an npx definition has no root', pluginLaunchRoot({ command: 'npx', args: ['-y', 'socraticode@1.16.2'] }), null);
      eq('…nor does a path with no socraticode above it', pluginLaunchRoot({ command: '/usr/bin/node', args: [join(d, 'x.js')] }), null);
    } finally {
      rmSync(d, { recursive: true, force: true });
    }
  }

  // #327: the session CAN be pinned. Upstream 0c33776 made Claude Code's
  // manifest `.claude-plugin/mcp.json`, whose spec is a variable, and left both
  // root manifests hardcoding @latest — so the tree below is that layout, and
  // reading a root file instead of following plugin.json is the trap it pins.
  const specTree = () => {
    const d = mkdtempSync(join(tmpdir(), 'sc-spec-'));
    const v = join(d, 'plugins', 'cache', 'socraticode', 'socraticode', '1.14.0');
    mkdirSync(join(v, '.claude-plugin'), { recursive: true });
    const def = (spec) => JSON.stringify({ mcpServers: { socraticode: { command: 'npx', args: ['-y', '--prefer-online', spec] } } });
    writeFileSync(join(v, '.claude-plugin', 'plugin.json'), JSON.stringify({ version: '1.14.0', mcpServers: './.claude-plugin/mcp.json' }));
    writeFileSync(join(v, '.claude-plugin', 'mcp.json'), def('${SOCRATICODE_SPEC:-socraticode@latest}'));
    for (const root of ['mcp.json', '.mcp.json']) writeFileSync(join(v, root), def('socraticode@latest'));
    return d;
  };
  const specCfg = specTree();
  try {
    const read = (spec) => {
      const prev = { c: process.env.CLAUDE_CONFIG_DIR, s: process.env.SOCRATICODE_SPEC };
      process.env.CLAUDE_CONFIG_DIR = specCfg;
      if (spec === undefined) delete process.env.SOCRATICODE_SPEC; else process.env.SOCRATICODE_SPEC = spec;
      try { return launchFromPluginConfig(); } finally {
        if (prev.c === undefined) delete process.env.CLAUDE_CONFIG_DIR; else process.env.CLAUDE_CONFIG_DIR = prev.c;
        if (prev.s === undefined) delete process.env.SOCRATICODE_SPEC; else process.env.SOCRATICODE_SPEC = prev.s;
      }
    };
    eq('the live manifest names the variable', read(undefined).specVariable, 'SOCRATICODE_SPEC');
    eq('…and follows plugin.json, not a root manifest', /\.claude-plugin[\\/]mcp\.json/.test(read(undefined).source), true);
    eq('unset, the session floats', pluginSpecFloats(read(undefined)), 'socraticode@latest');
    eq('set to a version, it is pinned', pluginSpecFloats(read('socraticode@1.14.0')), null);
    eq('…at that version', pluginLaunchVersion(read('socraticode@1.14.0')), '1.14.0');
  } finally {
    rmSync(specCfg, { recursive: true, force: true });
  }
  eq('a literal spec names no variable', specVariableOf({ args: ['-y', 'socraticode@latest'] }), null);
  eq('a bare variable is one', specVariableOf({ args: ['${SOCRATICODE_SPEC}'] }), 'SOCRATICODE_SPEC');
  eq('a variable for something else is not', specVariableOf({ args: ['${OTHER:-x}'] }), null);
  eq('the drift defect offers the session pin where it works',
    /SOCRATICODE_SPEC=socraticode@1\.13\.2/.test(at({ running: '1.13.2', resolves: '1.14.0', specVariable: 'SOCRATICODE_SPEC' }).message), true);
  eq('…and not on a build that ignores it',
    /SOCRATICODE_SPEC/.test(at({ running: '1.13.2', resolves: '1.14.0' }).message), false);

  // The REORDERING is the risky half of #295 — the pin sits ahead of the
  // plugin's recorded command, reversing #85 — and it was the half with no
  // fixture. A future edit could restore the old order and every assertion
  // above would still pass, because they only test the decision the pin feeds.
  const pinTree = (version) => {
    const d = mkdtempSync(join(tmpdir(), 'sc-pin-'));
    const pkg = join(d, 'node_modules', 'socraticode');
    mkdirSync(join(pkg, 'dist'), { recursive: true });
    writeFileSync(join(pkg, 'dist', 'index.js'), '');
    if (version !== null) writeFileSync(join(pkg, 'package.json'), JSON.stringify({ name: 'socraticode', version }));
    return d;
  };
  const withEnv = (vars, fn) => {
    const prev = {};
    for (const [k, v] of Object.entries(vars)) { prev[k] = process.env[k]; process.env[k] = v; }
    try { return fn(); } finally {
      for (const [k, v] of Object.entries(prev)) { if (v === undefined) delete process.env[k]; else process.env[k] = v; }
    }
  };

  const pinned = pinTree('1.13.2');
  const pluginCfg = cfg(['-y', '--prefer-online', 'socraticode@latest']);
  try {
    // SOCRATICODE_ENTRY is deliberately cleared: it outranks the pin, so a
    // developer with it exported would otherwise see these pass for the wrong
    // reason.
    const launch = withEnv(
      { SOCRATICODE_PIN_DIR: pinned, CLAUDE_CONFIG_DIR: pluginCfg, SOCRATICODE_ENTRY: '' },
      () => resolveServerLaunch()
    );
    eq('the pin wins over a populated plugin config', launch.pinned, true);
    eq('…and it launches the pin\'s entry, not npx', launch.args[0].startsWith(pinned), true);
    eq('…carrying the version it read', launch.pinVersion, '1.13.2');
    eq('…named in the source, for `resolve` to print', /^pinned install v1\.13\.2 /.test(launch.source), true);

    // Same tree, pin removed: the plugin's command must come back. This is the
    // assertion that fails if the pin ever stops being inert when absent.
    const fallback = withEnv(
      { SOCRATICODE_PIN_DIR: join(pinned, 'nope'), CLAUDE_CONFIG_DIR: pluginCfg, SOCRATICODE_ENTRY: '' },
      () => resolveServerLaunch()
    );
    eq('no pin falls through to the plugin command', fallback.command, 'npx');
    eq('…unchanged, args and all', fallback.args.join(' '), '-y --prefer-online socraticode@latest');
  } finally {
    rmSync(pinned, { recursive: true, force: true });
    rmSync(pluginCfg, { recursive: true, force: true });
  }

  eq('an absent pin resolves nothing', withEnv({ SOCRATICODE_PIN_DIR: join(tmpdir(), 'sc-pin-absent') }, () => launchFromPin()), null);

  // An unreadable version is not a missing pin: the build still launches, and
  // the source says so without claiming a version it could not read.
  const unversioned = pinTree(null);
  try {
    const l = withEnv({ SOCRATICODE_PIN_DIR: unversioned }, () => launchFromPin());
    eq('a pin with no readable version still launches', l.pinned, true);
    eq('…and claims no version', l.pinVersion, null);
    eq('…so the source carries no v-prefix', / v\d/.test(l.source), false);
    eq('pinVersion agrees', pinVersion(unversioned), null);
  } finally {
    rmSync(unversioned, { recursive: true, force: true });
  }

  // ── following plugin.json rather than guessing a filename (#309) ──────────
  // The driver read `mcp.json` while Claude Code reads the dotted `.mcp.json`
  // its own `.claude-plugin/plugin.json` names. Byte-identical in every release
  // so far, which is why nothing caught it; SocratiCode#180 is accepted
  // specifically to make them differ. `mcpServers` is typed
  // `string | array | object`, so all three shapes are pinned here — the inline
  // one is the form the accepted PR spec produces.
  const versionDir = (mcpServers, files) => {
    const d = mkdtempSync(join(tmpdir(), 'sc-vd-'));
    mkdirSync(join(d, '.claude-plugin'), { recursive: true });
    writeFileSync(join(d, '.claude-plugin', 'plugin.json'), JSON.stringify({ name: 'socraticode', mcpServers }));
    for (const [name, body] of Object.entries(files)) writeFileSync(join(d, name), JSON.stringify(body));
    return d;
  };
  const LITERAL = { mcpServers: { socraticode: { command: 'npx', args: ['-y', '--prefer-online', 'socraticode@latest'] } } };
  const DECOY = { mcpServers: { socraticode: { command: 'WRONG', args: [] } } };
  const OVERRIDABLE = { socraticode: {
    command: '${SOCRATICODE_COMMAND:-npx}',
    args: ['-y', '--prefer-online', '${SOCRATICODE_SPEC:-socraticode@latest}'],
  } };
  const resolved = (d) => { const h = pluginServerFromVersionDir(d); return h ? expandVars(h.server) : null; };
  const scrub = (d, fn) => { try { return fn(); } finally { rmSync(d, { recursive: true, force: true }); } };

  let d = versionDir('./.mcp.json', { '.mcp.json': LITERAL, 'mcp.json': DECOY });
  scrub(d, () => {
    eq('a string mcpServers follows the named file', resolved(d).command, 'npx');
    // The regression itself: the dotless file is a decoy, and reading it would
    // have produced `WRONG` while Claude Code launched the real one.
    eq('…and not the dotless decoy beside it', resolved(d).args.join(' '), '-y --prefer-online socraticode@latest');
  });

  d = versionDir(['./.mcp.json'], { '.mcp.json': LITERAL });
  scrub(d, () => eq('an array mcpServers is followed too', resolved(d).command, 'npx'));

  d = versionDir(OVERRIDABLE, {});
  scrub(d, () => {
    eq('an inline mcpServers needs no file at all', resolved(d).command, 'npx');
    eq('…and unset overrides resolve to today\'s exact command',
      resolved(d).args.join(' '), '-y --prefer-online socraticode@latest');
  });

  // An unreadable manifest falls back to the historical filenames, dotted
  // first — the one Claude Code's manifest has always pointed at.
  d = versionDir('./nope.json', { '.mcp.json': LITERAL, 'mcp.json': DECOY });
  scrub(d, () => eq('no usable manifest prefers .mcp.json over mcp.json', resolved(d).command, 'npx'));

  d = versionDir({ socraticode: { command: '${CLAUDE_PLUGIN_ROOT}/dist/index.js', args: [] } }, {});
  scrub(d, () => {
    const hit = pluginServerFromVersionDir(d);
    eq('a bundled engine resolves against the version directory',
      expandVars(hit.server, { CLAUDE_PLUGIN_ROOT: d }).command, `${d}/dist/index.js`);
  });

  // Expansion, which a definition read off disk has not been through.
  eq('an unset variable takes its default', expandVars('${SC_T_UNSET:-npx}'), 'npx');
  eq('an unset variable with NO default stays literal', expandVars('${SC_T_UNSET}'), '${SC_T_UNSET}');
  // `:-` is spelled like the shell and does not behave like it. Measured on
  // Claude Code 2.1.71 with a throwaway plugin: a variable set to the empty
  // string produced an EMPTY argv element, not the default. Absent means
  // undefined here, never merely falsy — matching the host is the whole job,
  // and the shell's reading would diverge from it on exactly this case.
  process.env.SC_T_EMPTY = '';
  try {
    eq('an empty value is a value, not an absence', expandVars('${SC_T_EMPTY:-npx}'), '');
    eq('…and the bare form agrees', expandVars('${SC_T_EMPTY}'), '');
  } finally { delete process.env.SC_T_EMPTY; }
  // CLAUDE_PLUGIN_ROOT is supplied from the version directory, since that is
  // what the host sets it to and a plugin may name a bundled engine with it.
  eq('a supplied variable expands', expandVars('${CLAUDE_PLUGIN_ROOT}/dist/index.js', { CLAUDE_PLUGIN_ROOT: '/pkg' }), '/pkg/dist/index.js');
  eq('expansion reaches into args', expandVars(['-y', '${SC_T_UNSET:-x}']).join(' '), '-y x');
  eq('and into env values', expandVars({ Q: '${SC_T_UNSET:-u}' }).Q, 'u');
  process.env.SC_T_SET = '/opt/node';
  try {
    eq('a set variable wins over the default', expandVars('${SC_T_SET:-npx}'), '/opt/node');
  } finally { delete process.env.SC_T_SET; }
}

// ── the session's launch, off the process table (#332) ──────────────────────
// Every check that called the session pinned read the plugin's definition,
// expanded against its OWN environment — which a settings env block reaches
// whether or not it reached the launch. On watcher and notifier that read
// "pinned at 1.14.0" beside a session on `npm exec socraticode@latest`. The
// table below is the macOS one this was measured on, trimmed: two sessions,
// each with its server, the check under the first one's Bash-tool shell — and
// a `claude mcp list` server beneath the check, which is not the session's.
console.log('— the session\'s launch, off the process table (#332) —');
{
  const EXT = '/Users/u/.vscode/extensions/anthropic.claude-code-2.1.280-darwin-arm64/resources/native-binary/claude';
  const PS = [
    '    1     0 /sbin/launchd',
    ' 1366     1 /Applications/Visual Studio Code.app/Contents/MacOS/Code',
    `28287  1366 ${EXT} --output-format stream-json --verbose -`,
    '28592 28287 npm exec socraticode@latest    ',
    '28804 28592 node /Users/u/.npm/_npx/e467c9db50cb633b/node_modules/.bin/socraticode',
    `16756  1366 ${EXT} --output-format stream-json --verbose -`,
    '16863 16756 npm exec socraticode@1.14.0',
    // The Bash-tool shell: its command line names the binary, and is not one.
    `76647 28287 /bin/bash -c source /Users/u/.claude/shell-snapshots/s.sh && eval 'pgrep -f ${EXT}'`,
    '76700 76647 node /repo/scripts/mcp-driver.mjs health-check /repo',
    '77000 76700 claude mcp list',
    '77001 77000 npm exec socraticode@1.14.0',
  ].join('\n');
  const seen = sessionLaunchFromProcesses(PS, 76700);
  eq('the session\'s own server is read, and no other session\'s',
    [seen.observed, seen.claudePid, seen.spec, seen.servers.map((s) => s.pid)],
    [true, 28287, 'socraticode@latest', [28592]]);
  eq('a server `claude mcp list` started under the check is not the session\'s',
    seen.servers.some((s) => s.pid === 77001), false);
  // A terminal outside any session: its shell descends from the IDE, not a claude.
  const noClaude = sessionLaunchFromProcesses(`${PS}\n 5000  1366 /bin/zsh -l\n 5001  5000 node /repo/check.mjs`, 5001);
  eq('no Claude Code ancestor is not observed, and says so',
    [noClaude.observed, /no Claude Code process/.test(noClaude.reason)], [false, true]);
  const bare = sessionLaunchFromProcesses(`${PS}\n90000  1366 ${EXT} -\n90001 90000 node /repo/check.mjs`, 90001);
  eq('a claude with no server yet is not observed, and names the claude',
    [bare.observed, bare.claudePid], [false, 90000]);
  const two = sessionLaunchFromProcesses(`${PS}\n28593 28287 npx -y socraticode`, 76700);
  eq('two servers with different specs share no spec', [two.observed, two.spec, two.servers.length], [true, null, 2]);
  eq('an orphan reparented to pid 1 is nobody\'s session',
    sessionLaunchFromProcesses('    1     0 init\n  500     1 npm exec socraticode@latest\n  600     1 node check.mjs', 600).observed,
    false);
  eq('an unreadable table is not observed', sessionLaunchFromProcesses('', 1).observed, false);

  // A path definition's launch (#744): a child of the session's claude that
  // runs a file under the definition's package root. These roots do not
  // exist here, so the real-path fallback compares each path as written.
  const ROOT = '/opt/sc/socraticode';
  const KIDS = [
    '30001 28287 /usr/bin/node /opt/sc/socraticode/dist/index.js',
    '30002 28287 /bin/bash -c /opt/sc/socraticode/hooks/x.sh',
    '30003 28287 node --max-old-space-size 4096 /opt/sc/socraticode/dist/index.js',
    '30004 28287 nodejs -r dotenv/config /opt/sc/socraticode/dist/index.js',
    '30005 28287 node /opt/sc/socraticode-fork/dist/index.js',
    '30006 28287 node --inspect /tmp/tool.js /opt/sc/socraticode/dist/index.js',
    '30007 28287 /opt/sc/socraticode/bin/socraticode-native',
    '30008 16756 node /opt/sc/socraticode/dist/index.js',
  ];
  const pathPids = (root, kids = KIDS) => (
    sessionLaunchFromProcesses([PS, ...kids].join('\n'), 76700, { pluginRoot: root }).paths ?? []
  ).map((x) => x.pid);
  eq('a path launch is the first absolute non-option word behind node, nodejs or bun, '
    + 'or an absolute first word; never a shell, a sibling root, an argument, or another session',
    pathPids(ROOT), [30001, 30003, 30004, 30007]);
  eq('a trailing slash on the root changes nothing', pathPids(`${ROOT}/`), [30001, 30003, 30004, 30007]);
  eq('a root with a space in it still matches (CR 3869)',
    pathPids('/Users/u/Application Support/sc/socraticode',
      ['30009 28287 node /Users/u/Application Support/sc/socraticode/dist/index.js']), [30009]);
  eq('without a root, nothing is a path launch, as before #744', pathPids(null), []);
  const pathOnly = sessionLaunchFromProcesses(
    PS.replace('28592 28287 npm exec socraticode@latest', `30001 28287 node ${ROOT}/dist/index.js`), 76700,
    { pluginRoot: ROOT });
  eq('a path launch alone is observed, with no npx server or spec',
    [pathOnly.observed, pathOnly.servers.length, pathOnly.spec, pathOnly.paths.map((x) => x.pid)],
    [true, 0, null, [30001]]);
  eq('sessionServer does not read a path launch alone as several servers',
    sessionServer({ launch: null, plugin: null, checkVersion: null, observed: pathOnly }).basis,
    'no Claude Code plugin definition was found');
  const none = sessionLaunchFromProcesses(PS.replace('28592 28287 npm exec socraticode@latest', ''), 76700,
    { pluginRoot: ROOT });
  eq('seeing neither shape names both', [none.observed, none.reason.includes('npx'), none.reason.includes(ROOT)],
    [false, true, true]);

  eq('Claude Code by its first word, or its second behind an interpreter', [
    EXT, 'claude', 'node /usr/local/bin/claude',
    '/home/u/.local/share/claude/versions/2.1.281 --resume',
    'node /usr/lib/node_modules/@anthropic-ai/claude-code/cli.js',
    `/bin/bash -c exec ${EXT}`, 'node /repo/claude-helper.js', 'npm exec socraticode@latest',
  ].map(isClaudeProcess), [true, true, true, true, true, false, false, false]);

  eq('the launched spec, in each shape npx takes', [
    'npm exec socraticode@1.14.0', 'npx -y --prefer-online socraticode@latest', '/usr/bin/npx -y socraticode',
    'node /usr/lib/node_modules/npm/bin/npx-cli.js -y socraticode@1.2.3',
    'npm exec --yes --package=socraticode@1.14.0 -- true',
    'node /Users/u/.npm/_npx/h/node_modules/.bin/socraticode',
  ].map(launchedSpecOf), ['socraticode@1.14.0', 'socraticode@latest', 'socraticode', 'socraticode@1.2.3', null, null]);
  eq('only an exact spec fixes a version',
    ['socraticode@1.14.0', 'socraticode@latest', 'socraticode', 'socraticode@^1.14.0', null].map(exactSpecVersion),
    ['1.14.0', null, null, null, null]);
  eq('the definition\'s own default is read off its spec argument',
    [specDefaultOf({ args: ['-y', '${SOCRATICODE_SPEC:-socraticode@latest}'] }), specDefaultOf({ args: ['socraticode@1.0.0'] })],
    ['socraticode@latest', null]);

  // sessionServer: what was SEEN outranks what the definition would launch.
  const pinnedDef = {
    command: 'npx', args: ['-y', 'socraticode@1.14.0'], plugin: true, source: 'plugin',
    specVariable: 'SOCRATICODE_SPEC', specInferred: true,
  };
  const s1 = sessionServer({ launch: { plugin: true, source: 'plugin' }, plugin: pinnedDef, checkVersion: '1.14.0', observed: seen });
  eq('an observed floating launch outranks a definition the environment fixed',
    [s1.version, /^observed: .*'socraticode@latest'/.test(s1.basis)], [null, true]);
  const s2 = sessionServer({ launch: { plugin: true, source: 'plugin' }, plugin: pinnedDef, checkVersion: '1.14.0',
    observed: { observed: false, reason: 'outside a Claude Code session' } });
  eq('unobserved, a version from this process\'s environment is said to be inferred',
    [s2.version, s2.inferred, /^inferred from this process's environment/.test(s2.basis), /outside a Claude Code session/.test(s2.basis)],
    ['1.14.0', true, true, true]);
  const s3 = sessionServer({ launch: { source: 'SOCRATICODE_ENTRY' }, plugin: { ...pinnedDef, specInferred: false }, checkVersion: '1.13.0' });
  eq('a literal pin in the definition is not an inference',
    [s3.version, s3.inferred, /^the plugin's definition fixes it/.test(s3.basis)], ['1.14.0', false, true]);

  const missed = sessionPinFinding({ observed: seen, specVariable: 'SOCRATICODE_SPEC', value: 'socraticode@1.14.0' });
  eq('the variable in this process, @latest at the launch: a defect naming both',
    [missed?.severity, /SOCRATICODE_SPEC=socraticode@1\.14\.0 reached this process/.test(missed?.message),
      /'socraticode@latest' \(pid 28592\)/.test(missed?.message), /claudeCode\.environmentVariables/.test(missed?.message)],
    [SEVERITY.defect, true, true, true]);
  const carried = sessionLaunchFromProcesses(PS.replace('npm exec socraticode@latest', 'npm exec socraticode@1.14.0'), 76700);
  eq('a launch carrying the pin is no finding',
    [carried.spec, sessionPinFinding({ observed: carried, specVariable: 'SOCRATICODE_SPEC', value: 'socraticode@1.14.0' })],
    ['socraticode@1.14.0', null]);
  // CR 9: the pin reached one launch, and a second server floats beside it.
  // Naming the variable as missed would send the reader to a step already done.
  const beside = sessionLaunchFromProcesses(`${PS}\n28593 28287 npm exec socraticode@1.14.0`, 76700);
  const second = sessionPinFinding({ observed: beside, specVariable: 'SOCRATICODE_SPEC', value: 'socraticode@1.14.0' });
  eq('a pinned server beside a floating one names the second server, not a missed pin',
    [beside.spec, second?.severity, /reached this process/.test(second?.message),
      /second socraticode server beside the pinned socraticode@1\.14\.0: 'socraticode@latest' \(pid 28592\)/.test(second?.message),
      /claude mcp remove socraticode/.test(second?.message)],
    [null, SEVERITY.defect, false, true, true]);
  eq('nothing observed is no finding — the pin drift says NOT observed instead',
    sessionPinFinding({ observed: { observed: false, reason: 'x' }, specVariable: 'SOCRATICODE_SPEC', value: 'socraticode@1.14.0' }), null);
  eq('a floating value pins nothing to miss',
    sessionPinFinding({ observed: seen, specVariable: 'SOCRATICODE_SPEC', value: 'socraticode@latest' }), null);
  // #746: one spec, two pids — two processes writing one store, which every
  // pin agrees with. The CR 9 shape (two specs, one pid each) is not this.
  const twice = sessionLaunchFromProcesses(`${PS}\n28593 28287 npm exec socraticode@latest`, 76700);
  const dup = sessionDuplicateFinding(twice);
  eq('two servers launched as one spec are a defect naming both pids',
    [twice.spec, dup?.severity, /two servers writing one store/.test(dup?.message),
      /'socraticode@latest' \(pid 28592, pid 28593\)/.test(dup?.message), /claude mcp remove socraticode/.test(dup?.message)],
    ['socraticode@latest', SEVERITY.defect, true, true, true]);
  eq('one server, or one each on two specs, is no duplicate',
    [sessionDuplicateFinding(seen), sessionDuplicateFinding(beside)], [null, null]);
  eq('nothing observed is no duplicate',
    sessionDuplicateFinding({ observed: false, reason: 'x' }), null);
  // CR 4518: beside a pinned server, sessionPinFinding names the unpinned
  // ones already; only the pinned spec's own duplicates are left to say.
  const besideTwice = sessionLaunchFromProcesses(
    `${PS}\n28593 28287 npm exec socraticode@latest\n28594 28287 npm exec socraticode@1.14.0`, 76700);
  eq('two unpinned servers beside the pinned one are the beside finding\'s alone',
    sessionDuplicateFinding(besideTwice, { value: 'socraticode@1.14.0' }), null);
  eq('with no pin to be beside, the same table is a duplicate',
    /as 'socraticode@latest' \(pid 28592, pid 28593\)/.test(sessionDuplicateFinding(besideTwice)?.message), true);
  const pinnedTwice = sessionLaunchFromProcesses(
    `${PS}\n28593 28287 npm exec socraticode@1.14.0\n28594 28287 npm exec socraticode@1.14.0`, 76700);
  const pinnedDup = sessionDuplicateFinding(pinnedTwice, { value: 'socraticode@1.14.0' });
  eq('the pinned spec launched twice beside a floating one is still named',
    [/as 'socraticode@1\.14\.0' \(pid 28593, pid 28594\)/.test(pinnedDup?.message), /@latest/.test(pinnedDup?.message)],
    [true, false]);
  // CR 4519: two path launches from one root are two servers too, as
  // preflight's CR 3871 line says.
  const twoPaths = { observed: true, servers: [], paths: [{ pid: 41, root: '/opt/sc' }, { pid: 42, root: '/opt/sc' }] };
  eq('two path launches from one root are a duplicate',
    [sessionDuplicateFinding(twoPaths)?.severity, /from \/opt\/sc \(pid 41, pid 42\)/.test(sessionDuplicateFinding(twoPaths)?.message)],
    [SEVERITY.defect, true]);
  eq('one path launch is no duplicate',
    sessionDuplicateFinding({ ...twoPaths, paths: twoPaths.paths.slice(0, 1) }), null);

  const unseen = pinDriftFinding({
    running: '1.13.2', floatingSpec: 'socraticode@latest', resolves: '1.14.0', pinPath: '/PIN',
    specVariable: 'SOCRATICODE_SPEC', unobserved: 'outside a Claude Code session',
  });
  eq('an unobserved inferred pin is measured, as a note that says NOT observed — even across a feature gap',
    [unseen.severity, /NOT observed \(outside a Claude Code session\)/.test(unseen.message), /resolves to 1\.14\.0/.test(unseen.message)],
    [SEVERITY.note, true, true]);
  eq('the session-pin remedy names where the variable has to be',
    /in Claude Code's environment when it starts/.test(pinDriftFinding({
      running: '1.13.2', floatingSpec: 'socraticode@latest', resolves: '1.14.0', pinPath: '/PIN', specVariable: 'SOCRATICODE_SPEC',
    }).message), true);
}

console.log(fails ? `\n${fails} FAILED` : '\nall passed');
process.exit(fails ? 1 : 0);
