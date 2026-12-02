"""patching-hosts: two values the evidence's floor never took (#736).

Found by the eighth patching-hosts set (#731, CR 3368 and its fuzz):

1. A quoted whole option: `app "--auth= x"` showed x. The floor's flag
   pattern needs a space or the line's start before the name, and the rule
   reads `"--auth=` as no name.
2. A value after a spaced `:` or `=` that follows a hidden word:
   `PASSWORD "--" : -x` showed -x. The rule hides `"--"` as PASSWORD's
   value, and reads `: -x` as no pair.

Both are hidden in quote_line's last pass only, after the rule. In the
first pass they take away a word the rule reads as a name
(`-a : "--auth" = "x y`), and the line after it then showed: 500 to 1,600
lines of the review's fuzz did (#736's oracle, measured on bash 3.2). And
they run on the line after its 160-character cut, so a value they shorten
doesn't bring text past the cut into view.
"""

from __future__ import annotations

import pytest

from tests.structural.test_patching_hosts_auth_name import _quoted

QUOTED_OPTIONS = [
    ('app "--auth= zq9f1"', 'app "--auth= <redacted>"'),
    ("app '--auth= zq9f2'", "app '--auth= <redacted>'"),
    ('app "-a zq9f3"', 'app "-a <redacted>"'),
    ('x="--auth= zq9f4"', 'x="--auth= <redacted>"'),
]


@pytest.mark.parametrize("line, quoted", QUOTED_OPTIONS)
def test_a_quoted_whole_option_hides_its_value(line, quoted):
    [q] = _quoted([line])
    assert q == quoted


SPACED_SEPARATORS = [
    ('PASSWORD "--" : -zq9f5', "PASSWORD <redacted> : <redacted>"),
    ('PASSWORD "--" = -zq9f6', "PASSWORD <redacted> = <redacted>"),
    ('token "--" : -zq9f7', "token <redacted> : <redacted>"),
    ('password: "--" : zq9f8', "password: <redacted> : <redacted>"),
    # A value whose quote stays open, after a name the floor hid: at the
    # base both words showed.
    ('x -a : "--auth" = "zq9f9 zq9f10', "x -a : <redacted> = <redacted>"),
]


@pytest.mark.parametrize("line, quoted", SPACED_SEPARATORS)
def test_a_value_after_a_spaced_separator_after_a_hidden_word_is_hidden(line, quoted):
    [q] = _quoted([line])
    assert q == quoted


AS_BEFORE = [
    # A quoted option alone, with its value as a word of its own: the
    # shell reads it as -a ok, but neither the floor nor the rule takes a
    # quoted whole option. Shown at the base too, and accepted here; the
    # follow-up's (CR 3416).
    ('echo "-a" ok', 'echo "-a" ok'),
    # CR 2158's password= takes the quoted option already.
    ('"--password= x"', '"--password=<redacted>"'),
    # The accepted limitation stays as pinned (#731).
    ("redis-cli -a -secret ping", "redis-cli -a -secret <redacted>"),
]


@pytest.mark.parametrize("line, quoted", AS_BEFORE)
def test_lines_neither_shape_reaches_read_as_before(line, quoted):
    [q] = _quoted([line])
    assert q == quoted


def test_a_plain_word_after_a_hidden_value_and_a_spaced_colon_is_hidden_too():
    # The cost, accepted: a pair's second word can't be told from a value.
    [q] = _quoted(["PASSWORD x : y"])
    assert q == "PASSWORD <redacted> : <redacted>"


def test_the_rule_still_reads_the_names_the_first_pass_left():
    # In the first pass, the quoted -a would hide '-secret', the name the
    # rule hides the rest of the line by: zq9g4 showed.
    [q] = _quoted(['x "-a : \'-secret\'="masterauth""zq9g3 zq9g4"'])
    assert q == 'x "-a : <redacted> <...>'
    # The first pass takes neither shape.
    assert _quoted(
        ['app "--auth= x"', "PASSWORD <redacted> : x"], fn="mask_secrets"
    ) == ['app "--auth= x"', "PASSWORD <redacted> : x"]


def test_a_value_hidden_after_the_cut_brings_nothing_past_it_into_view():
    line = f'PASSWORD "--" : {"y" * 120} {"a" * 30} zq9cut'
    [q] = _quoted([line])
    assert "zq9cut" not in q
    assert q == "PASSWORD <redacted> : <redacted> " + "a" * 14 + "..."


def test_the_last_pass_keeps_the_quote_within_160_characters():
    # Each value it hides may grow to <redacted>: cut again (CR 3421).
    line = "app" + ' "-a x"' * 30
    [q] = _quoted([line])
    assert len(q) == 160
    assert q.endswith("...")
    assert " x" not in q
