"""patching-hosts' daily report: report.sh end to end, and sending it (#486).

The cohort's inventory service takes one reading a day from each host; a
host with none for 36 hours gets no plan. `report.sh` builds the reading
key by key from the probe's facts and its own reads, and POSTs it with the
host's key.

What this file pins, against #486's contract as the service holds it
(issuecomment-7314948327, -7315482995, -7326789228):

- the report's top-level keys are the contract's, in its order; `vm` is the
  knob's report line's, never `hostname`'s, which on `<name>-next` during a
  move is the wrong name;
- the probe runs into report.sh's own temp dir, with --no-language, and
  that dir is gone after; the host's /var/lib/apt/lists is never named;
- a probe that fails is `probe: null`, and the report is still sent;
- candidates are null unless the probe read them against lists it fetched,
  and a class the class pattern refuses nulls them without failing the
  push; the journal names the field and the pattern, never the value;
- the key reaches curl on stdin: never in argv or the environment; a key
  file of more than one line, or none, refuses;
- 201 and 200 exit 0; 401, 403, 413 and 422 exit 3, a 422 with the
  service's path; a 5xx or a transport error is retried once, then exits 4;
- with no report line, or one only in a glob section, it doesn't report.
"""

import json

import pytest

from tests.structural.patching_hosts_report_rig import KEY, KNOB, READ_AT, ReportHost
from tests.structural.patching_hosts_rig import dispatcher
from tests.structural.test_patching_hosts_class_key import ONDREJ_INST, POLICY

TOP = [
    "schema",
    "vm",
    "read_at",
    "hostname",
    "image_conf",
    "tailscale",
    "probe",
    "disk_gc",
    "disk",
    "runtimes",
]
LIBC = "Inst libc6 [2.39-0ubuntu8.3] (2.39-0ubuntu8.4 Ubuntu:24.04/noble-security [arm64])\n"


@pytest.fixture(scope="module", autouse=True)
def _dispatcher(tmp_path_factory):
    with dispatcher(tmp_path_factory):
        yield


@pytest.fixture
def host(tmp_path) -> ReportHost:
    h = ReportHost(tmp_path)
    h.on("apt-get", "-s *dist-upgrade", LIBC)
    h.on("apt-cache", "*policy", POLICY)
    return h


def test_the_report_holds_the_contracts_keys_in_its_order(host):
    out = host.body()
    assert list(out) == TOP
    assert out["schema"] == 1
    assert out["read_at"] == READ_AT
    assert out["hostname"] == "web-1"
    assert out["probe"]["pending"]["packages"]["security"] == ["libc6"]
    assert out["probe"]["pending"]["candidates"] == [
        {"name": "libc6", "version": "2.39-0ubuntu8.4", "class": "security"}
    ]
    assert out["probe"]["pending"]["lists_refreshed"] is True


def test_vm_is_the_knobs_never_the_hostname(host):
    # During a move, the new VM's hostname is <name>-next until the
    # cutover renames it, and the install pins --host <name>.
    host.cases["hostname"].clear()
    host.on("hostname", "*", "web-1-next\n")
    out = host.body()
    assert out["vm"] == "web-1"
    assert out["hostname"] == "web-1-next"


def test_the_probe_runs_into_its_own_temp_dir_without_the_language_audit(host):
    host.body()
    probe_updates = [c for c in host.calls("apt-get") if c[1].startswith("update")]
    assert probe_updates, host.calls("apt-get")
    argv = probe_updates[0][1]
    assert "Dir::State::Lists=" in argv
    assert "/var/lib/apt/lists" not in argv
    assert not host.calls("uv")
    # The temp dir, lists and all, is gone.
    assert not list(host.tmpdir.glob("patching-hosts-report.*"))


def test_a_probe_that_fails_is_null_and_the_report_still_builds(tmp_path):
    # --refresh-into needs a running system: without one the probe exits 2.
    h = ReportHost(tmp_path, live=False)
    out = h.body()
    assert out["probe"] is None
    assert out["image_conf"] is None
    assert "probe.sh exited 2" in h.result.stderr


def test_candidates_are_null_unless_the_lists_were_fetched(tmp_path):
    h = ReportHost(tmp_path, refresh=False)
    h.apt_update(failed_source=True)
    h.on("apt-get", "-s *dist-upgrade", LIBC)
    out = h.body()
    pending = out["probe"]["pending"]
    assert pending["lists_refreshed"] is False
    assert pending["candidates"] is None
    assert pending["packages"]["security"] == ["libc6"]
    assert "probe.pending.candidates is null" in h.result.stderr


def test_a_class_the_pattern_refuses_nulls_candidates_and_names_no_value(host):
    # With no policy line to map it, the class is apt's Label text, which
    # holds a "(" (#695): the service would refuse the whole push.
    host.cases["apt-cache"].clear()
    host.cases["apt-get"] = [
        c for c in host.cases["apt-get"] if "dist-upgrade" not in c[0]
    ]
    host.on("apt-get", "-s *dist-upgrade", ONDREJ_INST + "\n")
    out = host.body()
    pending = out["probe"]["pending"]
    assert pending["candidates"] is None
    assert pending["packages"]["third_party"] == ["libgd3"]
    err = host.result.stderr
    assert (
        "probe.pending.candidates is null: a candidate's class fails the class pattern"
        in err
    )
    assert "deprecated" not in err and "PPA" not in err


def test_the_skill_commit_is_the_checkouts_own(tmp_path):
    h = ReportHost(tmp_path, commit="ab" * 32)
    h.on("apt-get", "-s *dist-upgrade", LIBC)
    skill = h.body()["probe"]["probe"]["skill"]
    assert skill == {"commit": "ab" * 32, "dirty": None}


def test_no_report_line_reports_nothing(host):
    host.knob("class production\nposture automatic\n")
    r = host.report(rc=2)
    assert "no report line" in r.stderr
    assert not host.calls("curl")


def test_a_report_line_only_in_a_glob_section_reports_nothing(host):
    host.knob(KNOB.replace("[host web-1]", "[host web-*]"))
    host.report(rc=2)


# --- sending ------------------------------------------------------------------


def test_a_201_is_sent_and_the_key_went_on_stdin_alone(host):
    host.codes("201")
    r = host.report(send=True)
    assert "sent: 201" in r.stdout
    assert (host.curl_state / "header").read_text() == f"X-API-Key: {KEY}\n"
    assert KEY not in (host.curl_state / "env").read_text()
    for name, argv, _ in host.calls():
        assert KEY not in argv, name
    urls = (host.curl_state / "urls").read_text().split()
    assert urls == [
        "http://inventory.example.ts.net:8000/api/v1/inventory/web-1/readings"
    ]
    sent = host.sent()
    assert list(sent) == TOP
    assert sent["vm"] == "web-1"


def test_a_200_is_the_same_reading_again(host):
    host.codes("200")
    assert "sent: 200" in host.report(send=True).stdout


@pytest.mark.parametrize("code", ["401", "403", "413", "422", "404", "301", "308"])
def test_a_refusal_fails_the_unit_with_exit_3(host, code):
    host.codes(code)
    r = host.report(send=True, rc=3)
    assert f"ERROR {code}" in r.stderr
    # Never retried: the same body would be refused again.
    assert len((host.curl_state / "urls").read_text().split()) == 1


def test_a_redirect_is_a_refusal_and_names_the_url(host):
    # curl follows none, and the key mustn't follow one either (CR 3318).
    host.codes("308")
    r = host.report(send=True, rc=3)
    assert "the knob's report URL isn't the service's own" in r.stderr
    assert "twice" not in r.stderr


def test_curl_reads_no_curlrc(host):
    # -q first: root's ~/.curlrc could add -v, -L or a proxy (CR 3319).
    host.codes("201")
    host.report(send=True)
    argv = [c[1] for c in host.calls("curl")]
    assert argv and all(a.startswith("-q ") for a in argv), argv


def test_a_422_says_the_services_path(host):
    host.codes("422")
    r = host.report(send=True, rc=3)
    assert '"loc": ["body", "probe", "pending"]' in r.stderr


@pytest.mark.parametrize("first", ["503", "500", "000"])
def test_a_5xx_or_a_transport_error_is_retried_once(host, first):
    host.codes(first, "201")
    r = host.report(send=True)
    assert "retrying once" in r.stderr
    assert "sent: 201" in r.stdout
    assert len((host.curl_state / "urls").read_text().split()) == 2


@pytest.mark.parametrize("codes", [("503", "503"), ("000", "000"), ("000", "502")])
def test_two_failures_fail_the_unit_with_exit_4(host, codes):
    host.codes(*codes)
    host.report(send=True, rc=4)
    assert len((host.curl_state / "urls").read_text().split()) == 2


@pytest.mark.parametrize("code", ["202", "204"])
def test_a_code_the_service_never_answers_is_said_once(host, code):
    # Not retried, so never "twice" (CR 3327).
    host.codes(code)
    r = host.report(send=True, rc=4)
    assert f"ERROR HTTP {code}, once" in r.stderr
    assert "twice" not in r.stderr
    assert len((host.curl_state / "urls").read_text().split()) == 1


def test_two_5xx_say_twice(host):
    host.codes("503", "502")
    r = host.report(send=True, rc=4)
    assert "ERROR HTTP 502, twice" in r.stderr


def test_no_credentials_directory_refuses_to_send(host):
    r = host.report(send=True, key=None, rc=2)
    assert "CREDENTIALS_DIRECTORY" in r.stderr
    assert not host.calls("curl")


@pytest.mark.parametrize("key", ["two\nlines", "has space", ""])
def test_a_key_file_that_isnt_one_word_refuses(host, key):
    r = host.report(send=True, key=key, rc=2)
    assert "key file" in r.stderr
    assert key.split("\n")[0] not in r.stderr or not key
    assert not host.calls("curl")


def test_read_at_is_only_for_print(host):
    r = host.report("--read-at", READ_AT, send=True, rc=2)
    assert "--read-at goes with --print" in r.stderr


def test_a_sent_read_at_is_now_with_its_offset(host):
    host.codes("201")
    host.report(send=True)
    read_at = host.sent()["read_at"]
    assert read_at.endswith("+00:00") and read_at[:2] == "20", read_at
    assert json.dumps(host.sent())
