"""patching-hosts: an after reading names each finding it couldn't judge (#906).

Host 6's after reading counted 5 findings where the reading before the run
counted 7, and only one had been resolved. The other had gone unjudged: the
reboot left the socket-activated Docker stopped, so container images weren't
read, and an owner line that matches nothing can't be told from one that
names an image. `not_read` said so, and the count fell all the same.

What this file pins:

- a dry run writes the findings of its reading to DIR/findings, and the bulk
  keeps them in the run's directory as before-findings;
- an after reading that names its run (--refresh-into DIR --run RUN) lists
  each of those that's gone without its reading having been taken, under
  `unjudged`, with why, and names them in one not_read line;
- one that's still a finding, now excepted, or gone because its reading was
  taken and found nothing, isn't listed;
- every kind of finding the probe raises either says when it can't be
  judged, or is on this file's list of those that always are.
"""

import re

import pytest

from tests.structural.patching_hosts_rig import SKILL, dispatcher
from tests.structural.test_patching_hosts_apply import Host as ApplyHost
from tests.structural.test_patching_hosts_apply import _ready
from tests.structural.test_patching_hosts_probe import Host, _ids

RUN = "var/backups/patching-hosts-20261227T190000Z"
KNOB = "class production\nposture scheduled\n"


@pytest.fixture(scope="module", autouse=True)
def _dispatcher(tmp_path_factory):
    with dispatcher(tmp_path_factory):
        yield


@pytest.fixture
def host(tmp_path) -> Host:
    return Host(tmp_path).knob(KNOB)


def _before(host: Host, *findings: str) -> None:
    host.write(f"{RUN}/steps", f"bulk\tok\t{host.now - 3600}\t1423\t275000\n")
    host.write(
        f"{RUN}/before-findings",
        "".join(f.replace(" ", "\t", 1) + "\n" for f in findings),
    )


def _after(host: Host, *extra: str) -> dict:
    return host.run(*host.refreshed(), "--no-language", "--run", "/" + RUN, *extra)


def _unjudged(out: dict) -> dict[str, str]:
    return {u["id"]: u["why"] for u in out["unjudged"]}


# --- the reading before the run ------------------------------------------------


def _counted(host: Host) -> Host:
    host.on(
        "unattended-upgrade",
        "--dry-run -d",
        "Allowed origins are: o=Ubuntu,a=noble-security\n"
        "Packages that will be upgraded: libc6\n",
    )
    return host


def test_the_dry_run_keeps_its_readings_findings(host):
    _counted(host).absent("docker")
    host.enable("apt-daily.timer")
    host.knob(
        KNOB
        + "owner /srv/app/live CannObserv/app\n"
        + "exception timer:apt-daily.timer 2099-01-01 the owner's\n"
    )
    dry = host.tmp / "dry"
    out = host.run(*host.refreshed(), "--dry-run-into", str(dry))
    rows = [r.split("\t", 1) for r in (dry / "findings").read_text().splitlines()]
    assert rows == [[f["kind"], f["id"]] for f in out["findings"]]
    assert ["knob", "owner:/srv/app/live"] in rows
    # An excepted one isn't counted, so it can't fall out of the count.
    assert "timer:apt-daily.timer" in _ids(out, "excepted")
    assert not [r for r in rows if r[1] == "timer:apt-daily.timer"]


def test_a_dry_run_that_doesnt_run_leaves_no_earlier_findings(tmp_path):
    host = Host(tmp_path, sudo=False).knob(KNOB)
    dry = host.tmp / "dry"
    dry.mkdir()
    (dry / "findings").write_text("knob\towner:old\n")
    host.run("--dry-run-into", str(dry))
    assert not (dry / "findings").exists()


def test_the_bulk_keeps_them_in_the_runs_directory(tmp_path):
    host = _ready(ApplyHost(tmp_path))
    rows = "knob\towner:app\ndormant\tdormant:nginx\n"
    (host.dry / "findings").write_text(rows)
    host.run()
    assert host.record("before-findings") == rows


def test_a_bulk_whose_dry_run_kept_none_goes_on(tmp_path):
    host = _ready(ApplyHost(tmp_path))
    assert host.run()["verdict"]["ok"] is True
    assert not (host.run_dir / "before-findings").exists()


# --- the reading after it --------------------------------------------------------


def test_an_owner_line_the_images_could_name_is_unjudged(host):
    # Host 6's: docker is there, and dockerd isn't running.
    host.knob(KNOB + "owner socraticode/ollama-slim self\n")
    _before(host, "knob owner:socraticode/ollama-slim", "unknown cadence:no-run")
    out = _after(host)
    [u] = out["unjudged"]
    assert (u["id"], u["kind"]) == ("owner:socraticode/ollama-slim", "knob")
    assert "container images weren't read" in u["why"]
    [n] = [n for n in out["not_read"] if "before the run" in n]
    assert n.startswith("1 finding of the reading before the run went unjudged")
    assert "owner:socraticode/ollama-slim" in n
    # cadence:no-run is resolved: this run is on record.
    assert "cadence:no-run" not in _ids(out)


def test_a_finding_whose_reading_was_taken_is_resolved(host):
    host.absent("docker")
    host.write("usr/local/bin/tool", "#!/bin/sh\n", mode=0o755)
    host.knob(KNOB + "owner tool self\n")
    _before(host, "knob owner:tool")
    out = _after(host)
    assert out["unjudged"] == []
    assert not [n for n in out["not_read"] if "before the run" in n]


def test_one_still_found_or_now_excepted_isnt_listed(host):
    host.absent("docker")
    host.enable("apt-daily.timer")
    host.knob(
        KNOB
        + "owner /srv/gone self\n"
        + "exception timer:apt-daily.timer 2099-01-01 the owner's\n"
    )
    _before(host, "knob owner:/srv/gone", "deviation timer:apt-daily.timer")
    out = _after(host)
    assert "owner:/srv/gone" in _ids(out)
    assert "timer:apt-daily.timer" in _ids(out, "excepted")
    assert out["unjudged"] == []


def _no(cmd: str, glob: str, rc: int = 1):
    return lambda h: h.on(cmd, glob, rc=rc)


def _idle_docker(h: Host) -> None:
    # Up since the run's reboot, with no container: 30 days' evidence gone.
    h.installed("docker.io")
    h.show(
        "docker.service",
        ActiveState="active",
        ActiveEnterTimestamp=f"@{h.now - 60}",
    )
    h.on("docker", "ps -aq", "")
    h.on("docker", "images -q", "abc123\n")
    h.on("docker", "volume ls -q", "")


@pytest.mark.parametrize(
    "fid, knob, unread, why",
    [
        ("datastore:qdrant", "", lambda h: None, "docker.service isn't running"),
        ("dormant:docker", "", _idle_docker, "fewer than 30"),
        ("named:docker", "", _idle_docker, "fewer than 30"),
        ("origin:Tailscale", "", _no("apt-cache", "*policy"), "exited 1"),
        ("unscoped:deb.example.com", "", _no("apt-cache", "*policy"), "exited 1"),
        ("unpinned:nodejs", "", _no("apt-cache", "*policy"), "exited 1"),
        ("pending:blocked", "", _no("apt-get", "-s *"), "simulate"),
        ("exposure:Tailscale", "", _no("apt-get", "-s *"), "simulate"),
        ("exposure-blocked:Tailscale", "", _no("apt-get", "-s *"), "simulate"),
        ("held:libc6", "", _no("apt-mark", "showhold"), "showhold"),
        ("database:old_test", "", _no("pg_lsclusters", "-h"), "pg_lsclusters"),
        ("failed-units", "", _no("systemctl", "list-units --failed*"), "--failed"),
        ("needrestart:restart", "", lambda h: _nr(h), "needrestart"),
        ("stale-binary:app.service", "service app\n", lambda h: None, "app.service"),
        ("ordering:app.service", "service app\n", lambda h: None, "app.service"),
        (
            "depends:redis-server.service:tailscaled.service",
            "datastore redis redis-server\ndepends redis-server tailscaled\n",
            lambda h: None,
            "redis-server.service",
        ),
        ("session:adj", "", lambda h: h.chain([(4242, "bash", 0)]), "PID 1"),
    ],
)
def test_each_kind_that_can_go_unread_is_listed_with_why(host, fid, knob, unread, why):
    host.knob(KNOB + knob)
    unread(host)
    _before(host, f"risk {fid}")
    out = _after(host)
    assert fid not in _ids(out)
    assert why in _unjudged(out)[fid]


LIBC6 = (
    "Inst libc6 [2.39-0ubuntu8.6]"
    " (2.39-0ubuntu8.7 Ubuntu:24.04/noble-security [amd64])\n"
)
TAILSCALE = "Inst tailscale [1.90.1] (1.90.2 Tailscale:stable [amd64])\n"


@pytest.mark.parametrize("kind", ["exposure", "exposure-blocked"])
@pytest.mark.parametrize(
    "pending, judged",
    [(LIBC6, True), (LIBC6 + TAILSCALE, False)],
    ids=["none-left", "one-pending"],
)
def test_an_exposure_is_unjudged_only_with_a_third_party_package(
    host, kind, pending, judged
):
    # No process's maps can be read. An exposure is a third-party package's:
    # with none pending or kept back, there's none to judge (CR 6717).
    host.on("apt-get", "-s *", pending)
    host.on("dpkg-query", "*-L *", "/usr/lib/x86_64-linux-gnu/libc.so.6\n")
    _before(host, f"risk {kind}:Tailscale")
    listed = _unjudged(_after(host))
    assert (listed == {}) is judged
    if not judged:
        assert "map a library" in listed[f"{kind}:Tailscale"]


def _nr(h: Host) -> None:
    # The drop-in is there, and needrestart answers nothing.
    h.installed("needrestart")
    h.write("etc/needrestart/conf.d/50-local.conf", "$nrconf{restart} = 'l';\n")
    h.on("needrestart", "*", rc=1)


def test_a_dry_runs_own_findings_arent_the_after_readings(host):
    # It takes no dry run, by rule: these were about that one.
    _before(host, "risk dry-run:phased", "risk dry-run:conffile:fwupd")
    assert _after(host)["unjudged"] == []


def test_a_run_that_kept_none_says_so(host):
    _before(host)
    (host.root / RUN / "before-findings").unlink()
    out = _after(host)
    assert out["unjudged"] is None
    assert any("before-findings" in n for n in out["not_read"])


def test_without_a_run_or_its_bulk_theres_no_such_key(host):
    assert "unjudged" not in host.run(*host.refreshed(), "--no-language")
    host.write(f"{RUN}/steps", "")
    assert "unjudged" not in _after(host)


# --- every kind is accounted for --------------------------------------------------

# A finding of these is always judged: what it reads is a file the probe
# reads whatever runs, or its reading going unread is a finding itself.
ALWAYS_JUDGED = {
    "backup",  # the unit files under /etc/systemd/system, against the knob
    "backup-covers",  # the knob alone
    "cadence",  # the run directories, and this run's is there
    "dry-run",  # about one dry run, which an after reading never takes
    "hold",  # dpkg and the knob
    "knob",  # the knob alone
    "lists",  # lists:refresh, lists:age and lists:stale name an unread list
    "reboot",  # /run/reboot-required is there or it isn't
    "timer",  # a state that can't be read is itself the finding
}


def test_every_kind_of_finding_is_registered_or_always_judged():
    text = (SKILL / "scripts" / "probe.sh").read_text()
    raised = set(
        re.findall(
            r"^\s*(?:\S+\) )?finding (?:\"\$\w+\"|[a-z-]+) \"?([a-z-]+)", text, re.M
        )
    )
    # A call: its id, then a colon or the quoted why. Prose has neither.
    registered = set(re.findall(r"\bunjudged(?:_all)? \"?([a-z-]+)(?::| \")", text))
    assert {"owner", "dormant", "datastore"} <= raised
    assert raised - registered == ALWAYS_JUDGED
    assert not registered & ALWAYS_JUDGED
