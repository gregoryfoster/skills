"""patching-hosts: the knob's `report` directive (#486).

`report <vm> <url> <key-file>` says where a host's daily report goes. The
install and the reporter read it through `read-knob.sh`, and so does an
executor, which carries the key file through a move.

What this file pins:

- one line holds all three, so a host can't be half-configured;
  `read-knob.sh` prints `report: {vm, url, key_file, at, line}`, or null;
- `at HH:MM` after the three is the timer's UTC time (#753), or null;
- the VM's name is a name, never a glob; the URL is http or https with no
  user, query or fragment; the key file is an absolute path, which the
  reader never opens;
- a malformed line never echoes its values: a URL may be private;
- a line in a `[host <glob>]` section is `report-glob`, and that host
  reports nothing: one VM's name for every host it matches would be taken
  as that VM's reading, or refused (the operator's D3, 2026-12-01);
- an exact section beats the global lines, as any one-value directive's;
- nothing about a report line stops a patch run but a malformed one, as
  any malformed line does.
"""

import pytest

from tests.structural.test_patching_hosts_knob import _kinds, _read

LINE = "report web-1 http://inventory.example.ts.net:8000 /etc/inventory/key"


def test_a_report_line_resolves_to_its_three_values_and_line(tmp_path):
    out = _read(tmp_path, f"posture scheduled\n{LINE}\n")
    assert out["report"] == {
        "vm": "web-1",
        "url": "http://inventory.example.ts.net:8000",
        "key_file": "/etc/inventory/key",
        "at": None,
        "line": 2,
    }
    assert out["findings"] == []
    assert out["report_only"] is False


def test_no_report_line_is_null(tmp_path):
    assert _read(tmp_path, "posture scheduled\n")["report"] is None


def test_an_exact_section_beats_the_global_line(tmp_path):
    out = _read(
        tmp_path,
        f"posture scheduled\nreport other http://a.example /k\n[host web-1]\n{LINE}\n",
    )
    assert out["report"]["vm"] == "web-1"
    assert out["report"]["line"] == 4


def test_a_report_line_in_a_glob_section_is_a_finding_and_reports_nothing(tmp_path):
    out = _read(
        tmp_path,
        f"posture scheduled\n[host web-*]\n{LINE}\n",
    )
    assert out["report"] is None
    assert _kinds(out) == ["report-glob"]
    # A finding about the report, not a reason to stop patching.
    assert out["report_only"] is False


def test_a_glob_line_is_reported_even_where_an_exact_one_wins(tmp_path):
    out = _read(
        tmp_path,
        "posture scheduled\n[host web-*]\nreport web http://a.example /k\n"
        f"[host web-1]\n{LINE}\n",
    )
    assert out["report"]["vm"] == "web-1"
    assert _kinds(out) == ["report-glob"]


def test_a_glob_line_for_another_host_says_nothing_here(tmp_path):
    out = _read(tmp_path, f"posture scheduled\n[host db-*]\n{LINE}\n")
    assert out["report"] is None
    assert out["findings"] == []


@pytest.mark.parametrize(
    "line",
    [
        "report web-1 http://a.example",
        "report web-1 http://a.example /k extra",
        "report Web-1 http://a.example /k",
        "report web-* http://a.example /k",
        "report -web http://a.example /k",
        "report " + "a" * 64 + " http://a.example /k",
        "report web-1 ftp://a.example /k",
        "report web-1 http://user:secret@a.example /k",
        "report web-1 http://a.example/?token=secret /k",
        "report web-1 http://a.example/path#frag /k",
        "report web-1 a.example /k",
        "report web-1 http://a.example etc/inventory/key",
    ],
    ids=[
        "two",
        "four",
        "upper-vm",
        "glob-vm",
        "leading-hyphen",
        "long-vm",
        "ftp",
        "userinfo",
        "query",
        "fragment",
        "no-scheme",
        "relative-key",
    ],
)
def test_a_malformed_report_line_is_malformed_and_never_echoed(tmp_path, line):
    out = _read(tmp_path, f"posture scheduled\n{line}\n")
    assert out["report"] is None
    assert _kinds(out) == ["malformed"]
    assert out["report_only"] is True
    message = out["findings"][0]["message"]
    for secret in ("secret", "a.example", "/k", "#frag"):
        assert secret not in message, message


def test_a_url_with_a_port_and_path_parses(tmp_path):
    out = _read(
        tmp_path, "posture scheduled\nreport web-1 https://10.0.0.5:8443/inv/ /k\n"
    )
    assert out["report"]["url"] == "https://10.0.0.5:8443/inv/"


# --- #753: the report's schedule --------------------------------------------------


def test_at_sets_the_timers_time(tmp_path):
    out = _read(tmp_path, f"posture scheduled\n{LINE} at 06:40\n")
    assert out["report"]["at"] == "06:40"
    assert out["findings"] == []


@pytest.mark.parametrize(
    "tail",
    ["at 24:00", "at 6:40", "at 06:60", "on 06:40", "at", "at 06:40 extra"],
)
def test_a_schedule_that_isnt_at_hh_mm_is_malformed(tmp_path, tail):
    out = _read(tmp_path, f"posture scheduled\n{LINE} {tail}\n")
    assert out["report"] is None
    assert "malformed" in _kinds(out)
    assert out["report_only"] is True
