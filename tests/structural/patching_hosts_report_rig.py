"""The rig the daily report's tests share (#486).

A probe fixture host (test_patching_hosts_probe's Host) that runs
`report.sh`, from a copy of the skill's scripts: so the skill's commit is
the fixture's, a fake `.git` HEAD or none, never this checkout's. The
runtimes' binaries and Tailscale are off PATH unless a test puts them back,
and `curl` is a fake inventory service: it takes the key on stdin, keeps
the body, and answers the codes a test queues.
"""

import json
import shutil
import subprocess
from pathlib import Path

from tests.structural.patching_hosts_rig import SKILL, clean_env
from tests.structural.test_patching_hosts_probe import Host as ProbeHost

READ_AT = "2026-12-01T12:00:00+00:00"
KEY = "test-key-0123456789abcdef"
KNOB = (
    "class production\nposture automatic\n"
    "[host web-1]\nreport web-1 http://inventory.example.ts.net:8000 /etc/inventory/key\n"
)
SCHEMA = SKILL / "assets" / "report" / "contract.schema.json"
FIXTURES = SKILL / "assets" / "report" / "fixtures"

# The fake service. Each call takes the next queued code: 000 is a
# transport error (curl prints 000 and exits 7); anything else writes a
# response body to -o and prints the code, as -w '%{http_code}' does.
CURL = r"""
o=; d=; url=
while [ $# -gt 0 ]; do
  case $1 in
    -o) o=$2; shift 2 ;;
    --data-binary) d=${2#@}; shift 2 ;;
    -w | -H | --max-time) shift 2 ;;
    -*) shift ;;
    *) url=$1; shift ;;
  esac
done
T=$CURL_STATE
cat > "$T/header"
env > "$T/env"
cp "$d" "$T/body"
printf '%s\n' "$url" >> "$T/urls"
n=$(head -n 1 "$T/codes")
tail -n +2 "$T/codes" > "$T/codes.next"; mv "$T/codes.next" "$T/codes"
if [ "$n" = 000 ]; then printf 000; echo "curl: (7) Failed to connect" >&2; exit 7; fi
if [ "$n" = 422 ]; then
  printf '{"detail": [{"loc": ["body", "probe", "pending"], "msg": "Field required"}]}' > "$o"
else
  printf '{"created": true}' > "$o"
fi
printf '%s' "$n"
"""


class ReportHost(ProbeHost):
    STUBBED = (*ProbeHost.STUBBED, "php", "nginx", "node", "openssl")

    def __init__(
        self, tmp_path: Path, commit: str | None = None, refresh: bool = True, **kw
    ):
        super().__init__(tmp_path, **kw)
        if refresh:
            self.refreshed()
        self.absent("php", "nginx", "node", "openssl", "tailscale")
        self.skill_repo = tmp_path / "skillrepo"
        self.scripts = self.skill_repo / "skills" / "patching-hosts" / "scripts"
        shutil.copytree(SKILL / "scripts", self.scripts)
        if commit:
            (self.skill_repo / ".git").mkdir()
            (self.skill_repo / ".git" / "HEAD").write_text(commit + "\n")
        self.knob(KNOB)
        self.on("hostname", "*", "web-1\n")
        self.curl_state = tmp_path / "curl"
        self.curl_state.mkdir()
        (self.curl_state / "codes").write_text("")
        self.on("curl", "*", script=CURL)

    def present(self, *names: str) -> "ReportHost":
        """Put NAMES back on PATH, as stubs."""
        self.missing.difference_update(names)
        return self

    def codes(self, *codes: str) -> "ReportHost":
        (self.curl_state / "codes").write_text("".join(c + "\n" for c in codes))
        return self

    def report(
        self, *args: str, rc: int = 0, send: bool = False, key: str | None = KEY
    ) -> subprocess.CompletedProcess:
        """report.sh, under the stubs; --print with a fixed read_at unless SEND."""
        self._write_stubs()
        cmd = [
            "bash",
            str(self.scripts / "report.sh"),
            "--root",
            str(self.root),
            "--config",
            str(self.knob_path),
            "--host",
            "web-1",
        ]
        if not send:
            cmd += ["--print", "--read-at", READ_AT]
        else:
            cmd += ["--retry-delay", "0"]
        cmd += list(args)
        env = clean_env()
        env["PATH"] = f"{self.bin}:{self._system_path()}"
        env["TMPDIR"] = str(self.tmpdir)
        env["STUB_LOG"] = str(self.log)
        env["STUB_CASES"] = str(self.tmp / "cases")
        env["CURL_STATE"] = str(self.curl_state)
        if send and key is not None:
            creds = self.tmp / "creds"
            creds.mkdir(exist_ok=True)
            (creds / "inventory-key").write_text(key + "\n")
            env["CREDENTIALS_DIRECTORY"] = str(creds)
        r = subprocess.run(
            cmd, capture_output=True, text=True, env=env, timeout=180, cwd=self.tmp
        )
        self.result = r
        assert r.returncode == rc, f"exit {r.returncode}\n{r.stdout}\n{r.stderr}"
        return r

    def body(self, *args: str) -> dict:
        r = self.report(*args)
        return json.loads(r.stdout)

    def sent(self) -> dict:
        return json.loads((self.curl_state / "body").read_text())
