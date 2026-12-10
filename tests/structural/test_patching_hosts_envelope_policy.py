"""patching-hosts: a plan's opt-in envelope policy (#753).

A fleet executor plans a host from its daily report and runs the plan hours
later. Updates published in between move the bulk's fresh reading, and the
strict envelope refuses two kinds of drift that serve the patch's own
purpose (measured on two hosts, 2026-12-08 and -09):

- `class-changed`: linux-libc-dev, planned as `updates`, read `security` by
  the run;
- `new-origin`: nodejs from NodeSource, an origin the knob follows,
  published 46 minutes after the report.

A section's `envelope policy` takes that drift: a planned package now of
class security, or now from a followed origin (not moved off security), at
its planned version or a newer one; an unplanned package from a followed
origin; a followed origin only in a lane that takes it (maintenance, or an
origin lane). Everything else stays outside: a move away from security, an
origin the knob doesn't follow, `-updates`, a held step, a reboot, a version
that isn't newer and anything unread. Absent, or `envelope strict`, the
table is as it was. Each difference says whether the policy took it.
"""

import pytest

from tests.structural.patching_hosts_rig import dispatcher
from tests.structural.test_patching_hosts_apply import KNOB, _changed
from tests.structural.test_patching_hosts_plan import (
    HEAD,
    SELECTED,
    _plan,
    _section,
    _summary,
)
from tests.structural.test_patching_hosts_plan import host as host  # noqa: F401


@pytest.fixture(scope="module", autouse=True)
def _dispatcher(tmp_path_factory):
    with dispatcher(tmp_path_factory):
        yield


FOLLOW = KNOB + "origin NodeSource follow\n"
LIBC_DEV = "linux-libc-dev"
NODE = ("24.24.0-1nodesource1", "third-party:NodeSource")


def _env(text: str, envelope: str | None) -> str:
    """A section with an envelope line after its reboot line, or none."""
    if envelope is None:
        return text
    return text.replace("reboot yes\n", f"reboot yes\nenvelope {envelope}\n", 1)


def _diffs(out: dict) -> list[tuple[str, str, bool, bool]]:
    return [
        (d["kind"], d["what"], d["inside"], d["policy"])
        for d in out["gate"]["plan"]["differences"]
    ]


def _select(host, selected: dict | None, security_only: int = 0) -> None:
    """The dry run selects SELECTED's names, with each candidate and class."""
    _summary(host, selected, security_only)
    names = " ".join(selected or SELECTED)
    (host.dry / "dry-run.log").write_text(f"Packages that will be upgraded: {names}\n")


def _run(host, packages, selected, envelope, lane="maintenance", security_only=0):
    host.knob(FOLLOW)
    _select(host, selected, security_only)
    p = _plan(host, HEAD + _env(_section(lane=lane, packages=packages), envelope))
    return host.run("--plan", str(p), "--lane", lane, approve=False, rc=3)


# --- the two measured cases --------------------------------------------------------

MEASURED = {
    "class-changed": (
        {**SELECTED, LIBC_DEV: ("6.8.0-85.85", "updates")},
        {**SELECTED, LIBC_DEV: ("6.8.0-85.86", "security")},
        ("class-changed", LIBC_DEV),
    ),
    "new-origin": (
        SELECTED,
        {**SELECTED, "nodejs": NODE},
        ("new-origin", "nodejs"),
    ),
}


@pytest.mark.parametrize("case", MEASURED, ids=list(MEASURED))
def test_the_measured_drift_is_inside_under_policy(host, case):
    packages, selected, (kind, what) = MEASURED[case]
    out = _run(host, packages, selected, "policy")
    assert _diffs(out) == [(kind, what, True, True)]
    g = out["gate"]["plan"]
    assert (g["inside"], g["envelope"]) == (True, "policy")
    assert "envelope policy" in g["differences"][0]["detail"]


@pytest.mark.parametrize("envelope", [None, "strict"], ids=["absent", "strict"])
@pytest.mark.parametrize("case", MEASURED, ids=list(MEASURED))
def test_without_policy_the_measured_drift_stays_outside(host, case, envelope):
    packages, selected, (kind, what) = MEASURED[case]
    out = _run(host, packages, selected, envelope)
    assert _diffs(out) == [(kind, what, False, False)]
    assert out["gate"]["plan"]["envelope"] == "strict"


def test_the_drift_under_approve_runs_the_bulk_only_under_policy(host):
    # The security lane's rig runs green: a package planned as updates there
    # now reads security, which strict refuses and policy takes.
    packages, selected, _ = MEASURED["class-changed"]
    _select(host, selected, 1)
    strict = _plan(host, HEAD + _section(packages=packages))
    out = host.run("--plan", str(strict), rc=3)
    assert [r for r in out["refused"] if r.startswith("outside the plan")]
    assert _changed(host) == []
    p = _plan(host, HEAD + _env(_section(packages=packages), "policy"))
    out = host.run("--plan", str(p))
    assert out["refused"] == []
    assert _diffs(out) == [("class-changed", LIBC_DEV, True, True)]
    assert out["apply"]["approval"]["by"] == "plan"


# --- every other row still refuses under policy -------------------------------------

STILL_OUTSIDE = {
    # A class change away from security.
    "away-from-security": (
        "maintenance",
        SELECTED,
        {**SELECTED, "libc6": ("2.39-0ubuntu8.7", "updates")},
        [("class-changed", "libc6")],
    ),
    # Toward security, at an older version than planned.
    "toward-security-older": (
        "maintenance",
        {**SELECTED, LIBC_DEV: ("6.8.0-85.85", "updates")},
        {**SELECTED, LIBC_DEV: ("6.8.0-84.84", "security")},
        [("class-changed", LIBC_DEV)],
    ),
    # A planned security package now from a followed origin: away from
    # security.
    "security-to-followed": (
        "maintenance",
        SELECTED,
        {**SELECTED, "libc6": ("2.39-1nodesource1", "third-party:NodeSource")},
        [("new-origin", "libc6")],
    ),
    # An origin the knob doesn't follow.
    "unfollowed-origin": (
        "maintenance",
        SELECTED,
        {**SELECTED, "docker-ce": ("5:28.0.0-1", "third-party:Docker")},
        [("new-origin", "docker-ce")],
    ),
    # A followed origin, in a lane that doesn't take it.
    "followed-in-security-lane": (
        "security",
        SELECTED,
        {**SELECTED, "nodejs": NODE},
        [("new-origin", "nodejs")],
    ),
    # An unplanned package from -updates.
    "new-updates": (
        "maintenance",
        SELECTED,
        {**SELECTED, "libxml2-utils": ("2.9.14+dfsg-1.3ubuntu3.6", "updates")},
        [("new-package", "libxml2-utils")],
    ),
    # A planned package whose candidate isn't newer.
    "version-other": (
        "maintenance",
        SELECTED,
        {**SELECTED, "libc6": ("2.39-0ubuntu8.5", "security")},
        [("version-other", "libc6")],
    ),
    # Unknown never passes.
    "unread": ("maintenance", SELECTED, None, [("unread", "selection")]),
}


@pytest.mark.parametrize("case", STILL_OUTSIDE, ids=list(STILL_OUTSIDE))
def test_policy_takes_nothing_else(host, case):
    lane, packages, selected, kinds = STILL_OUTSIDE[case]
    out = _run(host, packages, selected, "policy", lane=lane)
    assert [(k, w, i, pol) for k, w, i, pol in _diffs(out)] == [
        (k, w, False, False) for k, w in kinds
    ]
    assert out["gate"]["plan"]["inside"] is False


def test_policy_keeps_the_held_step_and_the_reboot_outside(host):
    host.knob(FOLLOW)
    _summary(host, SELECTED, 1)
    section = _section(reboot="yes", held=())
    text = HEAD + _env(section, "policy").replace("reboot yes", "reboot no")
    out = host.run("--plan", str(_plan(host, text)), approve=False, rc=3)
    assert _diffs(out) == [
        ("held-step", "postgres", False, False),
        ("reboot", "host", False, False),
    ]


def test_a_followed_origin_already_in_the_plan_is_inside_under_policy(host):
    # An unplanned package from an origin the plan names for another one:
    # new-package under strict, inside under policy where the knob follows it.
    packages = {**SELECTED, "nodejs": NODE}
    selected = {**packages, "npm": ("10.9.0-1nodesource1", NODE[1])}
    assert _diffs(_run(host, packages, selected, "policy")) == [
        ("new-package", "npm", True, True)
    ]
    assert _diffs(_run(host, packages, selected, None)) == [
        ("new-package", "npm", False, False)
    ]


# --- the grammar --------------------------------------------------------------------


@pytest.mark.parametrize(
    "line, why",
    [
        ("envelope loose", "envelope takes strict or policy"),
        ("envelope policy\nenvelope strict", "names its envelope twice"),
        ("envelope", "envelope takes strict or policy"),
    ],
    ids=["bad-value", "twice", "no-value"],
)
def test_a_malformed_envelope_line_is_refused(host, line, why):
    text = HEAD + _section().replace("reboot yes\n", f"reboot yes\n{line}\n")
    out = host.run("--plan", str(_plan(host, text)), rc=3)
    [r] = [r for r in out["refused"] if r.startswith("the plan is malformed")]
    assert why in r


def test_the_envelope_belongs_in_a_section(host):
    text = HEAD + "envelope policy\n" + _section()
    out = host.run("--plan", str(_plan(host, text)), rc=3)
    assert any(
        "envelope belongs in a [host <name>] section" in r for r in out["refused"]
    )


def test_another_hosts_envelope_doesnt_apply(host):
    host.knob(FOLLOW)
    _select(host, {**SELECTED, "nodejs": NODE})
    other = _env(_section(host="web-2", lane="maintenance"), "policy")
    text = HEAD + other + _section(lane="maintenance")
    out = host.run(
        "--plan", str(_plan(host, text)), "--lane", "maintenance", approve=False, rc=3
    )
    assert out["gate"]["plan"]["envelope"] == "strict"
    assert _diffs(out) == [("new-origin", "nodejs", False, False)]


# --- the measured shape: NodeSource followed by its site ------------------------------

NODESOURCE_POLICY = (
    "Package files:\n"
    " 500 https://deb.nodesource.com/node_24.x nodistro/main arm64 Packages\n"
    "     release o=. nodistro,a=nodistro,n=nodistro,l=. nodistro,c=main,b=arm64\n"
    "     origin deb.nodesource.com\n"
)


def test_nodesource_followed_by_its_site_is_inside_under_policy(host):
    # The host's knob says `origin deb.nodesource.com follow`, and the probe
    # classes NodeSource's candidate by its o= name, `. nodistro`, spaces
    # made underscores (#747): the policy reads it as the standing line does.
    host.on("apt-cache", "policy", NODESOURCE_POLICY)
    host.knob(KNOB + "origin deb.nodesource.com follow\n")
    selected = {
        **SELECTED,
        "nodejs": ("24.24.0-1nodesource1", "third-party:._nodistro"),
    }
    _select(host, selected)
    p = _plan(host, HEAD + _env(_section(lane="maintenance"), "policy"))
    out = host.run("--plan", str(p), "--lane", "maintenance", approve=False, rc=3)
    assert _diffs(out) == [("new-origin", "nodejs", True, True)]
