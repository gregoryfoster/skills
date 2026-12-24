"""init-project-fastapi's `assets/ci_service.sh`: a CI job's service container,
pulled from a second registry when the first refuses (#854).

`services:` takes one image. When its registry refuses the pull, the job fails
before any step, and the commit has no verdict for `deploy.sh`. ECR Public did
that to three runs in two days (`Data limit exceeded`).

A fake `docker` on PATH answers from the environment and logs every call, so
no test pulls anything. What it can't show, a real registry refusing and the
time to start, was measured on GitHub's runners (#854).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "skills" / "init-project-fastapi" / "assets" / "ci_service.sh"
MARK = "# init-project-fastapi-ci-service"

MIRROR = "mirror.gcr.io/library/postgres:16"
ECR = "public.ecr.aws/docker/library/postgres:16"
HEALTH = "pg_isready -h 127.0.0.1 -U ci"
POSTGRES = ["--image", "postgres:16", "--name", "postgres", "--health-cmd", HEALTH]

# FAKE_REFUSE: registries that refuse. FAKE_HANG: one that never answers.
# FAKE_MISSING: those that have no such tag. FAKE_SAYS: a refusal's words.
# FAKE_STATES: what each `inspect` answers in turn, the last one repeating.
FAKE_DOCKER = r"""#!/usr/bin/env python3
import json, os, sys, time
state = os.environ["FAKE_STATE"]
args = sys.argv[1:]
with open(os.path.join(state, "calls.jsonl"), "a") as fh:
    fh.write(json.dumps(args) + "\n")
env = os.environ.get
if args[0] == "pull":
    registry = args[-1].split("/")[0]
    if registry == env("FAKE_HANG"):
        time.sleep(30)
    if registry in env("FAKE_MISSING", "").split():
        sys.exit("Error response from daemon: manifest unknown: image not found")
    if registry in env("FAKE_REFUSE", "").split():
        no = f"Error response from daemon: toomanyrequests: {registry} says no"
        sys.exit(env("FAKE_SAYS", no))
elif args[0] == "run":
    if env("FAKE_RUN_FAILS"):
        print(env("FAKE_RUN_FAILS"), file=sys.stderr)
        sys.exit(125)
    print("c0ffee")
elif args[0] == "inspect":
    if "Health.Log" in " ".join(args):
        print("no response from the server")
        sys.exit()
    n = sum(1 for l in open(os.path.join(state, "calls.jsonl")) if '"inspect"' in l)
    states = env("FAKE_STATES", "running healthy").split(",")
    print(states[min(n, len(states)) - 1])
elif args[0] == "logs":
    print("FATAL: the database's own log", file=sys.stderr)
"""


@pytest.fixture
def run(tmp_path):
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    (bin_ / "docker").write_text(FAKE_DOCKER)
    (bin_ / "docker").chmod(0o755)

    def _run(*args: str, **fake: str):
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT")}
        env["PATH"] = f"{bin_}{os.pathsep}{env['PATH']}"
        env["FAKE_STATE"] = str(tmp_path)
        env.update(fake)
        r = subprocess.run(
            ["bash", str(SCRIPT), *args],
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )
        log = tmp_path / "calls.jsonl"
        r.calls = (
            [json.loads(x) for x in log.read_text().splitlines()]
            if log.is_file()
            else []
        )
        return r

    return _run


def _pulls(r) -> list[str]:
    return [c[-1] for c in r.calls if c[0] == "pull"]


def _started(r) -> list[list[str]]:
    return [c for c in r.calls if c[0] == "run"]


def test_the_first_registry_serves(run):
    r = run(*POSTGRES)
    assert r.returncode == 0, r.stdout + r.stderr
    assert _pulls(r) == [MIRROR]
    assert _started(r)[0][-1] == MIRROR
    assert MIRROR in r.stdout, "it says which registry served"


def test_a_refusal_goes_straight_to_the_next_registry(run):
    r = run(*POSTGRES, FAKE_REFUSE="mirror.gcr.io", GITHUB_ACTIONS="true")
    assert r.returncode == 0, r.stdout + r.stderr
    assert _pulls(r) == [MIRROR, ECR], "one try each, no back-off"
    assert _started(r)[0][-1] == ECR
    assert ECR in r.stdout
    (warning,) = [x for x in r.stdout.splitlines() if x.startswith("::warning")]
    assert "toomanyrequests: mirror.gcr.io says no" in warning


def test_every_registry_refusing_fails_with_each_reason(run):
    r = run(*POSTGRES, FAKE_REFUSE="mirror.gcr.io public.ecr.aws")
    assert r.returncode == 1
    assert _pulls(r) == [MIRROR, ECR] and not _started(r)
    assert "mirror.gcr.io says no" in r.stderr and "public.ecr.aws says no" in r.stderr
    assert "no registry served postgres:16: re-run the failed job" in r.stderr


def test_a_tag_that_does_not_exist_is_not_a_re_run(run):
    r = run(
        *POSTGRES,
        FAKE_MISSING="mirror.gcr.io public.ecr.aws",
        GITHUB_ACTIONS="true",
    )
    assert r.returncode == 1
    (error,) = [x for x in r.stdout.splitlines() if x.startswith("::error")]
    assert "no registry has that tag, so check it" in error
    assert "re-run" not in error + r.stderr


def test_a_tag_one_registry_lacks_may_still_be_right(run):
    """The mirror answers for a tag it never cached with its own quota, and a
    new tag can reach one registry before the other: name both remedies."""
    r = run(*POSTGRES, FAKE_REFUSE="mirror.gcr.io", FAKE_MISSING="public.ecr.aws")
    assert r.returncode == 1
    assert f"{ECR} does not exist, so check the tag" in r.stderr
    assert "if it is right, re-run" in r.stderr


def test_a_missing_docker_is_not_a_missing_tag(run):
    r = run(
        *POSTGRES,
        FAKE_REFUSE="mirror.gcr.io public.ecr.aws",
        FAKE_SAYS="docker: command not found",
    )
    assert r.returncode == 1 and "tag" not in r.stderr


def test_a_registry_that_never_answers_is_a_refusal(run):
    r = run(*POSTGRES, "--pull-timeout", "1", FAKE_HANG="mirror.gcr.io")
    assert r.returncode == 0, r.stdout + r.stderr
    assert _pulls(r) == [MIRROR, ECR]
    assert "no answer in 1 s" in r.stdout + r.stderr


def test_a_pull_that_ignores_the_term_is_killed():
    """CR 5971: with TERM alone, a client that ignores it holds the job until
    its own timeout, and the second registry is never tried."""
    text = SCRIPT.read_text(encoding="utf-8")
    assert 'timeout -k 10 "$PULL_TIMEOUT"' in text and "code != 137" in text


def test_the_container_gets_what_services_gave_it(run):
    r = run(
        *POSTGRES,
        *["--publish", "5432:5432", "--env", "POSTGRES_USER=ci"],
        *["--env", "POSTGRES_PASSWORD=two words"],
    )
    (args,) = _started(r)
    pairs = list(zip(args, args[1:]))
    for pair in [
        ("--name", "postgres"),
        ("--publish", "5432:5432"),
        ("--env", "POSTGRES_USER=ci"),
        ("--env", "POSTGRES_PASSWORD=two words"),
        ("--health-cmd", HEALTH),
    ]:
        assert pair in pairs, pair
    assert "--detach" in args


def test_it_waits_until_healthy(run):
    r = run(*POSTGRES, FAKE_STATES="running starting,running starting,running healthy")
    assert r.returncode == 0, r.stdout + r.stderr
    assert sum(c[0] == "inspect" for c in r.calls) == 3


@pytest.mark.parametrize(
    "states,wait,why",
    [
        ("running starting", "1", "not healthy after 1 s"),
        ("running starting,exited unhealthy", "50", "stopped before it was healthy"),
    ],
)
def test_a_container_that_never_gets_healthy_shows_its_log(run, states, wait, why):
    r = run(*POSTGRES, "--wait", wait, FAKE_STATES=states)
    assert r.returncode == 1
    assert why in r.stderr
    assert "FATAL: the database's own log" in r.stderr
    assert "no response from the server" in r.stderr, "the health check's own words"


def test_a_container_docker_wont_start_says_why(run):
    taken = "Bind for 0.0.0.0:5432 failed: port is already allocated"
    r = run(*POSTGRES, FAKE_RUN_FAILS=taken, GITHUB_ACTIONS="true")
    assert "::error title=ci_service::docker could not start postgres" in r.stdout
    assert r.returncode == 1 and taken in r.stderr
    assert _pulls(r) == [MIRROR], "another registry's copy would fail the same"


@pytest.mark.parametrize(
    "image,refs",
    [
        ("postgres:16", [MIRROR, ECR]),
        ("redis:7.0.15", ["mirror.gcr.io/library/redis:7.0.15", "public.ecr.aws/docker/library/redis:7.0.15"]),
        ("postgres@sha256:" + "0" * 64, [f"{MIRROR[:-3]}@sha256:{'0' * 64}", f"{ECR[:-3]}@sha256:{'0' * 64}"]),
        # Not an Official Image: ECR Public serves it under its publisher.
        ("valkey/valkey:7.2.14", ["mirror.gcr.io/valkey/valkey:7.2.14", "public.ecr.aws/valkey/valkey:7.2.14"]),
    ],
)  # fmt: skip
def test_refs_names_each_registry_in_order_and_pulls_nothing(run, image, refs):
    r = run("--refs", image)
    assert r.returncode == 0 and r.stdout.split() == refs
    assert not r.calls


@pytest.mark.parametrize(
    "image",
    [
        "docker.io/library/postgres:16",
        "library/postgres:16",
        "bitnami/postgresql:16",  # an ECR alias need not be Hub's publisher
        "public.ecr.aws/docker/library/postgres:16",
        "localhost:5000/postgres:16",
        "postgres",  # untagged: `latest`, whatever that is today
        "postgres:",
        "$IMAGE",
        "$NAME:16",
        "",
    ],
)
def test_an_image_it_cannot_place_is_refused_before_any_pull(run, image):
    for args in (["--refs", image], ["--image", image, *POSTGRES[2:]]):
        r = run(*args)
        assert r.returncode == 2 and not r.stdout and not r.calls, args
        assert "ci_service:" in r.stderr


def test_a_socket_pg_isready_is_refused(run):
    """The image's entrypoint runs a temporary server while it initialises,
    listening on the socket only, then stops it. A socket pg_isready passes
    there, and the job's first connection is refused (4 of 4 starts, #854)."""
    r = run(*POSTGRES[:-1], "pg_isready -U ci")
    assert r.returncode == 2 and "-h 127.0.0.1" in r.stderr and not r.calls
    r = run(*POSTGRES[:-1], "pg_isready --host=127.0.0.1 -U ci")
    assert r.returncode == 0, r.stderr


@pytest.mark.parametrize(
    "health,ok",
    [
        ("mariadb-admin ping --silent", False),
        ("mysqladmin ping -h localhost", False),  # the socket, to this client
        ("mysqladmin ping -h 127.0.0.1", True),
        ("healthcheck.sh --connect --innodb_initialized", True),
    ],
)
def test_a_socket_mariadb_ping_is_refused(run, health, ok):
    """The same trap: a bare ping passed 1.6 s before the server was up, in 3
    of 3 mariadb:10.11 starts. The image's own healthcheck.sh connects by TCP."""
    r = run(*POSTGRES[:-1], health)
    assert (r.returncode == 0) is ok, r.stderr
    if not ok:
        assert r.returncode == 2 and "-h 127.0.0.1" in r.stderr and not r.calls


@pytest.mark.parametrize("drop", ["--image", "--name", "--health-cmd"])
def test_a_missing_option_is_named(run, drop):
    i = POSTGRES.index(drop)
    r = run(*POSTGRES[:i], *POSTGRES[i + 2 :])
    assert r.returncode == 2 and drop in r.stderr and not r.calls


def test_help_and_unknown_options(run):
    r = run("--help")
    assert r.returncode == 0 and "--refs" in r.stdout and "--health-cmd" in r.stdout
    assert run("--nope").returncode == 2
    assert run("--image").returncode == 2


# --- the marker a copy is recognised by ------------------------------------

# Each version's digest. A change to the script is a new version: a repo's copy
# learns that it lags from the number alone.
SHIPPED: dict[int, str] = {
    1: "b50e43fa2bf0d513f7105611fb5e5a9be2c130ec288379a6d57fbddc61341158",
}


def test_the_marker_is_the_files_own_and_every_change_is_a_version():
    text = SCRIPT.read_text(encoding="utf-8")
    lines = text.splitlines()
    version = int(lines[1].removeprefix(f"{MARK}: version "))
    recorded = lines[2].removeprefix(f"{MARK}-sha256: ")
    zeroed = re.sub(rf"(?m)^({MARK}-sha256: ).*$", rf"\g<1>{'0' * 64}", text)
    digest = hashlib.sha256(zeroed.encode()).hexdigest()
    assert recorded == digest, f"line 3 should record {digest}"
    assert max(SHIPPED) == version and SHIPPED[version] == digest, (
        "ci_service.sh changed: bump its version, and add it to SHIPPED"
    )
