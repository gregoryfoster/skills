# Completion table (Phase 16)

The report template for the `init-project-fastapi` skill's Phase 16. Present it after the Phase 0 scratch clone is cleaned up.

Then present a completion table. Every **To do** row stays in it: until those are done, the service isn't running anywhere. Branch-point rows show the choice made (or "skipped" when the branch was disabled):

| Component | Status |
|---|---|
| SSH deploy key | Configured |
| Git remote | `git@github-<PROJECT_NAME>:<GITHUB_ORG>/<PROJECT_NAME>.git` |
| Python tooling | Python `<PYTHON_VERSION>` (Ubuntu `<HOST_RELEASE>`'s), uv, pytest (+timeout), ruff, ty (non-gating), uv_build |
| FastAPI skeleton | `src/api/main.py` (lifespan + /health[+/ready][+/api/v1 authed]), `src/core/logging.py`, `src/core/log_config.json` |
| Shape | `<SERVICE_SHAPE>` — when worker, in place of the FastAPI skeleton: `src/worker.py`, `src/core/liveness.py`, `src/core/health.py` + their tests |
| Bind | `<BIND>` — when tailnet: `scripts/tailnet_bind.sh` + `tailnet_exec.sh`, `tests/deploy/test_tailnet_bind.py` |
| Settings | `src/core/config.py` (`<SETTINGS_STYLE>`) |
| Auth | `<AUTH_STYLE>` — when header-token: `require_api_key` + `tests/api/test_auth.py` |
| Admin UI | `<ADMIN_UI>` — when htmx: `src/api/admin/`, `src/templates/`, `src/static/vendor/htmx.min.js` (vendored), `require_admin` + `tests/api/test_admin.py` |
| Database | `<DB_BACKED>` — when yes: `src/core/database.py`, `src/core/db_safety.py`, `src/core/models[.py\|/]` (`<MODELS_LAYOUT>`, ULID PKs), `alembic/` |
| Lint profile | `<LINT_PROFILE>` |
| Layout | `<LAYOUT>` |
| CI | `<GITHUB_CI>` — when yes: `.github/workflows/ci.yml`, `tests/ci/test_ci_workflow.py`; when pre-commit: also `tests/ci/test_gate_workflow.py`; either one: also `scripts/ci_tested.sh`, and `scripts/ci_service.sh` with `DB_BACKED=yes` |
| Tests scaffold | `tests/conftest.py`, `tests/test_health.py`, `tests/core/test_logging.py`, `tests/core/test_config.py`, `tests/api/` |
| Deploy | `<DEPLOY_TARGET>` — when releases: `scripts/deploy.sh` + `deploy_hooks.sh`, `deploy/<PROJECT_NAME>-api.service` (`-worker` for a worker), `tests/deploy/`, `DEPLOYMENT.md` |
| Drift check | With releases: `scripts/deploy_drift.py`, its tables and units. **Its timer stays off** until the operator makes its monitor (`DEPLOYMENT.md`) |
| Private index | `<PRIVATE_INDEX>` — when co-pypi: index + sources, `scripts/co-pypi.sh` + `co_pypi_token.py` + `co_pypi_wheels.py` + `co_pypi_closure_diff.py`, `tests/test_co_pypi.py` + `test_co_pypi_wheels.py` + `test_co_pypi_closure_diff.py`, CI's WIF step |
| Vendor submodules | `gregoryfoster/skills`, `obra/superpowers` |
| Skills | Vendor skills symlinked, no local override (one `reviewing-code`, one `shipping-work`) + `.claude/skills/` discovery symlinks + `.skills/doctor.sh` |
| GH issue | `#<ISSUE>` open: the merge closes it (or `Refs`, left open) |
| Pull request | `#<m>` open, for the user to merge |
| `main`'s ruleset | To do, by the user: [`landing.md`](landing.md) says when |
| The machine | **To do:** [`host-setup.md`](host-setup.md), steps 1 to 13. The tag and grants, the VM, its disk cleanup and its first patch run |
| The service on it | **To do:** steps 14 to 19. Its database, credentials, user and first deploy |
| What reports on it | **To do:** steps 20 to 25. Drift, liveness, disk, the daily report and patch due |
| The repo's other skills | **To do:** steps 26 to 29. Dependabot, code search, the weekly context measure, the agents' token |
| Phase 0 scratch | Cleaned up (`<SKILL_TMP>` removed) |
