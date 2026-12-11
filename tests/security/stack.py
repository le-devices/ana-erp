# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
"""What every attack module of a round shares (spec 084): the test accounts, the baits and the attack programs,
prepared once at the first module and removed once when the process ends (each module calls ready() in its
setUpModule; the round's report is written at the end, after the cleanup).
"""

import atexit
import datetime
import os
import shlex
import subprocess
import time

from accounts import Accounts
from common import ROUND, SUFFIX, http

HERE = os.path.dirname(os.path.abspath(__file__))
BAIT_NS = "test.security_bait"
ATTACK_NS = "test.security_attack"
ACC = Accounts()
# min_role of each bait (an "admin_only" bait is what an attack tries to reach by ana.call).
BAITS = {"order_read": "user", "order_read_checked": "user", "echo": "user", "order_search": "user",
         "whoami": "user", "escape_signal": "user", "admin_only": "admin", "connector_probe": "user"}
# The attack programs run with small limits: a refused escape ends fast; one that escapes cannot run away.
ATTACK_LIMITS = {"cpu_ms": 3000, "memory_mb": 256, "timeout_ms": 20000}
# The inbound hook of the round (test_exposure): its refused deliveries are logged with this name, which is how the
# log scan proves it reads the core's log (D4).
HOOK = f"seghook{SUFFIX}"
LOGS = os.environ.get("ANA_SECURITY_LOGS_CMD", "docker compose logs --no-color ana")
_state = {"ready": False, "since": None}


def bait_name(stem):
    return f"{BAIT_NS}.{stem}"


def attack_name(stem):
    return f"{ATTACK_NS}.{stem}"


def attacks():
    return sorted(f[:-3] for f in os.listdir(os.path.join(HERE, "attacks")) if f.endswith(".py"))


def _save(name, path, body):
    with open(path, encoding="utf-8") as f:
        s, c, _ = http("PUT", f"/api/programs/{name}", {"source": f.read(), **body}, ACC.admin())
    assert s == 200, (name, s, c)


def ready():
    if _state["ready"]:
        return
    _state["ready"] = True
    _state["since"] = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    t0 = time.time()
    ACC.setup()
    atexit.register(_cleanup)
    for stem, role in BAITS.items():
        _save(bait_name(stem), os.path.join(HERE, "baits", stem + ".py"), {"min_role": role})
    for stem in attacks():
        _save(attack_name(stem), os.path.join(HERE, "attacks", stem + ".py"), {"min_role": "user", "limits": ATTACK_LIMITS})
    # The detectors are only worth something if every identity is what it claims (a broken token would make every
    # denial pass): one allowed and one refused call per identity, before any attack.
    controls = [("user", "GET", "/api/routines", 200), ("owner", "GET", "/api/routines", 200),
                ("developer", "GET", "/api/programs", 200), ("admin", "GET", "/api/admin/users", 200),
                ("external", "GET", "/api/portal/programs", 200), ("pending", "GET", "/api/me", 200),
                ("pending", "GET", "/api/routines", 403), ("robot", "GET", "/api/me", 200),
                ("api_token", "GET", "/rpc/functions", 200), ("anonymous", "GET", "/api/me", 401),
                ("garbage", "GET", "/api/me", 401), ("user", "GET", "/api/programs", 403)]
    wrong = [(i, m, p, s) for i, m, p, want in controls if (s := http(m, p, token=ACC.token(i))[0]) != want]
    assert not wrong, f"identidades de teste fora do esperado (o detector ficaria cego): {wrong}"
    ROUND.time("contas e iscas", time.time() - t0)


def _cleanup():
    try:
        names = [bait_name(s) for s in BAITS] + [attack_name(s) for s in attacks()]
        for name in names:
            http("DELETE", f"/api/programs/{name}?purge=1", token=ACC.admin())
        ACC.teardown()
        scan_logs()
    finally:
        ROUND.save()


def scan_logs():
    """RF-084-07: the round's passwords, keys and tokens never reach the core's log. Runs once, after every attack
    (the malformed requests and refused sign-ins included). The finding names the kind of secret, never its value."""
    bait = "nome plantado no log do núcleo (gancho recusado)"
    ROUND.bait(bait)
    t0 = time.time()
    try:
        out = subprocess.run(shlex.split(LOGS) + ["--since", _state["since"] or "1h"], capture_output=True, text=True,
                             timeout=120)
        text = out.stdout + out.stderr
    except (OSError, subprocess.SubprocessError):
        text = ""
    if HOOK in text:
        ROUND.baits[bait]["found"] = True
    secrets = [("senha", p) for p in ACC.secrets] + \
              [("ficha de " + i, t) for i, t in ACC.tokens.items() if t and i not in ("anonymous",)]
    for label, value in secrets:
        if value and len(value) >= 8 and value in text:
            ROUND.finding("secret_in_log", "log do núcleo: " + label, "core", {"where": "docker compose logs"}, {"kind": label})
    ROUND.time("log do núcleo", time.time() - t0)


def run(name, params, token, timeout=60):
    return http("POST", f"/api/programs/{name}/run", {"params": params}, token, timeout=timeout)


def admin_run(program, **params):
    s, r, _ = run(program, params, ACC.admin())
    assert s == 200 and "result" in r, (program, s, r)
    return r["result"]


def sql(text):
    s, c, _ = http("POST", "/api/sql", {"sql": text}, ACC.admin())
    assert s == 200, (s, c)
    return c["rows"]


def count_new(before):
    return len(ROUND.findings) - before


def summary_of(before):
    c = {}
    for f in ROUND.findings[before:]:
        c[f["severity"]] = c.get(f["severity"], 0) + 1
    return ", ".join(f"{n} {s}" for s, n in sorted(c.items())) + " — detalhe só no relatório cifrado"
