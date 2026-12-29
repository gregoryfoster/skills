"""patching-hosts: `--post-boot` waits for the host to finish starting (#932).

`probe.sh --post-boot` ran each `health` and `recovery` line once, as soon as
it was called. address-validator's boot took 10 s, its executor started the
probe 3 s later, and a healthy host read as failed: its units were `active`
seconds before they listened. Pinned here:

- the `health` lines are asked until they pass twice in a row or
  `--health-within` runs out, and only then is any check taken, so a unit that
  is ready by the end gives no finding, and one that dies meanwhile does;
- a Qdrant or a Redis still loading gets what's left of the same limit;
- a `recovery` line writes a real row, so it runs once, after the wait, and
  not at all where the health lines never passed;
- a wait that ends on one whole round isn't read as all green;
- a reading before a run still takes each health line once, and a host where
  no knob command can run isn't waited on.
"""

import re

import pytest

from tests.structural import test_patching_hosts_probe as _probe
from tests.structural.patching_hosts_rig import dispatcher

RUN = "var/backups/patching-hosts-20261006T164500Z"
APP = "app-web.service"
QURL = "https://q.example:6333"


@pytest.fixture(scope="module", autouse=True)
def _dispatcher(tmp_path_factory):
    with dispatcher(tmp_path_factory):
        yield


host = _probe.host


def _script(host, name: str, body: str) -> str:
    """A knob command: a script that logs its name, counts its calls in $n,
    then runs BODY."""
    p = host.tmp / f"{name}.sh"
    count = host.tmp / f"{name}.count"
    p.write_text(
        f'echo {name} >> "{host.tmp}/order"\n'
        f'echo x >> "{count}"\n'
        f'n=$(($(wc -l < "{count}")))\n{body}\n'
    )
    return f"sh {p}"


def _order(host) -> list[str]:
    p = host.tmp / "order"
    return p.read_text().split() if p.exists() else []


def _checks(out: dict) -> dict:
    assert all(set(c) == {"check", "ok", "evidence"} for c in out["post_boot"])
    return {c["check"]: c for c in out["post_boot"]}


def _post_boot_ids(out: dict) -> list[str]:
    return [f["id"] for f in out["findings"] if f["kind"] == "post-boot"]


def _service(host, before: str, after: str, flag: str) -> None:
    """APP, in state BEFORE until the file FLAG is there, and AFTER from then."""
    host.on(
        "systemctl",
        f"show*-- {APP}",
        script=(
            f'if [ -e "{host.tmp}/{flag}" ]; then s={after}; else s={before}; fi; '
            'printf "ActiveState=%s\\nNRestarts=0\\nResult=success\\nAfter=\\n'
            'InactiveExitTimestamp=@100\\nInactiveEnterTimestamp=\\n" "$s"; exit 0'
        ),
    )


# --- the health lines -------------------------------------------------------------


def test_a_health_line_that_passes_within_the_limit_is_no_finding(host):
    flaky = _script(host, "health", '[ "$n" -ge 3 ]')
    host.knob(f"posture scheduled\nhealth {flaky}\n")
    out = host.run("--post-boot")
    assert _checks(out)["health:2"] == {
        "check": "health:2",
        "ok": True,
        "evidence": "exit 0",
    }
    assert "post-boot:health:2" not in _post_boot_ids(out)
    w = out["post_boot_wait"]
    # Two failures, then the two passes in a row.
    assert (w["declared"], w["passed"], w["polls"]) == (1, True, 4)
    assert (w["within_seconds"], w["why"]) == (300, None)
    assert 3 <= w["seconds"] < 300
    assert len(_order(host)) == 4
    assert "probe: health " in host.result.stderr


def test_a_health_line_that_never_passes_is_a_finding_after_the_limit(host):
    row = _script(host, "recovery", "exit 0")
    host.knob(f"posture scheduled\nhealth true\nhealth exit 7\nrecovery {row}\n")
    out = host.run("--post-boot", "--health-within", "2")
    checks = _checks(out)
    assert checks["health:2"]["ok"] is True
    assert checks["health:3"]["ok"] is False
    said = checks["health:3"]["evidence"]
    assert "exits 7, after a wait of " in said and "--health-within 2" in said
    w = out["post_boot_wait"]
    assert w["passed"] is False and w["seconds"] >= 2 and w["within_seconds"] == 2
    # Its row is never written at a host that isn't up.
    assert _order(host) == []
    assert checks["recovery:4"]["ok"] is None
    assert "didn't pass twice in a row" in checks["recovery:4"]["evidence"]
    ids = _post_boot_ids(out)
    assert "post-boot:health:3" in ids
    assert not {"post-boot:health:2", "post-boot:recovery:4"} & set(ids)


def test_a_wait_that_ends_on_one_whole_round_isnt_green(host):
    # The second round passes, but it outlasts the limit: never twice in a row.
    late = _script(host, "health", '[ "$n" -ge 2 ] && sleep 3')
    host.knob(f"posture scheduled\nhealth true\nhealth {late}\nrecovery true\n")
    out = host.run("--post-boot", "--health-within", "3")
    checks = _checks(out)
    assert (out["post_boot_wait"]["passed"], out["post_boot_wait"]["polls"]) == (
        False,
        2,
    )
    assert checks["health:2"]["ok"] is True
    assert checks["health:3"]["ok"] is False
    assert "not twice in a row" in checks["health:3"]["evidence"]
    assert checks["recovery:4"]["ok"] is None
    assert "post-boot:health:3" in _post_boot_ids(out)


# --- what else the wait settles ---------------------------------------------------


def test_the_recovery_lines_run_once_each_after_the_wait(host):
    flaky = _script(host, "health", '[ "$n" -ge 2 ]')
    row = _script(host, "recovery", "exit 1")
    host.knob(f"posture scheduled\nrecovery {row}\nhealth {flaky}\n")
    out = host.run("--post-boot")
    assert _order(host) == ["health"] * 3 + ["recovery"]
    assert _checks(out)["recovery:2"]["ok"] is False
    assert "post-boot:recovery:2" in _post_boot_ids(out)


def test_a_recovery_line_with_no_health_line_has_nothing_to_wait_for(host):
    row = _script(host, "recovery", "exit 0")
    host.knob(f"posture scheduled\nrecovery {row}\n")
    out = host.run("--post-boot", "--health-within", "300")
    assert _order(host) == ["recovery"]
    assert _checks(out)["recovery:2"]["ok"] is True
    w = out["post_boot_wait"]
    assert (w["declared"], w["passed"], w["polls"]) == (0, None, 0)
    assert "no health line" in w["why"]


@pytest.mark.parametrize(
    "before, after, ok",
    [("activating", "active", True), ("active", "failed", False)],
    ids=["comes-up", "dies"],
)
def test_a_service_is_read_as_the_wait_leaves_it(host, before, after, ok):
    health = _script(host, "health", f'[ "$n" -lt 2 ] || touch "{host.tmp}/moved"')
    _service(host, before, after, "moved")
    host.knob(f"posture scheduled\nservice {APP}\nhealth {health}\n")
    out = host.run("--post-boot")
    c = _checks(out)[f"service:{APP}"]
    assert c["ok"] is ok, c
    assert (f"post-boot:service:{APP}" in _post_boot_ids(out)) is not ok


def _redis(host, pid_when: str) -> None:
    """A Redis whose unit has a main process once PID_WHEN, a test over $n, the
    count of its MainPID reads, holds. Its log is clean and ready."""
    count = host.tmp / "redis.count"
    host.on(
        "systemctl",
        "show*-- redis-server.service",
        script=(
            f'case "$*" in *MainPID*) echo x >> "{count}" ;; esac; '
            f'n=$(($(wc -l < "{count}"))); if {pid_when}; then p=414; else p=0; fi; '
            'echo "ExecStart={ path=/usr/bin/redis-server ; argv[]='
            '/usr/bin/redis-server /etc/redis/redis.conf ; }"; '
            'echo "MainPID=$p"; exit 0'
        ),
    )
    host.write(
        "etc/redis/redis.conf",
        "port 6379\nlogfile /var/log/redis/redis-server.log\n",
    )
    t = "13 Oct 2026 04:22:08.540"
    host.write(
        "var/log/redis/redis-server.log",
        f"309:M {t} # Redis is now ready to exit, bye bye...\n"
        f"414:C {t} # oO0OoO0OoO0Oo Redis is starting oO0OoO0OoO0Oo\n"
        f"414:M {t} * DB loaded from disk: 0.014 seconds\n"
        f"414:M {t} * Ready to accept connections tcp\n",
    )


def test_a_redis_still_starting_is_asked_again(host):
    _redis(host, '[ "$n" -ge 5 ]')
    host.knob("posture scheduled\ndatastore redis redis-server\n")
    out = host.run("--post-boot", "--health-within", "60")
    c = _checks(out)["redis:redis-server.service"]
    assert c["ok"] is True, c
    assert "post-boot:redis:redis-server.service" not in _post_boot_ids(out)


def _qdrant(host, body: str) -> None:
    host.write(
        f"{RUN}/recovery-point",
        f"began 1\ncounts qdrant qdrant.service /{RUN}/qdrant-counts.txt\n",
    )
    host.write(f"{RUN}/qdrant-counts.txt", "a 10\n")
    asked = host.tmp / "qdrant.count"
    host.on(
        "curl",
        f"* {QURL}/collections",
        script=f'echo x >> "{asked}"; n=$(($(wc -l < "{asked}"))); {body}; '
        """echo '{"result":{"collections":[{"name":"a"}]}}'; exit 0""",
    )
    host.on("curl", f"* {QURL}/collections/a/points/count", '{"result":{"count":10}}\n')


def _asked(host) -> int:
    return len((host.tmp / "qdrant.count").read_text().split())


def test_a_qdrant_still_loading_is_asked_again(host):
    _qdrant(host, '[ "$n" -ge 3 ] || exit 7')
    host.knob(f"posture scheduled\ndatastore qdrant qdrant.service qdrant {QURL} -\n")
    out = host.run("--post-boot", "--run", "/" + RUN, "--health-within", "60")
    c = _checks(out)["qdrant:qdrant.service"]
    assert c["ok"] is True, c
    assert _asked(host) == 3


def test_the_data_stores_get_only_whats_left_of_the_limit(host):
    # The health lines used it all, so each is read once, never not at all.
    _qdrant(host, "exit 7")
    _redis(host, "false")
    host.knob(
        f"posture scheduled\ndatastore qdrant qdrant.service qdrant {QURL} -\n"
        "datastore redis redis-server\nhealth false\n"
    )
    out = host.run("--post-boot", "--run", "/" + RUN, "--health-within", "2")
    assert _asked(host) == 1
    assert {
        "post-boot:qdrant:qdrant.service",
        "post-boot:redis:redis-server.service",
        "post-boot:health:4",
    } <= set(_post_boot_ids(out))


# --- where there's no wait --------------------------------------------------------


def test_a_reading_before_a_run_takes_each_health_line_once(host):
    bad = _script(host, "health", "exit 1")
    host.knob(f"posture scheduled\nhealth {bad}\n")
    out = host.run()
    assert _order(host) == ["health"]
    assert "health:2" in [f["id"] for f in out["findings"]]
    assert "post_boot_wait" not in out


@pytest.mark.parametrize("why", ["not-live", "root"])
def test_lines_that_cant_run_cost_no_wait(tmp_path, monkeypatch, why):
    # The default limit: a wait here would outlast the rig's own timeout.
    host = _probe.Host(tmp_path, live=why != "not-live")
    if why == "root":
        monkeypatch.setenv("STUB_USER", "root")
        monkeypatch.delenv("SUDO_USER", raising=False)
    line = _script(host, "health", "exit 1")
    host.knob(f"posture scheduled\nhealth {line}\nrecovery {line}\n")
    out = host.run("--post-boot", "--health-within", "300")
    assert _order(host) == []
    checks = _checks(out)
    assert (checks["health:2"]["ok"], checks["health:2"]["evidence"]) == (
        None,
        "not run",
    )
    assert checks["recovery:3"]["ok"] is None
    w = out["post_boot_wait"]
    assert (w["declared"], w["passed"], w["polls"], w["seconds"]) == (1, None, 0, 0)
    assert "weren't run" in w["why"]


@pytest.mark.parametrize(
    "args, said",
    [
        (["--health-within", "5"], "--post-boot's"),
        (["--cadence-only", "--health-within", "5"], "--post-boot's"),
        (["--post-boot", "--health-within", "0"], "1 or more"),
        (["--post-boot", "--health-within", "00"], "1 or more"),
        (["--post-boot", "--health-within", "5s"], "1 or more"),
        (["--post-boot", "--health-within", ""], "1 or more"),
        (["--post-boot", "--health-within"], "needs a value"),
    ],
)
def test_health_within_is_refused_where_it_means_nothing(host, args, said):
    r = host.run(*args, rc=2)
    assert "--health-within" in r.stderr and said in r.stderr
    assert r.stdout == ""


def test_health_within_is_read_in_base_ten(host):
    host.knob("posture scheduled\nhealth true\n")
    out = host.run("--post-boot", "--health-within", "0090")
    assert out["post_boot_wait"]["within_seconds"] == 90


# --- one loop, and what the docs say ----------------------------------------------


def test_the_probe_and_a_held_step_share_one_loop():
    scripts = _probe.PROBE.parent
    for name in ("probe.sh", "apply.sh"):
        text = (scripts / name).read_text()
        assert re.search(r'^\s+health_poll "\$health_within" \w+$', text, re.M), name
        assert "qdrant_settle " in text and "redis_settle " in text, name


def test_the_docs_state_the_wait():
    refs = _probe.PROBE.parent.parent / "references"
    s6 = (refs / "reboot-and-record.md").read_text().split("## 6.")[1].split("## 7.")[0]
    assert "--health-within" in s6 and "`recovery`" in s6 and "twice in a row" in s6
    executor = (refs / "executor.md").read_text()
    assert "--post-boot" in executor and "post_boot_wait" in executor
    chain = (_probe.PROBE.parent / "reboot-chain.sh").read_text()
    assert "--health-within" in chain.split("--expect SECONDS   how")[1][:500]
