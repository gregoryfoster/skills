# Pin moves on a private library

A pin move on a co-pypi package changes code the service runs without a line of the repo changing. The version distance tells you nothing: one minor can move the surface you depend on, and ten can leave it alone. So every pin move is diffed across the **import closure**, the modules the service actually loads, not across a changelog or a module list. Single-minor moves are no exception ([#454](https://github.com/gregoryfoster/skills/issues/454)).

Both tools come with the co-pypi set (`install.sh --co-pypi`), as marked copies in `scripts/`.

## The run

```bash
scripts/co-pypi.sh uv run --no-project python scripts/co_pypi_wheels.py \
  --dest "$TMP" --version OLD --version NEW <package>...
uv run --no-project python scripts/co_pypi_closure_diff.py OLD NEW --wheels "$TMP"
```

- **The fetch** runs under the wrapper, which is the only place the token exists. It writes each wheel sha256-checked against the index page. `<package>` is each distribution the repo pins to co-pypi.
- **The diff** needs no token. It reads the wheels in place and installs nothing.
  - `--package` defaults to the names `pyproject.toml`'s `[tool.uv.sources]` pins to the `co-pypi` index.
  - `--diff` adds the code-level diff of each `changed` file. That is private source, for reading locally: never post it in a public repo ([#847](https://github.com/gregoryfoster/skills/issues/847)). From version 5 of the set, a report that holds a diff opens with that warning.
  - A missing or unreadable wheel exits 2 and prints the fetch command to run.
- **Then relock** through the wrapper: `scripts/co-pypi.sh uv lock --upgrade-package <package>`.

## The roots

The walk starts from every `.py` file under the roots. They come from:

1. `--root` flags, when given;
2. `.skills/closure_roots`: one path per line from the repo root, blank lines and `#` comments ignored;
3. `src` and `scripts`, each skipped with a note when absent.

A root that a flag or the knob names must exist. List every tree that imports the library, such as an `app/`, a `service/src`, or a client package that imports it. A tree left out is a closure left out.

## Reading the report

The report is Markdown, written to paste into the pin comment, without `--diff`. It then holds file names, verdicts, requirements and import sites; a dynamic import's site quotes its call, and nothing else quotes source.

- **Verdicts:** one line per file in either closure that isn't `identical`.
  - `docstrings-only` and `version-only` are noise by construction.
  - `added` and `removed` mean a module joined or left the closure, not just the wheel.
  - `changed` needs a reader. Open the `--diff` and decide whether the service depends on what moved. The diff can't make that call, which is why no gate runs it.
- **Requires-Dist:** the delta per package. A new or narrowed requirement can move the lock.
- **The limits:** each lists its sites, and the report's last line names all four.
  - **Dynamic imports:** listed, never followed.
  - **`import *`:** a root's or a package file's, followed through a literal `__all__` only. A computed `__all__` is not read.
  - **Non-`.py` files:** schemas, templates, stubs. Compared by bytes only, outside the walk.
  - **Namespace packages:** counted as resolved.

  A site that only moved lines is listed once.
- **Unresolved imports:** a definite import with no module in the wheel, which fails at import time.
- **Not parsed:** files whose imports the walk couldn't follow.

## The pin comment

Keep the report beside the pin it justifies, in `pyproject.toml` or the commit that moves it:

- one line: `OLD → NEW`, the date, and the verdict counts;
- each `changed` file the service depends on, and why it's safe, or the test that now guards it;
- the PR or commit carrying the report, run without `--diff` wherever the repo is public.

The next pin move starts from the line it leaves.
