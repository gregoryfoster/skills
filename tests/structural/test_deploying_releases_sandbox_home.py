"""The unit templates' sandbox lets a Postgres client connect (#950).

asyncpg and libpq look in ``~/.postgresql`` before they connect over TCP. A
missing file is skipped, but under ``ProtectHome=yes`` a home below ``/home`` is a
permission error: asyncpg fails, and libpq goes on without TLS, or fails under
``sslmode=require``. ``tmpfs`` hides as much and is searchable. Measured on
systemd 255 against a real Postgres 16.

systemd 255 also drops the read-only flag from ``ProtectHome=tmpfs``, so a job
saving under ``/home`` reports success and keeps nothing. ``TemporaryFileSystem=``
with ``:ro`` makes that write fail.

The rule holds this repo's templates only. A consumer's unit may keep ``yes``: a
``DynamicUser=`` unit has no home below ``/home``, and one that never connects
isn't hit, so the copied test_deploy_units.py has no such rule.
"""

from __future__ import annotations

import re
import shlex

import pytest

from tests.structural.deploying_releases_rig import SKILL

UNITS = SKILL / "assets" / "units"
DEPLOYMENT = SKILL / "assets" / "DEPLOYMENT.md.tmpl"
RETROFIT = SKILL / "references" / "retrofit.md"


def settings(name: str, key: str) -> list[str]:
    text = (UNITS / name).read_text()
    return re.findall(rf"^{key}=(.*)$", text, flags=re.M)


SERVICES = sorted(p.name for p in UNITS.iterdir() if settings(p.name, "ExecStart"))
AS_A_USER = [n for n in SERVICES if settings(n, "DynamicUser") != ["yes"]]


def test_the_app_templates_are_the_ones_held():
    assert {"service.tmpl", "oneshot.tmpl", "migrate@.tmpl"} <= set(AS_A_USER)


@pytest.mark.parametrize("name", AS_A_USER)
def test_a_template_with_a_user_hides_home_but_leaves_it_searchable(name):
    assert settings(name, "ProtectHome") == ["tmpfs"], (
        f"{name}: a Postgres client looks for ~/.postgresql, and under yes that is "
        "a permission error (#950)"
    )


@pytest.mark.parametrize("name", AS_A_USER)
def test_a_write_under_the_hidden_home_fails(name):
    (paths,) = settings(name, "TemporaryFileSystem")
    assert sorted(paths.split()) == ["/home:ro", "/root:ro", "/run/user:ro"], (
        f"{name}: systemd 255 leaves ProtectHome=tmpfs writable, and a file saved "
        "there is lost with no error (#950)"
    )


@pytest.mark.parametrize("name", AS_A_USER)
@pytest.mark.parametrize(
    ("key", "reason"),
    [
        ("ProtectHome", "~/.postgresql"),
        ("TemporaryFileSystem", "is lost with no error"),
    ],
)
def test_the_reason_is_beside_the_setting(name, key, reason):
    above = (UNITS / name).read_text().split(f"\n{key}=")[0].splitlines()
    comment = []
    while above and above[-1].startswith("#"):
        comment.insert(0, above.pop())
    assert reason in " ".join(comment), (name, key)


def test_the_service_user_has_no_home_under_home():
    (command,) = re.findall(r"`(sudo useradd [^`]*)`", DEPLOYMENT.read_text())
    words = shlex.split(command)
    assert "--home-dir" in words, "useradd records /home/<user> without it (#950)"
    assert words[words.index("--home-dir") + 1] == "/nonexistent"


@pytest.mark.parametrize("key", ["ProtectHome", "TemporaryFileSystem"])
def test_the_retrofit_page_names_the_templates_settings(key):
    page = RETROFIT.read_text().split("### The migration unit in its own sandbox")[1]
    advised = re.search(rf"Set .*`({key}=[^`]*)`", page)
    assert advised, key
    assert advised[1] == f"{key}={settings('migrate@.tmpl', key)[0]}"


def test_the_retrofit_check_clears_productions_files_first():
    """A drop-in adds to a list; only an empty assignment clears it. Without one
    the copy loads production's env file or DSN as well."""
    section = RETROFIT.read_text().split("### The migration unit in its own sandbox")[1]
    written = shlex.split(section.split("printf ")[1].split("| sudo tee")[0])
    for key, own in (("EnvironmentFile", "test.env"), ("LoadCredential", "test_")):
        values = [w for w in written if w.startswith(f"{key}=")]
        assert values[0] == f"{key}=" and len(values) == 2, values
        assert own in values[1], values
