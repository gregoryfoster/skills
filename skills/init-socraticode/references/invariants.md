# Invariants a phase already enforces

`SKILL.md`'s **Key invariants** carries only constraints stated nowhere else.
These seven are enforced by a phase and are recorded here as the standard that
phase is meeting — read the phase for what to do, this for why it is the bar.
Gotcha letters are rows of [`troubleshooting.md`](troubleshooting.md).
The last four moved here verbatim in
[#287](https://github.com/gregoryfoster/skills/issues/287), to pay for the
external store's procedure under the `SKILL.md` ratchet: Phases 4 and 5 state
each of them.

- **Completion is three signals, not one.** Never declare done at "100%
  embedded" — require the index run reported complete AND graph READY AND
  artifacts N/N (troubleshooting gotcha C). None of the three is a percentage:
  the progress line disappears when the run finishes, so waiting to observe
  "100%" is waiting for something that will never arrive (gotcha J).
- **Gate the graph on yield, not on status.** `READY` says a build finished, not
  that it resolved anything: usa-wa reported READY over 3 edges across 374 files
  (gotcha N; a src-layout resolver defect, fixed in 1.13.0). Measure edges per file, and on a `low` verdict write the degraded
  policy rather than failing the install — a policy that points at broken
  tooling is worse than no policy, because empty output reads as "no dependents"
  rather than "tool failed" ([#107](https://github.com/gregoryfoster/skills/issues/107)).
- **A failed last operation is a finding, not a footnote.** `codebase_status`
  records it and nothing used to read it outside an in-flight index run. Phase 6
  fails on it; the once-per-day health hook reports it if it appears later. On
  usa-wa an `Incremental update — FAILED (fetch failed)` sat unreported for
  ~21h behind three green lights ([#107](https://github.com/gregoryfoster/skills/issues/107)).
- **The driver is a fenced fallback, not the default.** Prefer native tools;
  reach for `mcp-driver.mjs` only when the session won't expose the tools even
  after a restart. It owns its child process — no `pkill -f`.
- **Artifacts are project-adapted, not verbatim.** Both the policy block and
  `.socraticodecontextartifacts.json` must name this project's real files/paths.
  Each artifact is `{name, path, description}` — `path` is a **single literal
  file or directory**, never an array and never a glob (the server `stat()`s it;
  a directory indexes recursively).
- **Exclude vendored skill trees.** Any repo that vendors skills via
  `managing-skills` must ship a `.socraticodeignore` (`skills-vendor/`, `skills/`,
  `.claude/skills/`) or the submodule content dominates the index. Every
  `init-project-fastapi` repo qualifies.
- **The file watcher is ephemeral.** Don't promise persistent auto-update from a
  one-shot run; it needs the plugin daemon live in an interactive session
  (gotcha E). Don't leave an orphaned node process to fake it.
