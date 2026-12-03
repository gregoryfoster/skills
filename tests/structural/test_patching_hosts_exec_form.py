"""patching-hosts: compose's exec form, and the shapes found beside it
(#739, #737, #738).

#739 part 1 is a real form. Compose writes a command, an entrypoint and a
healthcheck's test as a list (its exec form), and the evidence quotes such a
line when it names a component. The rule reads a list's element only when it
is quoted and spaced (``"--requirepass", "x"``). Unspaced or unquoted, every
name showed its value, and ``-a`` showed in every form: the rule never reads
a one-letter option, and the floor needs a space before it.

The rest are contrived: no tool's command line or config file writes them.
Under the operator's stop rule (#516, 2026-12-02), each is hidden where the
same change reaches it, or pinned here as accepted.
"""

from __future__ import annotations

import pytest

from tests.structural.test_patching_hosts_auth_name import _quoted

EXEC_FORMS = [
    'command: ["redis-server","--requirepass","zq9e1"]',
    "command: [redis-server, --requirepass, zq9e2]",
    'command: ["redis-cli", "-a", "zq9e3", "ping"]',
    'test: ["CMD", "redis-cli", "-a", "zq9e4", "ping"]',
    '    test: ["CMD","redis-cli","-a","zq9e5","ping"]',
    'command: ["redis-server","--masterauth","zq9e6"]',
    "command: [app, --token, zq9e7]",
    "command: ['redis-cli', '-a', 'zq9e8']",
    'entrypoint: [ "redis-server", "--requirepass", "zq9e9" ]',
    'command: ["app","--auth","zq9e10"]',
    "args: [redis-cli,-a,zq9e11,ping]",
]


@pytest.mark.parametrize("line", EXEC_FORMS)
def test_compose_s_exec_form_hides_its_value(line):
    [q] = _quoted([line])
    assert "zq9" not in q, q
    assert "<redacted>" in q


EXEC_BENIGN = [
    # No secret's name: read as written.
    'command: ["redis-server","--port","6379"]',
    "command: [redis-server, --port, '6379']",
    'test: ["CMD", "redis-cli", "ping"]',
    'command: ["app","--token-ttl","60","--password-file","/run/secrets/redis"]',
    # auth's value says whether it's a secret's (#730), as the rule reads
    # the spaced form.
    'command: ["app","--auth","on"]',
    "command: [app, --auth, required]",
    # Prose: a comma after an option isn't a list's.
    "use --key, then",
]


@pytest.mark.parametrize("line", EXEC_BENIGN)
def test_an_exec_form_with_no_secret_reads_as_written(line):
    assert _quoted([line]) == [line]


def test_the_spaced_quoted_form_reads_as_before():
    [q] = _quoted(['command: ["redis-server", "--requirepass", "zq9e12"]'])
    assert q == 'command: ["redis-server", "--requirepass", <redacted>]'


# #739 part 2: a quoted option with a spaced = joins as the rule reads an
# unquoted one, so the value after the = is the option's.
QUOTED_SPACED = [
    'app "--requirepass = zq9e13"',
    "app '--api-key = zq9e14'",
    'ExecStart=/app "--masterauth = zq9e15" --port 6379',
]


@pytest.mark.parametrize("line", QUOTED_SPACED)
def test_a_quoted_option_with_a_spaced_equals_hides_its_value(line):
    [q] = _quoted([line])
    assert "zq9" not in q, q


# #739 part 3: a quoted whole option, then its value as a word of its own.
QUOTED_OPTION_WORD = [
    ('app "-a" zq9e16', 'app "-a" <redacted>'),
    ("app '-a' zq9e17", "app '-a' <redacted>"),
    ('redis-cli "-a" zq9e18 ping', 'redis-cli "-a" <redacted> ping'),
]


@pytest.mark.parametrize("line, quoted", QUOTED_OPTION_WORD)
def test_a_quoted_whole_option_hides_the_word_after_it(line, quoted):
    assert _quoted([line]) == [quoted]


def test_a_glued_quoted_value_the_rule_reads_stays_hidden():
    [q] = _quoted(['app --requirepass "zq9e24 x"y --port 1'])
    assert q == "app --requirepass <redacted> --port 1"


def test_an_unspaced_list_s_value_takes_the_rest_of_its_word():
    # The cost: an unspaced list is one word, and the value runs to its
    # end, as the floor's does. A value read to the next comma would show
    # the rest of a secret that holds one.
    [q] = _quoted(['command: ["app","--masterauth=zq9e23","--port","6379"]'])
    assert q == 'command: ["app","--masterauth=<redacted>'


# Accepted, under the stop rule: no tool's command line, compose file or
# unit writes these, and reaching them costs a mechanism of its own, which
# the oracle measured showing what the base hid (patching_hosts_oracle.py,
# the tenth set). Each shows at the base too.
ACCEPTED = [
    # #738: a value glued from quoted pieces is one shell word, but taking
    # it whole as the floor's value showed about 200 fuzz lines again.
    ('--auth "zq9p1""-a zq9p2"', '--auth <redacted> zq9p2"'),
    ('app --auth "zq9p3""-a zq9p4" z', 'app --auth <redacted> zq9p4" z'),
    # #737: mid-line, a secret's bare name, one word, a spaced separator.
    # The last pass's pattern for it showed 4 to 5 fuzz lines again.
    ('/app PASSWORD "--" : zq9p5', '/app PASSWORD "--" : zq9p5'),
    ("ExecStart=/app token x = zq9p6", "ExecStart=/app token x = zq9p6"),
    # #739 part 2 with a colon: an option and a spaced colon, quoted or not.
    # The rule takes the lone colon as the option's value.
    ('app "--masterauth : zq9p7"', 'app "--masterauth <redacted> zq9p7"'),
    ("app --masterauth : zq9p8", "app --masterauth <redacted> zq9p8"),
    # A quoted option's spaced = joins only a one-word value that closes its
    # quote (CR 3515): more words, a quote left open, or a quoted option on
    # its own read as at the base.
    (
        'app "--requirepass = zq9p13 zq9p14"',
        'app "--requirepass <redacted> zq9p13 zq9p14"',
    ),
    ('app "--requirepass = zq9p15', 'app "--requirepass <redacted> zq9p15'),
    ('app "--requirepass" = zq9p16', 'app "--requirepass" <redacted> zq9p16'),
    # A list with a space before its commas, the same way; and an unquoted
    # list value holding a space.
    (
        'command: ["redis-server" , "--requirepass" , "zq9p9"]',
        'command: ["redis-server" , "--requirepass" <redacted>, "zq9p9"]',
    ),
    (
        "command: [redis-server, --requirepass, zq9p10 zq9p11]",
        "command: [redis-server, --requirepass, <redacted> zq9p11]",
    ),
]


@pytest.mark.parametrize("line, quoted", ACCEPTED)
def test_a_contrived_shape_reads_as_pinned(line, quoted):
    assert _quoted([line]) == [quoted]
