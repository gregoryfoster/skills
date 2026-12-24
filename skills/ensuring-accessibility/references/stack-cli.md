# Stack: command-line tools (Click, bash, macOS)

Loaded when `detect-surface.sh` prints `surface shell`,
`surface python-cli` or `uncounted python`, or `detect-stack.sh` prints `framework click`. Shell
scripts are in scope by default (settled 2026-12-21). A repo whose
`scripts/` are only for its developers can say so with `exclude:` in the
contract, and put a user-facing one back with `include:`.

**Python scripts outside `[project.scripts]`** are named by
`detect-surface.sh`'s `uncounted python` lines, by directory, and are no
surface until the repo says so (power-map had 64 under `scripts/`). Ask which
of them a person runs. Those follow the rules below, and go in
`a11y_cli_commands` for the CLI guard, with `surface: cli` in the contract.

## Why a CLI has a11y rules

CHI '21's "Accessibility of Command Line Interfaces" watched 12 developers who
use screen readers
([Google Research](https://research.google/pubs/accessibility-of-command-line-interfaces/)).
- **What makes CLIs hard.** Output is unstructured text: there are no
  landmarks and no headings, so a screen reader scans it line by line.
  Tables and long scrolling output are the hardest. Redrawn lines (spinners,
  progress bars) are re-read on every frame, or lost.
- **What GitHub CLI changed** (2.72, May 2025)
  ([GitHub](https://github.blog/changelog/2025-05-01-improved-accessibility-features-in-github-cli)):
  - static text in place of redrawing spinners;
  - a prompter that doesn't redraw;
  - only the 16 ANSI colours, so the user's terminal theme sets the contrast.

WCAG reaches software through WCAG2ICT. The criteria that bite in a terminal:
- 1.4.1, colour alone;
- 1.3.1, structure;
- 2.2.2, moving content;
- 3.3.1 and 3.3.3, errors.

## Rules

| Rule | Criterion |
|---|---|
| **Colour is off when** `NO_COLOR` is set to anything non-empty ([no-color.org](https://no-color.org/)), when `TERM=dumb`, or when the stream isn't a terminal. Test each stream on its own: `[ -t 1 ]` for stdout, `[ -t 2 ]` for stderr. A `--no-color` flag, where one exists, wins over the environment. If the tool honours `FORCE_COLOR`, say in `--help` which of the two wins | 1.4.1 |
| **Never colour alone.** Every coloured status carries its word: `ERROR:`, `WARN:`, `ok`, `FAIL`. A ✓ or ✗ is paired with a word too: VoiceOver reads emoji names, slowly, and some terminals render them as boxes | 1.4.1, 1.1.1 |
| **No animation off a terminal, and an opt-out on one.** No spinner, progress bar or `\r` redraw when the stream isn't a TTY. On a TTY, an environment variable or flag turns animation into one static line per step ("Working…", then "Done") | 2.2.2 |
| **The 16 ANSI colours only.** No 256-colour or truecolour codes, and no background colours: the terminal theme owns contrast | 1.4.3 |
| **Data on stdout, messages on stderr.** One record per line; `--json` (or TSV) for anything structured. A table for people also has a plain form: one `key: value` per line, or tab-separated with a header ([clig.dev](https://clig.dev/)) | 1.3.1 |
| **A summary line** at the end of long output ("3 failed, 12 passed"), so nobody has to scan for it | 1.3.1 |
| **Errors say what failed and what to do**: the file, the flag, the next command. Exit codes are listed in `--help` | 3.3.1, 3.3.3 |
| **No prompt the user can't answer with a flag.** A prompt in a non-interactive shell hangs a screen-reader user's session as surely as an agent's | 2.1.1 |
| **`--help` is plain text**: the usage line first, no colour, no box drawing | 1.3.1 |

## bash and macOS

One gate decides colour for the whole script:

```bash
use_color() {  # $1: the fd to test, 1 or 2
  [[ -z ${NO_COLOR:-} && ${TERM:-} != dumb && -t $1 ]]
}
if use_color 2; then RED=$'\033[31m' RESET=$'\033[0m'; else RED='' RESET=''; fi
echo "${RED}ERROR:${RESET} no config at $path" >&2   # the word is there either way
```

- **A literal escape is a finding** when it appears without the gate:
  `\033[`, `\e[` or `\x1b[` written straight into an `echo` or `printf`.
- **A `printf '\r'` redraw is a finding** when it isn't inside an `-t`
  check.
- **On macOS, check with VoiceOver plus Terminal** (⌘F5). Run the command,
  then read the output with VO-arrow keys: is the summary findable? Is a
  table readable row by row?
- **Scripts here may run on bash 3.2.** The gate above uses nothing newer.

## Click and other Python CLIs

- **Click's own handling.** `click.echo` and `click.secho` strip ANSI styles
  when the output isn't a terminal, unless `color=True` forces them.
  - Don't force colour.
  - Click doesn't read `NO_COLOR`: 8.5.1's `should_strip_ansi` checks only
    whether the stream is a terminal. Pass `color=False` when `NO_COLOR` is
    set. `guard`'s `test_a11y_cli.py` checks this under a pty.
- **Progress bars.**
  - A `click.progressbar` or `rich` progress bar must not redraw when the
    stream isn't a terminal.
  - `rich` honours `NO_COLOR` and `TERM=dumb`; check your progress widget
    does too.
- **Help text.** `--help` text comes from docstrings: keep them plain, and
  list exit codes.

## Guards

CLIs have no scanner. The guard is a test (tier `other`, `runs-at: commit`):

- **The colour test.** Run each entry point, or each user-facing script,
  with `NO_COLOR=1`, then again with stdout and stderr piped, and assert no
  `\x1b[` anywhere in the output.
- **The status-word test.** Force an error and a success, and assert the
  status words (`ERROR:`, `ok`) are present without colour.
- **The redraw test.** With the stream piped, assert no `\r`.
- **The escape lint.** A grep lint over the scripts finds literal escape
  sequences outside the colour gate.

```python
def test_no_ansi_when_piped(tmp_path):
    env = {**os.environ, "NO_COLOR": "1"}
    r = subprocess.run(["bash", "scripts/deploy.sh", "--help"], capture_output=True, text=True, env=env)
    assert "\x1b[" not in r.stdout + r.stderr
```

## Stack-specific findings `audit` looks for

- A colour escape without the gate.
- A status shown only by colour or symbol.
- A spinner or `\r` without a TTY check.
- 256-colour or truecolour codes, or a background colour.
- A table with no plain or JSON form.
- A prompt with no flag.
- An error with no next step.
