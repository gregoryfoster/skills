"""patching-hosts: the knob's `patch-due` directive (#625).

`patch-due <monitor-id> [<key-file>] [<url>]` turns on the hourly patch-due
check for a host: the co-status monitor it checks in to, the key file the
unit loads as a credential, and co-status's monitors base. Absent, nothing
is installed.

What this file pins:

- the monitor is a ULID, as co-status mints one and the drift check takes
  it (#641); `read-knob.sh` prints `patch_due: {monitor, key_file, url,
  line}`, or null;
- the key file defaults to `/etc/patching-hosts/status-checkin.key` (the
  operator's call, 2026-12-14), its own path, never the disk GC's; the URL
  to the drift check's base. Each optional value is told apart by its
  shape: an absolute path, or an http(s) URL with no user, query or
  fragment, as the report's is; either order;
- a malformed line never echoes its values;
- a line in a `[host <glob>]` section is `patch-due-glob`, and the host
  gets no check: one monitor for every host it matches would hear each
  host's check-ins as one host's;
- an exact section beats the global lines.
"""

import pytest

from tests.structural.test_patching_hosts_knob import _kinds, _read

MONITOR = "01ARZ3NDEKTSV4RRFFQ69G5FAV"
DEFAULT_KEY = "/etc/patching-hosts/status-checkin.key"
DEFAULT_URL = "http://status:9000/api/v1/monitors"


def test_a_monitor_alone_takes_the_default_key_and_url(tmp_path):
    out = _read(tmp_path, f"posture scheduled\npatch-due {MONITOR}\n")
    assert out["patch_due"] == {
        "monitor": MONITOR,
        "key_file": DEFAULT_KEY,
        "url": DEFAULT_URL,
        "line": 2,
    }
    assert out["findings"] == []
    assert out["report_only"] is False


@pytest.mark.parametrize(
    "tail",
    [
        "/etc/status/key http://status.example:9000/api/v1/monitors",
        "http://status.example:9000/api/v1/monitors /etc/status/key",
    ],
    ids=["key-then-url", "url-then-key"],
)
def test_a_key_file_and_a_url_are_told_apart_by_their_shape(tmp_path, tail):
    out = _read(tmp_path, f"posture scheduled\npatch-due {MONITOR} {tail}\n")
    assert out["patch_due"]["key_file"] == "/etc/status/key"
    assert out["patch_due"]["url"] == "http://status.example:9000/api/v1/monitors"


def test_a_url_alone_keeps_the_default_key(tmp_path):
    out = _read(
        tmp_path, f"posture scheduled\npatch-due {MONITOR} https://status.example\n"
    )
    assert (out["patch_due"]["key_file"], out["patch_due"]["url"]) == (
        DEFAULT_KEY,
        "https://status.example",
    )


def test_no_patch_due_line_is_null(tmp_path):
    assert _read(tmp_path, "posture scheduled\n")["patch_due"] is None


def test_an_exact_section_beats_the_global_line(tmp_path):
    other = "01BX5ZZKBKACTAV9WEVGEMMVRZ"
    out = _read(
        tmp_path,
        f"posture scheduled\npatch-due {other}\n[host web-1]\npatch-due {MONITOR}\n",
    )
    assert (out["patch_due"]["monitor"], out["patch_due"]["line"]) == (MONITOR, 4)


def test_a_line_in_a_glob_section_is_a_finding_and_checks_nothing(tmp_path):
    out = _read(tmp_path, f"posture scheduled\n[host web-*]\npatch-due {MONITOR}\n")
    assert out["patch_due"] is None
    assert _kinds(out) == ["patch-due-glob"]
    assert out["report_only"] is False


@pytest.mark.parametrize(
    "line",
    [
        "patch-due",
        f"patch-due {MONITOR} /k http://status.example /j",
        "patch-due 01arz3ndektsv4rrffq69g5fav",
        "patch-due 01ARZ3NDEKTSV4RRFFQ69G5FA",
        "patch-due 01ARZ3NDEKTSV4RRFFQ69G5FAU",
        f"patch-due {MONITOR} etc/status/key",
        f"patch-due {MONITOR} /k /j",
        f"patch-due {MONITOR} http://a.example http://b.example",
        f"patch-due {MONITOR} http://user@status.example",
        f"patch-due {MONITOR} http://status.example/?secret=1",
        f"patch-due {MONITOR} ftp://status.example",
    ],
    ids=[
        "none",
        "four",
        "lower",
        "short",
        "letter-u",
        "relative-key",
        "two-keys",
        "two-urls",
        "userinfo",
        "query",
        "ftp",
    ],
)
def test_a_malformed_line_is_malformed_and_never_echoed(tmp_path, line):
    out = _read(tmp_path, f"posture scheduled\n{line}\n")
    assert out["patch_due"] is None
    assert _kinds(out) == ["malformed"]
    message = out["findings"][0]["message"]
    for value in ("status.example", "/k", "secret", "01arz", "etc/status"):
        assert value not in message, message
