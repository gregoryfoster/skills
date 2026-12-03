"""patching-hosts: the evidence redaction's oracle (#739).

quote_line (probe.sh) hides a secret in a line it quotes as evidence. Each
change to it since #726 was measured against the same inputs: a line built
around a unique secret token (zq9...), run through the base and the change,
counting the secrets the change shows that the base hid ("shows again"), and
what it newly hides. Those inputs lived in a session's scratchpad until the
tenth patching-hosts set committed them here, as generators: every corpus is
the same bytes from the same code and seed, and its digest is pinned by
test_patching_hosts_oracle.py.

The corpora:

- ``726``: #726's corpus, deploy-file lines of every form the rule reads
  (2,297 records). No randomness.
- ``731``: the floor's rows, a password flag before a dashed value or a name
  (53,352 records, #731).
- ``f96`` and ``f96b``: the review's fuzz, seeds 101-116 and 201-216, 6,000
  lines each (#731's review, #736).
- ``739``: compose's exec form, its secrets and benign lines, and the issue
  shapes of #739, #737 and #738 (the tenth set).
- ``fl``: fuzz in list form, with brackets, commas and quoted elements, seeds
  301-308, 2,000 lines each (the tenth set).

Every record is ``(kind, text)``: kind ``line`` (each zq9 token in it is a
secret), ``pure:<v>`` (the value <v> itself is) or ``word`` (one word, as
unit_names quotes it).

The suite runs 726 and 739 (test_patching_hosts_oracle.py). The rest take
minutes of CPU, so a set run runs them from here::

    python -m tests.structural.patching_hosts_oracle run BASE_TREE OUT/base
    python -m tests.structural.patching_hosts_oracle run NEW_TREE OUT/new
    python -m tests.structural.patching_hosts_oracle compare OUT/base OUT/new
    python -m tests.structural.patching_hosts_oracle time TREE

A tree is a directory holding ``skills/patching-hosts/scripts`` (a worktree,
or ``git archive <sha> skills/patching-hosts/scripts`` unpacked). ``run``
writes each corpus twice, with quote_line's 160-character cut and without
it; ``--bash`` names another bash (5.2, say). ``compare`` counts a secret
the change shows more of than the base as "shows again", unless the base
shows it without its cut: then no pattern hid it, and the base's second cut
dropped it after its last pass grew the line ("shows again by the cut
alone").
"""

from __future__ import annotations

import argparse
import collections
import hashlib
import itertools
import json
import os
import random
import re
import subprocess
import sys
import tempfile
from pathlib import Path

Record = tuple[str, str]


# --- the corpora --------------------------------------------------------------
class _Tokens:
    """zq9 tokens, numbered from 1: each a unique secret."""

    def __init__(self) -> None:
        self.n = 0

    def __call__(self) -> str:
        self.n += 1
        return f"zq9{self.n:05d}"


def corpus_726() -> list[Record]:
    """#726's corpus: quote_line inputs. Each secret value is a unique zq9
    token; everything else is benign."""
    v = _Tokens()
    recs: list[Record] = []

    def add(kind: str, text: str) -> None:
        recs.append((kind, text))

    names_json = [
        "password", "redis_password", "token", "api_key", "apiKey", "client_secret",
        "secret_key", "db.password", "authToken", "passphrase", "redis_auth", "auth",
        "passwd", "credentials",
    ]  # fmt: skip
    names_opt = [
        "password", "redis-password", "redis-pass", "pass", "token", "auth",
        "redis-auth", "requirepass", "masterauth", "api-key", "secret", "db_pass",
        "authToken", "key", "auth-key", "tokenfile",
    ]  # fmt: skip
    names_env = [
        "REDIS_PASSWORD", "REDIS_PASS", "PASSWORD", "TOKEN", "GITHUB_TOKEN",
        "REDIS_AUTH", "API_KEY", "SECRET_KEY", "PGPASSWORD", "MYTOKEN", "AUTH",
        "DB_PASSWD",
    ]  # fmt: skip
    prefixes = [
        "", "ExecStart=/app ", "ExecStartPre=/usr/bin/redis-cli ", "  ",
        "command: redis-server ", "\t",
    ]  # fmt: skip
    suffixes = ["", " --port 6379", " # redis", ",", " redis://localhost:6379"]

    def qv(style: str) -> str:
        s = v()
        # Every style's text is built, so each call takes two tokens: the
        # corpus's numbering depends on it.
        styles = {"bare": s, "dq": f'"{s}"', "sq": f"'{s}'", "dq2": f'"{s} {v()}"'}
        return styles[style]

    # JSON keys
    for nm, st in itertools.product(names_json, ["dq", "bare"]):
        for ctx in [
            '"redis": {{"host": "localhost", "{k}": {val}}},',
            '  "{k}": {val},',
            '{{"{k}":{val}, "redis": 1}}',
        ]:
            add("line", ctx.format(k=nm, val=qv(st) if st == "dq" else v()))
    # options, spaced and glued
    for nm, p, s in itertools.product(names_opt, prefixes, suffixes):
        add("line", f"{p}--{nm} {qv('bare')}{s}")
        add("line", f"{p}--{nm}={qv('bare')}{s}")
    for nm, st in itertools.product(names_opt, ["dq", "sq", "dq2"]):
        add("line", f"ExecStart=/app --{nm} {qv(st)} --redis")
        add("line", f"ExecStart=/app --{nm}={qv(st)} --redis")
    for p, s in itertools.product(prefixes, suffixes):
        add("line", f"{p}redis-cli -a {v()} ping{s}")
        add("line", f"{p}redis-cli -h redis -a {v()}{s}")
    # env assignments: bare, unit Environment=, quoted, several, compose, export
    for nm in names_env:
        add("line", f"{nm}={v()}")
        add("line", f"Environment={nm}={v()}")
        add("line", f'Environment="{nm}={v()}"')
        add("line", f'Environment="REDIS_DB=0" "{nm}={v()}" "REDIS_HOST=redis"')
        add("line", f"Environment=REDIS_HOST=redis {nm}={v()}")
        add("line", f"      - {nm}={v()}  # redis")
        add("line", f"export {nm}={v()} # redis")
        add("line", f"{nm.lower()}: {v()}  # redis")
        add("line", f'{nm}: "{v()}"  # redis')
    # config directives
    for nm, st in itertools.product(
        [
            "requirepass",
            "masterauth",
            "password",
            "token",
            "auth",
            "redis_password",
            "secret",
        ],
        ["bare", "dq", "dq2", "sq"],
    ):
        add("line", f"{nm} {qv(st)}")
        add("line", f"{nm} {qv(st)} # redis")
        add("line", f"  {nm}  {qv(st)}")
    # headers and URLs
    for p in ["ExecStart=/usr/bin/curl ", "curl -s ", "  - "]:
        add("line", f"{p}-H 'X-Api-Key: {v()}' http://redis:8080")
        add("line", f'{p}-H "Authorization: Bearer {v()}" http://redis:8080')
        add("line", f"{p}-H 'Authorization: Basic {v()}' redis")
        add("line", f"{p}redis://:{v()}@127.0.0.1:6379/0")
        add("line", f"{p}redis://user{v()}:{v()}@redis:6379/0")
        add("line", f"{p}'redis://u:{v()}@redis:6379/0?x=1 y'")
        add("line", f"{p}https://redis.example/?token={v()}&a=1")
        add("line", f"{p}--redis-url=redis://default:{v()}@redis:6379")
        add("line", f"Environment=BROKER_URL=redis://:{v()}@127.0.0.1:6379/0")
    # spaced separators (CR 3064, CR 3066)
    for nm in [
        "password", "REDIS_PASSWORD", "token", "secret", "db_password", "requirepass",
        "masterauth", "db_pass", "api_key", "redis_token", "passphrase", "key",
    ]:  # fmt: skip
        for sep in [" = ", " =", "= ", " : ", " :"]:
            for st in ["bare", "dq", "sq", "dq2"]:
                add("line", f"{nm}{sep}{qv(st)}")
                add("line", f"ExecStart=/app --{nm.lower()}{sep}{qv(st)} --redis")
                add("line", f"  {nm}{sep}{qv(st)}  # redis")
    # benign deploy lines (no zq9 token)
    benign = [
        "ExecStart=/usr/bin/redis-server --port 6379",
        "ExecStart=/usr/bin/redis-server  --port   6379 --bind 127.0.0.1",
        "bind 127.0.0.1 # redis", "port 6379  # redis", "maxmemory 2gb # redis",
        "REDIS_URL=redis://localhost:6379/0",
        '"redis": {"host": "localhost", "port": 6379},', "After=redis-server.service",
        "Requires=redis.service", "Environment=REDIS_HOST=localhost  REDIS_PORT=6379",
        'Environment="REDIS_DB=0"', "key_prefix redis", "token_ttl 3600 # redis",
        "--key-file /etc/redis/tls.key", "password_file /run/secrets/redis",
        "tls-key-file /etc/redis/redis.key", "auth-method md5 # redis", "oauth redis",
        "secret-store redis", "keyspace redis", "tokenizer redis",
        "ExecStart=/app --redis redis://redis:6379 --token-ttl 60",
        "ExecStart=/app --no-password --redis", "redis:", "  redis:", "  image: redis:7",
        "      - redis", "ExecStart=/app --password-file /run/secrets/redis --redis",
        "requirepass", "requirepass # redis", "Description=Redis password rotation",
        "ExecStart=/usr/bin/redis-cli -h redis ping", "ExecStart=/app -a", "passwd redis",
        "key redis", "token redis", "secret redis", "ExecStart=/app --redis-auth-method=md5",
        "ExecStart=/app --redis-key-prefix=app:", "redis://localhost:6379",
        "url: redis://redis:6379/0", 'healthcheck: ["CMD", "redis-cli", "ping"]',
        "ExecStart=/bin/sh -c 'redis-server --port 6379'",
        "PassEnvironment=REDIS_HOST REDIS_PORT", "EnvironmentFile=/etc/redis/env",
        "ExecStart=/app --redis\t--port 6379", "Token=redis",
    ]  # fmt: skip
    benign += [
        "proxy_pass http://redis:6379;", "uwsgi_pass unix:/run/redis.sock;",
        "ssl_certificate_key /etc/ssl/private/redis.key;", "host_key /etc/redis/host.key",
        "--cache-key redis:v1", "ExecStart=/app --port = 6379 --redis", "port = 6379 # redis",
        "bind : 127.0.0.1 # redis", "fastcgi_pass redis:9000;",
        "ExecStart=/app --password-file = /run/redis.pw",
    ]  # fmt: skip
    for b in benign:
        add("line", b)
        add("line", "  " + b)
    # unit words: one word each, as unit_names quotes it
    for nm in names_opt:
        add("word", f"--redis-{nm}={v()}")
        add("word", f"--{nm}={v()}")
    add("word", f"redis://:{v()}@127.0.0.1")
    add("word", f"--redis-url=redis://u:{v()}@redis:6379/0")
    add("word", f"REDIS_PASSWORD={v()}")
    add("word", f"REDIS_AUTH={v()}")
    for b in [
        "--redis=localhost", "redis-server", "/usr/bin/redis-cli", "--redis-port=6379",
        "/etc/redis/redis.conf", "redis.service", "--redis-url=redis://redis:6379/0",
        "redis://localhost:6379",
    ]:  # fmt: skip
        add("word", b)
    return recs


def corpus_731() -> list[Record]:
    """#731's floor corpus: a password flag, then a dashed value or a name.
    kind ``pure:<v>``: the value <v> itself is the secret."""
    v = _Tokens()
    recs: list[Record] = []

    def add(kind: str, text: str) -> None:
        recs.append((kind, text))

    words = (
        "requirepass masterauth token password passwd passphrase pass pwd secret key "
        "apikey authkey credential credentials secretkey accesskey privatekey apitoken "
        "authtoken accesstoken"
    ).split()
    floors = [
        "-a ", "--auth ", "--pass ", "--password ", "--requirepass ", "password=",
        "password= ", "password = ", "token: ", "--api-key=", "--auth=", "-a=", "secret : ",
    ]  # fmt: skip
    for p in ["", "ExecStart=/usr/bin/redis-cli "]:
        for fl in floors:
            for q in ["", '"', "'"]:
                for s in ["", " ping", " --port 6379"]:
                    # the password itself starts with a dash
                    for w in words:
                        val = f"-{w}"
                        add(f"pure:{val}", f"{p}{fl}{q}{val}{q}{s}")
                        add("line", f"{p}{fl}{q}-{v()}-{w}{q}{s}")
                        add("line", f"{p}{fl}{q}-{v()}.{w}{q}{s}")
                        add("line", f"{p}{fl}{q}-{v()}{w.capitalize()}{q}{s}")
                        add("line", f"{p}{fl}{q}--{v()}_{w}{q}{s}")
                    add("line", f"{p}{fl}{q}-{v()}{q}{s}")
                    add("line", f"{p}{fl}{q}--{v()}{q}{s}")
                    # an option the rule reads by name, then its value
                    for w in words:
                        add("line", f"{p}{fl}{q}--{w}{q} {v()}{s}")
                        add("line", f"{p}{fl}{q}-{w}{q} {v()}{s}")
                        add("line", f"{p}{fl}{q}--redis-{w}{q} {v()}{s}")
                        add("line", f"{p}{fl}{q}--{w}={q} {v()}{s}")
                        add("line", f'{p}{fl}{q}--{w}{q} "{v()} {v()}"{s}')
                        add("line", f"{p}{fl}{q}--{w}{q} = {v()}{s}")
                    add("line", f"{p}{fl}{q}X-Api-Key:{q} {v()}{s}")
                    add("line", f"{p}{fl}{q}--redis-auth{q} {v()}{s}")
                    add("line", f"{p}{fl}{q}--redis-auth{q} on{s}")
                    add("line", f"{p}{fl}{q}--password{q} {q}--token{q} {v()}{s}")
                    # benign: a plain value, a plain option after
                    add("line", f"{p}{fl}{q}{v()}{q} --port 6379{s}")
                    add("line", f"{p}{fl}{q}--{v()}{q} --port 6379{s}")
    return recs


_F_FLOOR = [
    "-a", "-A", "--auth", "--AUTH", "--Auth", "--pass", "--password", "--PASSWORD",
    "--requirepass", "password", "PASSWORD", "Passwd", "secret", "SECRET_KEY", "token",
    "Token", "api_key", "apiKey", "auth_key", "db_password", "tokenX", "passwordpassword",
]  # fmt: skip
_F_SEP = ["=", ":", " = ", " : ", " ", "\t", "= ", " =", ": ", "  ", "=\t"]
_F_NAMES = [
    "--password", "--token", "-secret", "--redis-auth", "--auth", "--no-auth", "token:",
    "X-Api-Key:", '"token":', "password=", "--password=", "-a", "--secret-key",
    "-x7-token", "-hunter2Key", "Authorization:", "auth", "--requirepass", "masterauth",
    "--db.password", "--passwd:", "-", "--", "=", ":", "--authToken", "--Token",
    "TOKEN:", "--api-key", "passwordx", "--x-pass",
]  # fmt: skip
_F_MODES = [
    "on",
    "yes",
    "off",
    "required",
    "md5",
    "Bearer",
    "basic",
    "true",
    "1",
    "none",
]
_F_GLOB = [
    "*", "?", "[", "]", "\\", "[a-z]", "&", "~", "$", "!", "^", "(", ")", "{", "}", "|",
    "#", ";", "<", ">", "@", "/", "%", "+",
]  # fmt: skip
_F_FILL = [
    "ExecStart=/usr/bin/redis-cli", "ping", "--port", "6379", "x", "-", "--", "=", ":",
    "host", "/app", "--no-auth-warning", "Environment=REDIS_PASS=", "redis://", "h:1",
    "#", "\\",
]  # fmt: skip


class _Fuzz:
    """#731's review fuzz: random lines aimed at the cursor scan, the ^
    guard, MASK_NEXT chains, open quotes, glob characters and case."""

    def __init__(self, seed: int) -> None:
        self.rnd = random.Random(seed)
        self.c = 0

    def s(self) -> str:
        self.c += 1
        return "zq9" + self.rnd.choice(["", "A", "b"]) + str(self.c)

    def val(self) -> str:
        rnd = self.rnd
        r = rnd.random()
        v = self.s()
        if r < 0.15:
            return v
        if r < 0.25:
            return '"' + v + " " + self.s() + '"'
        if r < 0.32:
            return "'" + v + "'"
        if r < 0.40:  # an open quote
            return '"' + v + rnd.choice(["", " " + self.s(), " x"])
        if r < 0.45:
            return "'" + v + rnd.choice(["", " " + self.s()])
        if r < 0.55:
            return v + rnd.choice(_F_GLOB) + rnd.choice(["", self.s(), "x"])
        if r < 0.60:
            return rnd.choice(_F_GLOB) + v
        if r < 0.65:
            return "-" + v
        if r < 0.70:
            return v + rnd.choice(['"', "'"])
        if r < 0.75:
            scheme = rnd.choice(["http", "redis", "Postgres"])
            return scheme + "://" + self.s() + ":" + self.s() + "@h/x?token=" + self.s()
        return rnd.choice(_F_MODES)

    def name(self) -> str:
        n = self.rnd.choice(_F_NAMES)
        q = self.rnd.choice(["", "", '"', "'"])
        return q + n + q

    def seg(self) -> str:
        rnd = self.rnd
        r = rnd.random()
        if r < 0.35:
            f = rnd.choice(_F_FLOOR)
            sep = rnd.choice(_F_SEP)
            if f.startswith("-") and sep in (":", ": ", " : ") and rnd.random() < 0.5:
                sep = " "
            out = f + sep
            k = rnd.choice([0, 1, 1, 2, 3])
            parts = [self.name() for _ in range(k)]
            parts.append(self.val())
            js = [
                rnd.choice([" ", " ", "\t", " = ", " : ", "=", ""]) for _ in parts[1:]
            ]
            o = parts[0]
            for j, p in zip(js, parts[1:]):
                o += j + p
            return out + o
        if r < 0.55:
            return self.name()
        if r < 0.70:
            return self.val()
        if r < 0.80:
            return rnd.choice(_F_GLOB) * rnd.randint(1, 3)
        return rnd.choice(_F_FILL)

    def line(self) -> str:
        rnd = self.rnd
        k = rnd.randint(1, 8)
        segs = [self.seg() for _ in range(k)]
        if rnd.random() < 0.15 and segs:  # repeated text: first-occurrence vs leftmost
            segs = segs + segs[: rnd.randint(1, len(segs))]
            rnd.shuffle(segs)
        line = ""
        for g in segs:
            if line:
                line += rnd.choice(["", " ", " ", " ", "\t", '"', "'", "  "]) + g
            else:
                line += rnd.choice(["", "", " ", "\t"]) + g
        if rnd.random() < 0.05:
            line = rnd.choice(["", " ", "\t ", "   "])
        return line.replace("\n", " ")

    # The tenth set's list form (#739): a list's elements, quoted alike or
    # not, joined by a comma with or without spaces.
    def element(self) -> str:
        rnd = self.rnd
        r = rnd.random()
        if r < 0.30:
            return rnd.choice(_F_FLOOR + _F_NAMES)
        if r < 0.55:
            return self.val()
        if r < 0.65:
            return self.seg()
        if r < 0.80:
            return rnd.choice(
                _F_FILL + ["redis-cli", "redis-server", "CMD", "ping", "-h"]
            )
        return rnd.choice(_F_MODES + _F_GLOB)

    def list_line(self) -> str:
        rnd = self.rnd
        lead = rnd.choice(
            [
                "command: ",
                "    test: ",
                "entrypoint: ",
                "args: ",
                "ExecStart=/app ",
                "",
                '"cmd": ',
            ]
        )
        q = rnd.choice(['"', '"', "'", "", "?"])
        join = rnd.choice([", ", ",", ", ", " , ", ",  ", ",\t"])
        els = []
        for _ in range(rnd.randint(1, 8)):
            e = self.element()
            eq = rnd.choice(['"', "'", ""]) if q == "?" else q
            els.append(eq + e + eq)
        pad = rnd.choice(["", "", " "])
        tail = rnd.choice(["", "", "", " # redis", ",", " " + self.seg()])
        return (lead + "[" + pad + join.join(els) + pad + "]" + tail).replace("\n", " ")


def fuzz(seed: int, n: int) -> list[str]:
    """genr.py <seed> <n>: n lines of #731's review fuzz."""
    f = _Fuzz(seed)
    return [f.line() for _ in range(n)]


def fuzz_lists(seed: int, n: int) -> list[str]:
    """n lines of list-form fuzz (#739)."""
    f = _Fuzz(seed)
    return [f.list_line() for _ in range(n)]


def corpus_739() -> list[Record]:
    """Compose's exec form (#739 part 1), with the issue shapes of #739's
    parts 2 and 3, #737 and #738: secrets, each a zq9 token, and benign
    lines of the same forms."""
    v = _Tokens()
    recs: list[Record] = []

    def add(text: str) -> None:
        recs.append(("line", text))

    leads = [
        "command: ",
        "    command: ",
        "entrypoint: ",
        "      test: ",
        "args: ",
        "  - ",
    ]
    # (quote, joiner, padding): spaced and quoted, unspaced, unquoted, single.
    styles = [
        ('"', ", ", ""), ('"', ",", ""), ("", ", ", ""), ("", ",", ""), ("'", ", ", ""),
        ('"', ", ", " "), ('"', " , ", ""),
    ]  # fmt: skip

    def lst(lead: str, style: tuple[str, str, str], els: list[str]) -> str:
        q, j, pad = style
        return lead + "[" + pad + j.join(q + e + q for e in els) + pad + "]"

    flags = [
        "--requirepass", "--masterauth", "-a", "--pass", "--password", "--auth",
        "--token", "--api-key", "--secret", "--db-password", "--redis-password",
        "--auth-token", "--passphrase",
    ]  # fmt: skip
    for lead, st in itertools.product(leads, styles):
        for fl in flags:
            add(lst(lead, st, ["redis-server", fl, v()]))
            add(lst(lead, st, ["redis-cli", fl, v(), "ping"]))
            add(
                lst(
                    lead,
                    st,
                    ["redis-cli", "-h", "redis", fl, v(), "--no-auth-warning", "ping"],
                )
            )
            add(lst(lead, st, ["app", f"{fl}={v()}", "--port", "6379"]))
        add(lst(lead, st, ["CMD", "redis-cli", "-a", v(), "ping"]))
        add(lst(lead, st, ["redis-server", "--port", "6379", "--requirepass", v()]))
        add(lst(lead, st, ["redis-server", "--requirepass", f"{v()} {v()}"]))
        add(lst(lead, st, ["sh", "-c", f"redis-cli -a {v()} ping"]))
        # benign: the same forms with no secret
        add(lst(lead, st, ["redis-server", "--port", "6379"]))
        add(lst(lead, st, ["redis-server", "--appendonly", "yes", "--save", "60 1"]))
        add(lst(lead, st, ["CMD", "redis-cli", "ping"]))
        add(lst(lead, st, ["CMD", "redis-cli", "-h", "redis", "-p", "6379", "ping"]))
        add(
            lst(
                lead,
                st,
                ["app", "--token-ttl", "60", "--password-file", "/run/secrets/redis"],
            )
        )
        add(
            lst(
                lead,
                st,
                ["app", "--auth-method", "md5", "--key-file", "/etc/redis/tls.key"],
            )
        )
        add(lst(lead, st, ["CMD-SHELL", "redis-cli ping | grep PONG"]))
    # #739 part 2: a quoted option with a spaced separator.
    names = [
        "--requirepass",
        "--pass",
        "--masterauth",
        "--api-key",
        "--auth",
        "--password",
        "--token",
    ]
    for nm, sep, q in itertools.product(names, [" = ", " : ", " =", "= "], ['"', "'"]):
        add(f"app {q}{nm}{sep}{v()}{q}")
        add(f"ExecStart=/app {q}{nm}{sep}{v()}{q} --port 6379")
    # #739 part 3: a quoted option whose value is its own word.
    for nm, q in itertools.product(
        ["-a", "--auth", "--requirepass", "--pass"], ['"', "'"]
    ):
        add(f"app {q}{nm}{q} {v()}")
        add(f"redis-cli {q}{nm}{q} {v()} ping")
    # #737: mid-line, a secret's bare name, a word, a spaced separator.
    for nm, w, sep in itertools.product(
        ["PASSWORD", "token", "secret", "REDIS_PASSWORD"],
        ['"--"', "x", "'--'"],
        [" : ", " = "],
    ):
        add(f"/app {nm} {w}{sep}{v()}")
        add(f"ExecStart=/app {nm} {w}{sep}{v()}")
    add(f'PASSWORD "--" : {v()} PASSWORD "--" : {v()}')
    # #738: a glued quoted value, then a quoted flag.
    for fl, g in itertools.product(
        ["--auth", "-a", "--requirepass", "--pass"], ["-a", "--auth"]
    ):
        add(f'{fl} "{v()}""{g} {v()}"')
        add(f'app {fl} "{v()}""{g} {v()}" z')
    # benign of those forms
    for b in [
        'app "--port = 6379"',
        'app "-p" 6379',
        '/app PORT "--" : 6379',
        'app --name "x""-p 1"',
        'echo "-a" ok',
        "ls -a /tmp",
    ]:
        add(b)
    # A quoted option's spaced = with a value of more than one word, one
    # left open, or quoted on its own (CR 3515): appended, so the records
    # above keep their numbers.
    for q in ['"', "'"]:
        add(f"app {q}--requirepass = {v()} {v()}{q}")
        add(f"app {q}--requirepass = {v()}")
        add(f"app {q}--requirepass{q} = {v()}")
    return recs


CORPORA = ("726", "731", "f96", "f96b", "739", "fl")
SEEDS = {"f96": range(101, 117), "f96b": range(201, 217), "fl": range(301, 309)}
SEED_LINES = {"f96": 6000, "f96b": 6000, "fl": 2000}


def corpus(name: str) -> list[Record]:
    if name == "726":
        return corpus_726()
    if name == "731":
        return corpus_731()
    if name == "739":
        return corpus_739()
    gen = fuzz_lists if name == "fl" else fuzz
    return [("line", t) for s in SEEDS[name] for t in gen(s, SEED_LINES[name])]


def corpus_bytes(name: str) -> bytes:
    """The corpus as the eighth set wrote it: id US kind US text RS, or a
    fuzz file's lines."""
    recs = corpus(name)
    if name in SEEDS:
        return "".join(t + "\n" for _, t in recs).encode()
    return "".join(f"{i}\x1f{k}\x1f{t}\x1e" for i, (k, t) in enumerate(recs)).encode()


def digest(name: str) -> str:
    return hashlib.sha256(corpus_bytes(name)).hexdigest()


# --- running a tree ---------------------------------------------------------------
def _scripts(tree: Path) -> Path:
    return Path(tree) / "skills" / "patching-hosts" / "scripts"


def quote_block(probe: str, cut: bool = True) -> str:
    """probe.sh's text from MASK_V= through quote_line: what quotes a line."""
    begin = probe.index("\nMASK_V=") + 1
    end = probe.index("\n}\n", probe.index("\nquote_line() {")) + 3
    block = probe[begin:end]
    if not cut:
        # Without the 160-character cut: the eighth set's "nc" runs.
        assert block.count("-gt 160 ]") == 2, "quote_line's cut moved"
        block = block.replace("-gt 160 ]", "-gt 1000000 ]")
    return block


def _script(tree: Path, cut: bool) -> str:
    s = _scripts(tree)
    return (
        "set -u; export LC_ALL=C\n"
        f'. "{s / "_probe-lib.sh"}"\n'
        f"{quote_block((s / 'probe.sh').read_text(), cut)}\n"
        "set +e\n"
        'while IFS= read -r l; do quote_line q "$l"; printf "%s\\n" "$q"; done\n'
    )


def run_lines(
    tree: Path, lines: list[str], cut: bool = True, bash: str = "bash", jobs: int = 0
) -> list[str]:
    """quote_line of each line, from TREE's probe.sh and _probe-lib.sh."""
    jobs = jobs or min(8, os.cpu_count() or 1)
    jobs = max(1, min(jobs, len(lines)))
    # Dealt round, not cut in runs: a corpus's long lines sit together.
    chunks = [lines[i::jobs] for i in range(jobs)]
    with tempfile.TemporaryDirectory() as d:
        body = Path(d) / "ql.sh"
        body.write_text(_script(tree, cut))
        procs = []
        for i, c in enumerate(chunks):
            src, dst, err = (Path(d) / f"{i}.{x}" for x in ("in", "out", "err"))
            src.write_bytes("".join(t + "\n" for t in c).encode())
            # Files, not pipes: a pipe read one process at a time stalls the
            # rest once it fills.
            with src.open("rb") as fi, dst.open("wb") as fo, err.open("wb") as fe:
                p = subprocess.Popen(
                    [bash, str(body)],
                    stdin=fi,
                    stdout=fo,
                    stderr=fe,
                    env={
                        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
                        "LC_ALL": "C",
                    },
                )
            procs.append((p, dst, err, c))
        out = [""] * len(lines)
        for i, (p, dst, err, c) in enumerate(procs):
            p.wait()
            got = dst.read_bytes().decode("utf-8", "surrogateescape").split("\n")[:-1]
            # A tree that fails (a function missing, an unbound variable) must
            # not read as a redaction result (CR 3514): any exit or stderr is.
            why = err.read_bytes().decode("utf-8", "replace")
            if p.returncode or why or len(got) != len(c):
                raise RuntimeError(
                    f"{tree}: exit {p.returncode}, {len(got)} of {len(c)} lines"
                    f" quoted: {why[:400]}"
                )
            out[i::jobs] = got
    return out


# --- comparing two runs ---------------------------------------------------------------
_SECRET = re.compile(r"zq9[A-Za-z0-9]*")
_WORD = re.compile(r"[A-Za-z0-9]+")


def _shown(kind: str, out: str) -> collections.Counter:
    if kind.startswith("pure:"):
        return collections.Counter({kind[5:]: out.count(kind[5:])})
    return collections.Counter(_SECRET.findall(out))


def _benign(kind: str, text: str, out: str) -> collections.Counter:
    words = collections.Counter(
        w for w in _WORD.findall(out) if not w.startswith("zq9")
    )
    if kind.startswith("pure:"):
        words -= collections.Counter(_WORD.findall(kind[5:]))
    return words


def compare(
    recs: list[Record],
    base: list[str],
    new: list[str],
    base_nc: list[str] | None = None,
) -> dict:
    """Shows again: a record where NEW shows a secret more often than BASE.
    Newly hidden: one where it shows a secret less often (secret), or a
    benign word less often with no secret gained (benign)."""
    res = collections.Counter()
    ex: dict[str, list] = collections.defaultdict(list)
    # Runs of another corpus, or cut short, don't line up (CR 3517).
    if not len(recs) == len(base) == len(new) == len(base_nc or base):
        raise ValueError(
            f"{len(recs)} records, runs of {len(base)} and {len(new)} lines"
        )
    for i, ((kind, text), b, n) in enumerate(zip(recs, base, new, strict=True)):
        if b != n:
            res["changed"] += 1
        sb, sn = _shown(kind, b), _shown(kind, n)
        if +sn:
            res["secret still shown"] += 1
        # A token the cut ends (zq9A27...) is part of the one the other run
        # shows whole: no more of it shows.
        more = [s for s in sn - sb if not any(w.startswith(s) for w in sb)]
        if more and base_nc is not None:
            # Shown by the base without its cut: no pattern hid it, the base's
            # second cut dropped it after its last pass grew the line.
            whole = _shown(kind, base_nc[i])
            if all(any(w.startswith(s) for w in whole) for s in more):
                res["shows again by the cut alone"] += 1
                ex["shows again by the cut alone"].append((i, text, b, n))
                more = []
        if more:
            res["shows again"] += 1
            ex["shows again"].append((i, text, b, n))
        elif sb - sn:
            res["secret newly hidden"] += 1
            ex["secret newly hidden"].append((i, text, b, n))
        if not more and _benign(kind, text, b) - _benign(kind, text, n):
            res["benign newly hidden"] += 1
            ex["benign newly hidden"].append((i, text, b, n))
    return {"records": len(recs), **res, "examples": ex}


# --- the suite's pin ----------------------------------------------------------------
# The records of 726 and 739 whose secret shows, as test_patching_hosts_oracle
# accepts them; ``pin TREE`` rewrites the file, once for both (CR 3518).
PINNED = ("726", "739")
ACCEPTED = Path(__file__).with_name("patching_hosts_oracle_accepted.json")


def ranges(ids: list[int]) -> str:
    """1,2,3,5 -> "1-3,5"."""
    runs: list[list[int]] = []
    for i in sorted(ids):
        if runs and i == runs[-1][1] + 1:
            runs[-1][1] = i
        else:
            runs.append([i, i])
    return ",".join(f"{a}-{b}" if a != b else str(a) for a, b in runs)


def ids(text: str) -> set[int]:
    out: set[int] = set()
    for r in filter(None, text.split(",")):
        a, _, b = r.partition("-")
        out.update(range(int(a), int(b or a) + 1))
    return out


# --- the command line -------------------------------------------------------------------
def _write(path: Path, lines: list[str]) -> None:
    path.write_bytes(
        "".join(t + "\n" for t in lines).encode("utf-8", "surrogateescape")
    )


def _read(path: Path) -> list[str]:
    return path.read_bytes().decode("utf-8", "surrogateescape").split("\n")[:-1]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="quote each corpus through TREE into OUT")
    r.add_argument("tree", type=Path)
    r.add_argument("out", type=Path)
    r.add_argument("--corpus", action="append", choices=CORPORA)
    r.add_argument("--bash", default="bash")
    r.add_argument("--jobs", type=int, default=0)
    c = sub.add_parser("compare", help="shows again and newly hidden, BASE against NEW")
    c.add_argument("base", type=Path)
    c.add_argument("new", type=Path)
    c.add_argument("--examples", type=int, default=8)
    t = sub.add_parser("time", help="quote_line on a line of N '--auth on' pairs")
    t.add_argument("tree", type=Path)
    t.add_argument("--pairs", type=int, default=400)
    t.add_argument("--runs", type=int, default=3)
    t.add_argument("--bash", default="bash")
    g = sub.add_parser("write", help="write a corpus's bytes to stdout")
    g.add_argument("corpus", choices=CORPORA)
    sub.add_parser("digests", help="each corpus's sha256")
    pn = sub.add_parser("pin", help="pin TREE's shown records of 726 and 739")
    pn.add_argument("tree", type=Path)
    a = ap.parse_args(argv)

    if a.cmd == "write":
        sys.stdout.buffer.write(corpus_bytes(a.corpus))
    elif a.cmd == "pin":
        pinned = {}
        for name in PINNED:
            recs = corpus(name)
            out = run_lines(a.tree, [t for _, t in recs])
            pinned[name] = ranges(
                [i for i, ((k, _), q) in enumerate(zip(recs, out)) if +_shown(k, q)]
            )
        ACCEPTED.write_text(json.dumps(pinned, indent=1, sort_keys=True) + "\n")
        print(f"{ACCEPTED.name}: {pinned}", file=sys.stderr)
    elif a.cmd == "digests":
        print(json.dumps({n: digest(n) for n in CORPORA}, indent=1))
    elif a.cmd == "run":
        a.out.mkdir(parents=True, exist_ok=True)
        for name in a.corpus or CORPORA:
            lines = [t for _, t in corpus(name)]
            for cut in (True, False):
                out = run_lines(a.tree, lines, cut, a.bash, a.jobs)
                _write(a.out / f"{name}.{'cut' if cut else 'nc'}", out)
            print(f"{name}: {len(lines)} lines", file=sys.stderr)
    elif a.cmd == "compare":
        report = {}
        runs = {f.name for d in (a.base, a.new) for f in d.iterdir()}
        for one in sorted(runs):
            if not ((a.base / one).exists() and (a.new / one).exists()):
                print(f"{one}: in one run only, not compared", file=sys.stderr)
        for f in sorted(a.new.iterdir()):
            name = f.name.split(".")[0]
            if name not in CORPORA or not (a.base / f.name).exists():
                continue
            nc = a.base / f"{name}.nc"
            res = compare(
                corpus(name),
                _read(a.base / f.name),
                _read(f),
                _read(nc) if f.name.endswith(".cut") and nc.exists() else None,
            )
            ex = res.pop("examples")
            report[f.name] = res
            for k in (
                "shows again",
                "shows again by the cut alone",
                "secret newly hidden",
                "benign newly hidden",
            ):
                for e in ex.get(k, [])[: a.examples]:
                    print(f"{f.name} {k.upper()}: {e[1]!r} -> {e[3]!r} (was {e[2]!r})")
        print(json.dumps(report, indent=1))
    elif a.cmd == "time":
        s = _scripts(a.tree)
        body = (
            "set -u; export LC_ALL=C\n"
            f'. "{s / "_probe-lib.sh"}"\n'
            f"{quote_block((s / 'probe.sh').read_text())}\n"
            "set +e\n"
            f'l="ExecStart=/app"; for ((i=0;i<{a.pairs};i++)); do l+=" --auth on"; done\n'
            "TIMEFORMAT=%R\n"
            f'for r in $(seq {a.runs}); do time quote_line q "$l"; done\n'
            'printf "bash %s bytes=%s out=%.60s\\n" "$BASH_VERSION" "${#l}" "$q" >&2\n'
        )
        p = subprocess.run(
            [a.bash, "-c", body], capture_output=True, text=True, check=True
        )
        print(p.stderr.strip())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
