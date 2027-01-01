# Core config files (Phase 3)

Literal file contents for the `init-project-fastapi` skill's Phase 3. Create each file at the repo root, substituting parameters. `pyproject.toml` has its own reference — [`pyproject-toml.md`](pyproject-toml.md).

## The host's release

`HOST_RELEASE` is the Ubuntu release the service runs on. A release build runs `uv sync --locked --python /usr/bin/python<PYTHON_VERSION>`, and uv refuses an interpreter outside `requires-python`. So the project declares its host's own Python, once, everywhere ([#958](https://github.com/gregoryfoster/skills/issues/958)):

| `HOST_RELEASE` | `<PYTHON_VERSION>` | `<PYTHON_TAG>` | `<CI_RUNNER>` | `<POSTGRES_MAJOR>` |
|---|---|---|---|---|
| `24.04` | `3.12` | `py312` | `ubuntu-24.04` | `16` |
| `26.04` | `3.14` | `py314` | `ubuntu-26.04` | `18` |

`<PYTHON_VERSION>` goes in `.python-version`, `requires-python`, AGENTS.md and the deploy hooks' `PYTHON`. `<PYTHON_TAG>` is ruff's `target-version`. CI needs no setting for it: `setup-uv`'s uv reads `.python-version`. `<CI_RUNNER>` and `<POSTGRES_MAJOR>` go in CI's workflow, so the tests run on the release and the Postgres the service does. Never `ubuntu-latest`, which GitHub moves: it's 26.04 now, whatever the host runs. For a host moving to a newer release later, raise all of them in one change.

## `.python-version`

```
<PYTHON_VERSION>
```

## `.gitignore`

Standard Python + project ignores:

```
# Python
__pycache__/
*.py[oc]
build/
dist/
wheels/
*.egg-info

# Virtual environments
.venv

# Environment / secrets
.env
env

# Coverage
htmlcov/
.coverage
coverage.xml

# IDE
.idea/
.vscode/
*.swp
*.swo

# Machine-specific Claude Code settings (local permissions, env, linked projects)
.claude/settings.local.json

# Git worktrees
.worktrees/

```

## `.pre-commit-config.yaml`

Use the latest stable rev from `https://github.com/astral-sh/ruff-pre-commit/releases`, kept in step with the pyproject ruff pin:

```yaml
repos:
  - repo: https://github.com/astral-sh/ruff-pre-commit
    rev: v0.17.8  # update to latest stable
    hooks:
      - id: ruff-check
        args: [--fix]
      - id: ruff-format
```

## `CLAUDE.md`

```
@AGENTS.md
```

## `README.md`

Setup, dev server, test commands; link to `docs/COMMANDS.md`. (Phase 7b appends a "Deploy" section linking `DEPLOYMENT.md` when `DEPLOY_TARGET=releases`.)
