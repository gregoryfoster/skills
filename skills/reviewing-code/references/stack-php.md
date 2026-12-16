# Stack: PHP

Loaded when `gather-context.sh`'s Stack section lists `framework php`: a
`composer.json` at the root, or one git tracks one level under `themes/` or
`plugins/`. Written for Composer-managed WordPress monorepos (Bedrock + Sage
11).
These lines add to SKILL.md's, phase by phase. A dimension here that shares a
name with one in SKILL.md's Phase 2 replaces it; the rest add to the list.

## Phase 1

The script runs `composer validate --no-check-publish` at root and at every `themes/*/` or `plugins/*/` directory whose `composer.json` git tracks (never a gitignored plugin, a dot-directory or a submodule: a repo reviews only its own code), plus `php -l` on changed PHP files.

- Identify all files touched and their roles (theme vs plugin vs `web/app/` infra)
- Check the live site if UI changes are involved (browser screenshot)
- Run the app to catch runtime errors (e.g., `wp acorn view:clear` after Blade changes)

## Phase 2: dimensions

- **Data integrity** — schema constraints, migration safety, ACF field-group integrity
- **Convention compliance** — AGENTS.md patterns (logging, naming, style), `composer.lock` integrity, PSR-12
- **Documentation** — do AGENTS.md, README.md, and PHPDoc reflect changes?
- **Bedrock conventions** — `web/app/` only; `.env`-only secrets; no edits to WP core
- **Sage 11 patterns** — service providers in `app/Providers/`, View composers in `app/View/Composers/`, Blade templates in `resources/views/`
- **ACF JSON sync drift** — flag missing pulls/pushes for `acf-json/` changes
- **WP hooks** — actions/filters/registration sanity (priority, accepted args, hook timing)
- **SQL safety** — `$wpdb->prepare()` required for any interpolated SQL; flag raw `$wpdb->query()` with concatenation
- **Formatting** — `pint` violations are findings
- **Asset build** — remind about `yarn bud build` when `resources/assets/` changes
- **Security** — no hardcoded credentials; output escaping (`esc_html`, `esc_attr`, `esc_url`); nonce checks on form handlers

## Phase 3.5: the lint gate

- Run the lint/format gate against changed files and report any violations as findings:
  - `vendor/bin/pint --test` (skip with a note if `vendor/bin/pint` is not installed)

## Documentation sweep

If changes affect schema, new APIs, user-facing behavior, deployment, or theme/plugin inventory — flag missing documentation updates as numbered findings. Spot-check AGENTS.md and README for drift: file paths still valid, conventions still match the code, skill inventory still complete.
