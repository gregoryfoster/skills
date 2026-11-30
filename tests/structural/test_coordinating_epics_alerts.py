"""coordinating-epics: scan.sh reports the repo's open Dependabot alerts (#690).

processor#84 F5: the exit looked met with the re-scan empty while four
Dependabot alerts were open, because an alert is no issue, PR, comment or
commit and no cursor shows one. The report's `alerts` key carries the count
and the packages, or why they weren't read. A read that fails is never a 0.

gh's words here are measured (2026-11-30): a repo with alerts turned off, and
a token that can't read them, each with gh's own scope guess after it.
"""

from __future__ import annotations

import json

import pytest

from tests.structural import coordinating_epics_gh_layer as layer
from tests.structural.coordinating_epics_rig import Rig

REPO = "acme/widgets"
OTHER = "acme/gadgets"
EPIC = 10

BODY = """\
- **Last check-in:** 2026-10-01T09:00Z
- **Last issue seen:** #12
- **Last issue seen (acme/gadgets):** acme/gadgets#3

## Tier 1

- [ ] #11 next
- [ ] acme/gadgets#3 upstream fix

## Log

- 2026-10-01: created.
"""

OFF = "gh: Dependabot alerts are disabled for this repository. (HTTP 403)"
REFUSED = (
    "gh: You are not authorized to perform this operation. (HTTP 403)\n"
    'gh: This API operation needs the "admin:repo_hook" scope. To request it,'
    " run:  gh auth refresh -h github.com -s admin:repo_hook"
)


def alert(name, severity, ecosystem="pip", state="open"):
    return {
        "state": state,
        "dependency": {"package": {"ecosystem": ecosystem, "name": name}},
        "security_advisory": {"severity": severity},
    }


@pytest.fixture
def rig(tmp_path):
    r = Rig(tmp_path)
    r.issue(REPO, EPIC, body=BODY, updated_at="2026-10-02T00:00:00Z")
    r.issue(REPO, 11, updated_at="2026-09-30T00:00:00Z")
    r.issue(REPO, 12, updated_at="2026-09-30T00:00:00Z")
    r.issue(OTHER, 3, updated_at="2026-09-30T00:00:00Z")
    return r


def set_repo(rig, repo, **fields):
    rig.load()
    rig.state["repos"][repo].update(fields)
    rig.save()


def scan(rig, *flags, env=None):
    res = rig.run("scan.sh", "--repo", REPO, "--epic", str(EPIC), *flags, extra_env=env)
    assert res.returncode == 0, res.stderr
    return json.loads(res.stdout)


def alert_warnings(report):
    return [w for w in report["warnings"] if w.startswith("alerts:")]


def alert_calls(rig):
    return [c for c in rig.load()["calls"] if any("dependabot" in a for a in c)]


def test_open_alerts_are_counted_with_their_packages(rig):
    set_repo(
        rig,
        REPO,
        alerts=[
            alert("urllib3", "medium"),
            alert("soupsieve", "high"),
            alert("urllib3", "critical"),
            alert("lodash", "low", ecosystem="npm"),
            alert("jinja2", "high", state="fixed"),  # not open: not asked for
        ],
    )
    report = scan(rig)
    assert report["alerts"] == {
        "read": True,
        "count": 4,
        "packages": ["lodash", "soupsieve", "urllib3"],
        "by_severity": {"critical": 1, "high": 1, "medium": 1, "low": 1},
        "error": None,
    }
    assert alert_warnings(report) == []


def test_no_open_alerts_is_a_read_zero(rig):
    report = scan(rig)
    assert report["alerts"] == {
        "read": True,
        "count": 0,
        "packages": [],
        "by_severity": {},
        "error": None,
    }
    assert alert_warnings(report) == []


@pytest.mark.parametrize("stderr", [REFUSED, OFF], ids=["refused", "turned-off"])
def test_an_unread_result_is_not_a_zero(rig, stderr):
    """A token without the scope, or alerts turned off: read false, count null,
    gh's whole stderr in error and in a warning. The scan still exits 0 and
    every other key is as it would be."""
    plain = scan(rig)
    set_repo(rig, REPO, alerts_error=stderr.removeprefix("gh: "))
    report = scan(rig)
    a = report["alerts"]
    assert a["read"] is False and a["count"] is None and a["packages"] is None
    assert a["by_severity"] is None
    assert a["error"] == stderr
    (w,) = alert_warnings(report)
    assert "unknown, not 0" in w and stderr in w
    strip = ("alerts", "warnings", "now")
    assert {k: v for k, v in report.items() if k not in strip} == {
        k: v for k, v in plain.items() if k not in strip
    }


@pytest.mark.parametrize(
    "raw, why",
    [("", "gh returned nothing"), ('{"message": "x"}', "not an array")],
    ids=["empty", "object"],
)
def test_output_that_isnt_alerts_is_not_read(rig, raw, why):
    set_repo(rig, REPO, alerts_raw=raw)
    a = scan(rig)["alerts"]
    assert a["read"] is False and a["count"] is None and why in a["error"]


def test_pages_back_to_back_are_all_read(rig):
    """An older gh prints --paginate's pages as arrays back to back."""
    pages = [[alert("a", "low"), alert("b", "high")], [alert("c", "low")]]
    set_repo(rig, REPO, alerts_raw="".join(json.dumps(p) for p in pages))
    a = scan(rig)["alerts"]
    assert a["read"] is True and a["count"] == 3
    assert a["packages"] == ["a", "b", "c"]


def test_the_read_follows_cursors_not_page_numbers(rig):
    """The endpoint refuses page= with HTTP 400 [measured]: --paginate follows
    the Link header's cursors instead."""
    scan(rig)
    (call,) = alert_calls(rig)
    assert "--paginate" in call
    path = next(a for a in call if "dependabot" in a)
    assert path.startswith(f"repos/{REPO}/dependabot/alerts?")
    assert "state=open" in path and "page=" not in path.replace("per_page=", "")


def test_the_host_token_reads_its_alerts(rig):
    """A repo read with a mapped token reads its alerts with the same one."""
    layer.install(rig)
    rig.set_flag("tokens", {REPO: "tok-widgets-0001"})
    set_repo(rig, REPO, alerts=[alert("urllib3", "high")])
    report = scan(
        rig,
        "--token-for",
        f"{REPO}=GH_TOKEN_WIDGETS",
        env={"GH_TOKEN_WIDGETS": "tok-widgets-0001", "GH_TOKEN": "ambient-0001"},
    )
    assert report["alerts"]["read"] is True and report["alerts"]["count"] == 1
    assert (REPO, "tok-widgets-0001") in layer.token_calls(rig)
    assert all(t == "tok-widgets-0001" for r, t in layer.token_calls(rig) if r == REPO)


def test_an_unread_result_names_the_token_to_try(rig):
    """A failed read hints at a cohort PAT that may hold the scope (#520)."""
    set_repo(rig, REPO, alerts_error=REFUSED.removeprefix("gh: "))
    report = scan(rig, env={"GH_TOKEN_WIDGETS": "tok-widgets-0001"})
    (w,) = alert_warnings(report)
    assert f"--token-for {REPO}=GH_TOKEN_WIDGETS" in w
    assert "tok-widgets-0001" not in json.dumps(report)


def test_an_also_repos_alerts_are_not_read(rig):
    """The epic's repo only: an --also repo's would each need a token with the
    scope, and the exit an alert bears on is the host's."""
    set_repo(rig, OTHER, alerts=[alert("x", "high")])
    report = scan(rig, "--also", OTHER)
    assert "alerts" not in report["also"][OTHER.lower()]
    assert [c for c in alert_calls(rig) if any(OTHER in a for a in c)] == []
    assert report["alerts"]["count"] == 0


@pytest.mark.parametrize("variant", ["read", "not-read", "absent"])
def test_the_edit_writes_the_cursors_whatever_the_alerts(tmp_path, variant):
    """epic-edit.sh --scan reads the cursors, not the alerts: scan.sh's own
    report, its alerts read, not read or taken out (a report from before the
    key), writes the same body."""
    bodies = {}
    for v in dict.fromkeys((variant, "absent")):
        (tmp_path / v).mkdir()
        r = Rig(tmp_path / v)
        r.issue(REPO, EPIC, body=BODY, updated_at="2026-10-02T00:00:00Z")
        r.issue(REPO, 11, updated_at="2026-09-30T00:00:00Z")
        r.issue(REPO, 13, updated_at="2026-10-05T00:00:00Z")
        r.issue(OTHER, 3, updated_at="2026-09-30T00:00:00Z")
        r.issue(OTHER, 4, updated_at="2026-10-05T00:00:00Z")
        set_repo(r, REPO, alerts=[alert("urllib3", "high")])
        if v == "not-read":
            set_repo(r, REPO, alerts_error=OFF.removeprefix("gh: "))
        report = scan(r, "--also", OTHER, "--no-fetch")
        assert report["alerts"]["read"] is (v != "not-read")
        if v == "absent":
            del report["alerts"]
        path = r.tmp / "scan.json"
        path.write_text(json.dumps(report))
        assert r.edit(REPO, EPIC, None, "--adopt-live").returncode == 0
        ops = [
            {"op": "header", "field": "Last check-in", "value": "{checked}"},
            {"op": "header", "field": "Last issue seen", "value": "{last_seen}"},
            {"op": "log", "text": "{today}: #13 and acme/gadgets#4 seen. Next: #11."},
        ]
        res = r.edit(REPO, EPIC, ops, "--scan", str(path))
        assert res.returncode == 0, res.stderr
        assert "alert" not in res.stdout + res.stderr
        bodies[v] = r.body(REPO, EPIC).replace(report["now"], "NOW")
    assert "- **Last check-in:** NOW" in bodies[variant]
    assert "- **Last issue seen:** #13" in bodies[variant]
    assert bodies[variant] == bodies["absent"]
