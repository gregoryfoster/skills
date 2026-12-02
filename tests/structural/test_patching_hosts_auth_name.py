"""patching-hosts: the name rule's `auth`, `requirepass` and `masterauth` (#730).

The name rule (_probe-lib.sh's secret_arg_name) has three readers: live_args
(probe.sh's redacted_cmdline_of, an argv), the backup log (recovery-point.sh's
three calls over a journal line) and the dormant evidence (probe.sh's
quote_line). `requirepass` and `masterauth` name a secret as a name's last
word too (--redis-requirepass=x). Bare `auth` names one only with a value
that isn't a boolean or a mode word, so `auth: required`, `"auth": true` and
`--require-auth yes` read as written, and a switch before another option
(--enable-auth --port 6379) doesn't take that option as its value.

Every row runs through all three readers, under LC_ALL=C as the scripts run,
from the library and probe.sh's own text.
"""

from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

import pytest

from tests.structural.patching_hosts_rig import SKILL, clean_env

SCRIPTS = SKILL / "scripts"


def _block(text: str, start: str, fn: str) -> str:
    begin = text.index(f"\n{start}") + 1
    return text[begin : text.index("\n}\n", text.index(f"\n{fn}() {{")) + 3]


def _readers(rows: list[list[str]]) -> list[tuple[str, str, str]]:
    """Each argv as live_args shows it, and its line as the backup log and
    the evidence quote it."""
    probe = (SCRIPTS / "probe.sh").read_text()
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        (root / "proc" / "1").mkdir(parents=True)
        recs = root / "rows"
        recs.write_bytes(
            b"".join(b"\x1f".join(a.encode() for a in r) + b"\x1e" for r in rows)
        )
        body = (
            f'set -euo pipefail; . "{SCRIPTS / "_probe-lib.sh"}"\n'
            f"{_block(probe, 'ARGS_MAX=', 'redacted_cmdline_of')}\n"
            f"{_block(probe, 'MASK_V=', 'quote_line')}\n"
            f'P_ROOT="{root}"\n'
            "while IFS= read -r -d $'\\x1e' rec; do\n"
            "  printf '%s\\x1f' \"$rec\" | tr '\\037' '\\000' >\"$P_ROOT/proc/1/cmdline\"\n"
            "  redacted_cmdline_of a 1\n"
            "  l=${rec//$'\\x1f'/ }\n"
            '  RW_QUOTE=""; redact_url_spans b "$l"; ws=()\n'
            '  read -r -a ws <<<"$b" || true\n'
            '  redact_words b ${ws[@]+"${ws[@]}"}; redact_pairs b "$b"\n'
            '  quote_line q "$l"\n'
            '  printf \'%s\\x1f%s\\x1f%s\\x1e\' "$a" "$b" "$q"\n'
            f'done <"{recs}"\n'
        )
        r = subprocess.run(
            ["bash", "-c", body],
            capture_output=True,
            text=True,
            env={**clean_env(), "LC_ALL": "C"},
            check=True,
            timeout=120,
        )
    out = [tuple(x.split("\x1f")) for x in r.stdout.split("\x1e")[:-1]]
    assert len(out) == len(rows), r.stderr
    return out  # type: ignore[return-value]


# The issue's secret forms, and their kin: each reader hides the value.
SECRET_ROWS = [
    (["app", "--redis-auth=zq9a01"], "app --redis-auth=<redacted>"),
    (
        ["app", "--auth", "zq9a02", "--port", "6379"],
        "app --auth <redacted> --port 6379",
    ),
    (["app", "--basicAuth", "zq9a03"], "app --basicAuth <redacted>"),
    (["env", "REDIS_AUTH=zq9a04", "app"], "env REDIS_AUTH=<redacted> app"),
    (["app", "basic_auth=zq9a05"], "app basic_auth=<redacted>"),
    (["app", '"redis_auth":', '"zq9a06"'], 'app "redis_auth": "<redacted>"'),
    (["app", "auth:", "zq9a07"], "app auth: <redacted>"),
    (["app", "auth:zq9a08"], "app auth:<redacted>"),
    (["curl", "-H", "X-Auth:", "zq9a09", "u"], "curl -H X-Auth: <redacted> u"),
    (["curl", "https://h/x?auth=zq9a10&a=1"], "curl https://h/x?auth=<redacted>&a=1"),
    (["app", "--redis-requirepass=zq9a11"], "app --redis-requirepass=<redacted>"),
    (["app", "--redis-masterauth", "zq9a12"], "app --redis-masterauth <redacted>"),
    (["app", "--redisRequirepass=zq9a13"], "app --redisRequirepass=<redacted>"),
    (["app", '{"auth":"zq9a14","port":6379}'], 'app {"auth":"<redacted>","port":6379}'),
    # The value's quotes go with it, as --password="x"'s do.
    (["app", '--auth="zq9a15"'], "app --auth=<redacted>"),
    # A value that starts like a plain word but runs on is a secret's.
    (["app", "--redis-auth=yeszq9a16"], "app --redis-auth=<redacted>"),
    (["app", "REDIS_AUTH=Truezq9a17"], "app REDIS_AUTH=<redacted>"),
]
SECRET_IDS = [
    "option-glued",
    "option-next",
    "camel",
    "env",
    "assignment",
    "json-key",
    "pair",
    "pair-glued",
    "header",
    "url",
    "requirepass-last-word",
    "masterauth-last-word",
    "requirepass-camel",
    "json-glued",
    "option-quoted",
    "plain-prefix",
    "env-plain-prefix",
]


@pytest.mark.parametrize("argv, shown", SECRET_ROWS, ids=SECRET_IDS)
def test_an_auth_name_with_a_secret_s_value_hides_it_in_each_reader(argv, shown):
    [(live, log, quoted)] = _readers([argv])
    assert (live, log) == (shown, shown)
    assert "zq9" not in quoted, quoted


# The issue's benign forms: a boolean or a mode word, or no value at all.
PLAIN_ROWS = [
    ["app", "auth:", "required"],
    ["app", "auth:ok"],
    ["app", '"auth":', '"basic"'],
    ["app", '{"auth":true}'],
    ["app", "--http-auth", "basic"],
    ["app", "--require-auth", "yes"],
    ["app", "proxy_auth=on"],
    ["app", "--enable-auth", "--port", "6379"],
    ["env", "REDIS_AUTH=Off", "app"],
    ["curl", "https://h/x?auth=none&a=1"],
    ["curl", "-H", "X-Auth:", "Bearer"],
    ["app", "--redis-auth=", "--port", "6379"],
    ["app", "--Redis-Auth=TRUE"],
]
PLAIN_IDS = [
    "pair-required",
    "pair-glued-ok",
    "json-basic",
    "json-true",
    "http-auth-basic",
    "require-auth-yes",
    "assignment-on",
    "switch-before-option",
    "env-off",
    "url-none",
    "header-scheme",
    "empty",
    "upper-case",
]


@pytest.mark.parametrize("argv", PLAIN_ROWS, ids=PLAIN_IDS)
def test_an_auth_name_with_a_plain_value_reads_as_written(argv):
    [(live, log, quoted)] = _readers([argv])
    line = " ".join(argv)
    assert (live, log, quoted) == (line, line, line)


def test_the_evidence_s_floor_still_hides_auth_s_value_whatever_it_is():
    # CR 2158's pattern hides --auth's value before the rule reads the line
    # (#726), so the evidence hides a plain one too: the floor stays.
    [(live, log, quoted)] = _readers([["redis-server", "--auth", "yes"]])
    assert (live, log) == ("redis-server --auth yes",) * 2
    assert quoted == "redis-server --auth <redacted>"


# A plain value doesn't stop the line's next secret from being read.
MIXED_ROWS = [
    (
        ["app", '{"auth":true,"password":"zq9m01"}'],
        'app {"auth":true,"password":"<redacted>"}',
    ),
    (
        ["app", "--require-auth", "yes", "--password", "zq9m02"],
        "app --require-auth yes --password <redacted>",
    ),
    (
        ["app", "--enable-auth", "--token", "zq9m03"],
        "app --enable-auth --token <redacted>",
    ),
    (
        ["app", "auth:", "basic", "token:", "zq9m04"],
        "app auth: basic token: <redacted>",
    ),
    (
        ["curl", "https://h/x?auth=on&token=zq9m05"],
        "curl https://h/x?auth=on&token=<redacted>",
    ),
]


@pytest.mark.parametrize(
    "argv, shown", MIXED_ROWS, ids=["json", "option", "switch", "pair", "url"]
)
def test_a_plain_auth_value_leaves_the_next_secret_to_the_rule(argv, shown):
    [(live, log, quoted)] = _readers([argv])
    assert (live, log) == (shown, shown)
    assert "zq9" not in quoted, quoted


# Unchanged: names whose last word isn't auth, a --no- boolean, and lines
# that hold auth as a word, not a name.
UNCHANGED_ROWS = [
    ["app", "--oauth", "o1"],
    ["app", "--auth-method", "scram"],
    ["app", "auth_type=x1"],
    ["app", "--authSource", "admin"],
    ["app", "--no-auth", "--port", "1"],
    ["ssh", "-o", "PreferredAuthentications=publickey"],
    ["auth", "required", "pam_unix.so"],
    ["host", "all", "all", "0.0.0.0/0", "md5"],
]


@pytest.mark.parametrize(
    "argv",
    UNCHANGED_ROWS,
    ids=[
        "oauth",
        "auth-method",
        "auth-type",
        "authSource",
        "no-auth",
        "ssh",
        "pam",
        "pg-hba",
    ],
)
def test_a_name_that_only_holds_auth_reads_as_written(argv):
    [(live, log, quoted)] = _readers([argv])
    line = " ".join(argv)
    assert (live, log, quoted) == (line, line, line)


# The review's shapes (CR 3264-3268): each hides its secret in all three
# readers. A list assigned to an auth name is read element by element, as
# at the base; another secret's name, quoted or as a header, isn't an auth
# switch's value; a lone = or : leaves the value to the next word; and a
# value that opens a quote is plain only if the quote closes after its word.
REVIEW_ROWS = [
    ["app", "AUTH=['--password',", "'zq9r01']"],
    ["app", "redis_auth=(--token", "zq9r02)"],
    ["app", "--enable-auth", "X-Api-Key:", "zq9r03"],
    ["app", "proxy_auth:", "token:", "zq9r04"],
    ["redis-cli", "-auth", "'--password',", "'zq9r05'"],
    ["app", "--redis-masterauth", "X-Api-Key:", "zq9r07"],
    ["app", "--password", "token:", "zq9r06"],
    ["app", "--enable-auth", "=", "zq9r08"],
    ["app", "--require-auth", ":", "zq9r09"],
    ["app", '--redis-auth="on zq9r10"'],
    ["app", '"auth":', '"Bearer zq9r11"'],
    ["app", '{"auth":"Basic zq9r12"}'],
    ["app", 'redis_auth="token zq9r13"'],
    ["sh", "-c", "curl -H 'X-Auth: Bearer zq9r14' u"],
    ["app", '"redis_auth":', '" zq9r15"'],
    ["app", "--redis-auth=yes'zq9r16'"],
    ["sh", "-c", "--require-auth=on --password zq9r17"],
    # The verify pass (CR 3272): quote_line's spaced join took another
    # secret's name as the value of one that now matches.
    ["--redis-masterauth=", "--token", '"zq9r18 c"'],
    ["+", "--redis-requirepass", "=", "Authorization:", "Bearer", "zq9r19"],
]


@pytest.mark.parametrize("argv", REVIEW_ROWS, ids=[f"r{i:02}" for i in range(1, 20)])
def test_the_review_s_shapes_stay_hidden(argv):
    [(live, log, quoted)] = _readers([argv])
    for shown in (live, log, quoted):
        assert "zq9" not in shown, (live, log, quoted)


# And the plain ones it found hidden (CR 3266, CR 3268, CR 3269).
REVIEW_PLAIN_ROWS = [
    ["app", "--redis-auth", "=", "on"],
    ["sh", "-c", "REDIS_AUTH=yes exec app --port 1"],
    ["app", "--redis-auth=md5"],
    ["app", "auth:", "trust"],
    ["app", '"auth":', '"scram-sha-256"'],
]


@pytest.mark.parametrize(
    "argv", REVIEW_PLAIN_ROWS, ids=["spaced-equals", "script", "md5", "trust", "scram"]
)
def test_the_review_s_plain_values_read_as_written(argv):
    [(live, log, quoted)] = _readers([argv])
    line = " ".join(argv)
    assert (live, log, quoted) == (line, line, line)


@pytest.mark.parametrize(
    "argv, live, quoted",
    [
        (
            ["app", "--auth", '"--password"', "zq9f1"],
            'app --auth "--password" <redacted>',
            "app --auth <redacted> <redacted>",
        ),
        (
            ["--password=", "--token", '"zq9f2 c"'],
            "--password=<redacted> --token <redacted>",
            '--password=<redacted> "<redacted>"',
        ),
    ],
    ids=["auth-quoted-option", "password-spaced-option"],
)
def test_the_evidence_s_floor_hides_the_value_after_a_name_it_hides(argv, live, quoted):
    # #731: CR 2158's patterns hide the word after --auth or password=, an
    # option too, so the rule can't read it as a name, and its value showed.
    # The floor now hides that value as well, a quoted one inside its
    # quotes (CR 3365). live_args and the backup log
    # read the name (CR 3265, CR 3272).
    [(lv, log, q)] = _readers([argv])
    assert lv == log == live
    assert q == quoted


def _quoted(lines: list[str], timeout: int = 60, fn: str = "quote_line") -> list[str]:
    """Each line as the evidence quotes it, quote_line alone (or fn)."""
    probe = (SCRIPTS / "probe.sh").read_text()
    body = (
        f'set -euo pipefail; . "{SCRIPTS / "_probe-lib.sh"}"\n'
        f"{_block(probe, 'MASK_V=', 'quote_line')}\n"
        f'while IFS= read -r l; do {fn} q "$l"; printf "%s\\n" "$q"; done'
    )
    r = subprocess.run(
        ["bash", "-c", body],
        input="".join(f"{line}\n" for line in lines),
        capture_output=True,
        text=True,
        env={**clean_env(), "LC_ALL": "C"},
        check=True,
        timeout=timeout,
    )
    out = r.stdout.splitlines()
    assert len(out) == len(lines), r.stderr
    return out


# A word the floor hides that the rule reads as a secret's name, with no
# value of its own, hides the value after it too (#731), whichever's it is.
NAME_AFTER_FLOOR = [
    # The next name isn't a plain word: the rule reads it (CR 3365).
    (
        'app --auth "--password" "--token" zq9f3',
        'app --auth <redacted> "--token" <redacted>',
    ),
    ('app --auth "X-Api-Key:" zq9f4', "app --auth <redacted> <redacted>"),
    (
        "app -a '--redis-pass' 'zq9f5 c' --port 1",
        "app -a <redacted> '<redacted>' --port 1",
    ),
    ("password= --token= zq9f6", "password=<redacted> <redacted>"),
    # A quoted name ending in = opens a quote to token='s pattern, which
    # then runs to the line's end (CR 3364): all of it hidden.
    ('app --pass "--token=" zq9f6 --port 1', "app --pass <redacted>"),
    ('app -a "--token" = zq9f7', "app -a <redacted> = <redacted>"),
    ("token: --secret zq9f8", "token: <redacted> <redacted>"),
    # An auth name's value only when it's a secret's (#730).
    ('app --auth "--redis-auth" zq9f9', "app --auth <redacted> <redacted>"),
    ('app --auth "--redis-auth" on', "app --auth <redacted> on"),
    # A name with its value is the floor's value whole.
    ('app --auth "--token=zq9f10" --port 1', "app --auth <redacted> --port 1"),
]


@pytest.mark.parametrize("line, quoted", NAME_AFTER_FLOOR)
def test_a_name_the_floor_hides_hides_its_value_too(line, quoted):
    [q] = _quoted([line])
    assert q == quoted


# A password that starts with a dash, read as the chosen form says (#731):
# the floor keeps it whatever its words, so a password whose last word the
# rule reads as a name (-secret, -x7-token, -hunter2Key) stays hidden, and
# the word after it goes with it. "The floor's value can't be an option"
# and "can't be a word the rule reads as a name" both showed these.
DASHED_PASSWORDS = [
    ('redis-cli -a "-secret"', "redis-cli -a <redacted>"),
    ('redis-cli -a "-secret" ping', "redis-cli -a <redacted> <redacted>"),
    ("redis-cli -a '-x7-token' ping", "redis-cli -a <redacted> <redacted>"),
    ('app --auth "-hunter2Key"', "app --auth <redacted>"),
    ('app --auth "-zq9d1"', "app --auth <redacted>"),
    ("password= -masterauth", "password=<redacted>"),
    # Unquoted after -a or --auth, an option the floor never took
    # (-a --no-auth-warning), and the rule reads -secret as a name and
    # hides the word after it: the password shows, at the base too. An
    # accepted limitation.
    ("redis-cli -a -secret ping", "redis-cli -a -secret <redacted>"),
]


@pytest.mark.parametrize("line, quoted", DASHED_PASSWORDS)
def test_a_dashed_password_after_the_floor_s_name_reads_as_pinned(line, quoted):
    [q] = _quoted([line])
    assert q == quoted


@pytest.mark.parametrize(
    "line, quoted",
    [
        ('password="zq9o1 zq9o2', "password=<redacted>"),
        ("redis-cli -a 'zq9o3 zq9o4", "redis-cli -a <redacted>"),
        ('token: "zq9o5 zq9o6 # redis', "token: <redacted>"),
    ],
)
def test_a_floor_value_whose_quote_stays_open_runs_to_the_line_s_end(line, quoted):
    # CR 3364: a value's quote that doesn't close on its line took only its
    # first word, and the rest showed.
    [q] = _quoted([line])
    assert q == quoted


def test_a_line_of_dense_auth_pairs_is_quoted_in_linear_time():
    # #731: 400 --auth pairs (4 KB) took about 35 s, each substitution
    # scanning the line from its start. Bound: 10 s, under a test's load.
    line = "ExecStart=/app" + " --auth on" * 400
    [q] = _quoted([line], timeout=10)
    assert q.startswith("ExecStart=/app --auth <redacted> --auth <redacted>")
    assert q.endswith("...") and len(q) == 160


def test_a_line_past_qs_max_is_not_quoted():
    # #731: past QS_MAX (4,096 bytes) the line isn't quoted at all. A cut
    # could close no quote it opened, and what isn't read isn't shown.
    line = "ExecStart=/app" + " --auth on" * 4000 + " --password zq9q1"
    [q] = _quoted([line], timeout=10)
    assert q == f"<a line of {len(line)} bytes, not quoted>"


# CR 3365: the word after a hidden name is hidden only when it's plain. A
# name there (-a, password=, auth :, Authorization:, a pair's key) is left
# to the floor and the rule, which hide its value as at the base.
REVIEW_NAME_ROWS = [
    ('--auth "--password" -a zq9r1', "--auth <redacted> -a <redacted>"),
    ('redis-cli -a "-secret" -a zq9r2', "redis-cli -a <redacted> -a <redacted>"),
    (
        'secret: --Token password= "zq9r3 zq9r4"',
        "secret: <redacted> password=<redacted>",
    ),
    (
        'secret: --Token password="zq9r5 zq9r6"',
        "secret: <redacted> password=<redacted>",
    ),
    (
        'password = --token auth : "zq9r7 zq9r8"',
        'password=<redacted> auth: "<redacted>"',
    ),
    (
        'password = --token REDIS_PASS= "zq9r9 zq9r10"',
        "password=<redacted> REDIS_PASS=<redacted>",
    ),
    (
        '--auth "--password" Authorization: Bearer zq9r11',
        "--auth <redacted> Authorization: Bearer <redacted>",
    ),
    (
        'SECRET_KEY = \'X-Api-Key:\' "token":"zq9r12 zq9r13"',
        'SECRET_KEY=<redacted> "token":"<redacted>"',
    ),
]


@pytest.mark.parametrize("line, quoted", REVIEW_NAME_ROWS)
def test_a_name_after_a_hidden_name_keeps_its_own_value_hidden(line, quoted):
    [q] = _quoted([line])
    assert q == quoted
    assert "zq9" not in q


def test_an_open_quote_s_other_quote_still_reads_as_closing():
    # CR 3367, stet: the ' after "x y is kept, as the base keeps a quote a
    # value closes, and the rule drops what follows it (<...>). Read as
    # opening none, it let a glued "x"y' show the line after it.
    [q] = _quoted(["password=\"zq9c1 zq9c2'"])
    assert q == "password=<redacted> <...>"


def test_the_floor_s_caret_is_the_line_s_start_not_the_scan_s():
    # A match right after a quoted value isn't at the line's start
    # (--auth "x y"-a z): the scan doesn't read -a as the floor's name
    # there, as the base's scan from the line's start didn't.
    [m] = _quoted(['--auth "x y"-a z'], fn="mask_secrets")
    assert m == "--auth <redacted>-a z"


def test_qs_max_is_counted_after_the_leading_space():
    # 4,096 bytes are quoted, 4,097 aren't, leading spaces not counted.
    at = "  x" + "y" * 4095
    past = "x" + "y" * 4096
    q_at, q_past = _quoted([at, past], timeout=30)
    assert q_at == ("x" + "y" * 4095)[:157] + "..."
    assert q_past == "<a line of 4097 bytes, not quoted>"
