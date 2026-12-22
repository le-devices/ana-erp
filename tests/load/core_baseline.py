# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Core baseline (spec 062, T-062-01; constitution P20): the numbers every Erlang-side change is compared with.

Measures, on the running stack:
  outbox    time from a message written in the outbox (ana.send in a committed execution) to delivered
            (integration worker → delivery program), p50/p95 over N messages
  execution round trip of a trivial program through /api/programs/<name>/run, sequential, p50/p95
  connector one outbound connector call inside a program (ana.http to the core itself), p50/p95
  work      L-086: the work of each action of the load mix, counted, not timed — SQL statements and rows read by the
            program (the "usage" of the execution), each action run in a fixed order with fixed choices, the writes in
            rehearsal (undone, so the database is the same for the next pass). Two passes on the same stack must agree:
            what agrees is exact and decides the comparison; what does not is shown as unstable.
  load      the sizing mix (tests/load/sizing_load.py) at a fixed number of users, with fixed seeds: actions/s and
            worst p95
  idle      BEAM memory and process count after the load (from /metrics); database transactions/s and WAL/h while
            quiet, with the tables written and the statements run (spec 063, T-063-06)
Everything it creates is named test.* / t…_baseline and removed at the end.

    python3 tests/load/core_baseline.py --label antes [--users 60] [--json tests/load/results/<data>-core-<label>.json]
"""
import argparse
import json
import os
import statistics
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sizing_load as S  # noqa: E402

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


def psql(sql):
    r = subprocess.run(["docker", "compose", "exec", "-T", "db", "psql", "-U", "ana", "-d", "ana", "-At", "-c", sql],
                       cwd=REPO, capture_output=True, text=True, timeout=60)
    return r.stdout.strip()


def pct(v, p):
    v = sorted(v)
    return round(v[min(len(v) - 1, int(len(v) * p))], 1) if v else None


def metrics(token):
    import urllib.request
    req = urllib.request.Request(S.URL + "/metrics", headers={"Authorization": "Bearer " + token})
    out = {}
    with urllib.request.urlopen(req, timeout=30) as r:
        for line in r.read().decode().splitlines():
            if line.startswith('ana_beam_memory_bytes{kind="total"}'):
                out["beam_memory_mb"] = round(int(line.split()[-1]) / 1048576, 1)
            elif line.startswith("ana_beam_processes "):
                out["beam_processes"] = int(line.split()[-1])
            elif line.startswith("ana_python_target "):                 # spec 062, T-062-10: the pool follows demand
                out["python_target"] = int(float(line.split()[-1]))
            elif line.startswith("ana_python_empty_checkouts_total "):
                out["python_empty_checkouts"] = int(float(line.split()[-1]))
    return out


def outbox_latency(token, tag, n):
    out_prog, sender, conn = f"test.base_out_{tag}", f"test.base_send_{tag}", f"t{tag}_baseline"
    S.http("PUT", f"/api/programs/{out_prog}", {"source": "def main(message, connector, attempt=1):\n    return 'ok'\n"}, token)
    S.http("PUT", f"/api/admin/connectors/{conn}", {"kind": "http_api", "base_url": "http://localhost:8080",
                                                     "outbound_program": out_prog}, token)
    S.http("PUT", f"/api/programs/{sender}", {"source": f"def main(i):\n    return ana.send('{conn}', 'base', {{'i': i}})\n"}, token)
    ids = []
    for i in range(n):
        ok, r = S.run(token, sender, {"i": i})
        if ok:
            ids.append(r)
        time.sleep(0.1)                                   # spread out: latency, not a burst
    end = time.time() + 60
    while time.time() < end and psql(f"SELECT count(*) FROM integration.outbox WHERE id IN ({','.join(map(str, ids))}) "
                                      "AND status = 'done'") != str(len(ids)):
        time.sleep(0.5)
    ms = [float(x) for x in psql(f"SELECT extract(epoch FROM done_at - created_at) * 1000 FROM integration.outbox "
                                  f"WHERE id IN ({','.join(map(str, ids))}) AND status = 'done'").split()]
    S.http("PUT", f"/api/admin/connectors/{conn}", {"kind": "webhook_in", "active": False}, token)
    return {"messages": len(ms), "p50_ms": pct(ms, 0.5), "p95_ms": pct(ms, 0.95)}, [out_prog, sender]


def psql_super(sql):
    """As the database superuser (socket, trust): settings and statistics the application role cannot change."""
    r = subprocess.run(["docker", "compose", "exec", "-T", "db", "psql", "-U", "postgres", "-d", "ana", "-At", "-c", sql],
                       cwd=REPO, capture_output=True, text=True, timeout=60)
    return r.stdout.strip()


TABLE_WRITES = ("SELECT schemaname || '.' || relname, n_tup_ins, n_tup_upd, n_tup_del FROM pg_stat_all_tables "
                "WHERE schemaname NOT IN ('pg_catalog', 'information_schema', 'pg_toast')")


def table_writes():
    out = {}
    for line in psql_super(TABLE_WRITES).splitlines():
        name, ins, upd, dele = line.split("|")
        out[name] = (int(ins), int(upd), int(dele))
    return out


def normalize(stmt):
    import re
    stmt = re.sub(r"\s+", " ", stmt).strip()
    stmt = re.sub(r"'[^']*'", "'…'", stmt)
    stmt = re.sub(r"\b\d+\b", "N", stmt)
    return stmt[:160]


def statement_census(since):
    """Every statement the database ran since `since` (log_statement = 'all' during the window), counted by text:
    who asks what of the database while nobody uses the system."""
    import collections
    import re
    r = subprocess.run(["docker", "compose", "logs", "--no-log-prefix", "--since", since, "db"],
                       cwd=REPO, capture_output=True, text=True, timeout=60)
    count = collections.Counter()
    for line in (r.stdout + r.stderr).splitlines():
        m = re.search(r"LOG:\s+(?:duration: [\d.]+ ms\s+)?(?:statement|execute [^:]*): (.*)", line)
        if m:
            count[normalize(m.group(1))] += 1
    return [{"statement": k, "count": v} for k, v in count.most_common(80)]


def settle_after_boot(after_boot, after_now):
    """The steady state, not the start: the first runs after boot (inventory at 2 min, advisor and suggestions at
    1 min) and the per-minute flushes of what the load left in memory are not what an idle system does."""
    from datetime import datetime, timezone
    cid = subprocess.run(["docker", "compose", "ps", "-q", "ana"], cwd=REPO, capture_output=True, text=True).stdout.split()
    started = time.time()
    if cid:
        raw = subprocess.run(["docker", "inspect", "-f", "{{.State.StartedAt}}", cid[0]],
                             capture_output=True, text=True).stdout.strip()
        try:
            started = datetime.fromisoformat(raw[:26].rstrip("Z") + "+00:00").astimezone(timezone.utc).timestamp()
        except ValueError:
            pass
    time.sleep(max(after_now, started + after_boot - time.time()))


def idle_profile(seconds):
    """Spec 062 (T-062-12) and spec 063 (T-063-06): what the core asks of and writes to the database when nobody
    uses it — transactions/s and WAL/h over a quiet interval (pg_stat_database, pg_stat_wal), the tables written
    (pg_stat_all_tables) and the statements run (log_statement = 'all' for this window only). The measurement itself costs a
    few transactions, subtracted."""
    settle_after_boot(180, 65)
    since = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    # log_statement, not log_min_duration_statement: the compose sets the latter on the command line, which wins
    # over ALTER SYSTEM.
    psql_super("ALTER SYSTEM SET log_statement = 'all'")
    psql_super("SELECT pg_reload_conf()")
    try:
        xq = "SELECT xact_commit + xact_rollback FROM pg_stat_database WHERE datname = 'ana'"
        wq = "SELECT wal_bytes FROM pg_stat_wal"
        t1, x1, w1 = table_writes(), int(psql_super(xq) or 0), int(float(psql_super(wq) or 0))
        t0 = time.time()
        time.sleep(seconds)
        dt = time.time() - t0
        t2, x2, w2 = table_writes(), int(psql_super(xq) or 0), int(float(psql_super(wq) or 0))
    finally:
        psql_super("ALTER SYSTEM RESET log_statement")
        psql_super("SELECT pg_reload_conf()")
    tables = []
    for name, (i, u, d) in t2.items():
        a = t1.get(name, (0, 0, 0))
        di, du, dd = i - a[0], u - a[1], d - a[2]
        if di or du or dd:
            tables.append({"table": name, "inserted": di, "updated": du, "deleted": dd})
    tables.sort(key=lambda t: -(t["inserted"] + t["updated"] + t["deleted"]))
    return ({"db_tps": round((x2 - x1 - 4) / dt, 2), "wal_kb_per_hour": round((w2 - w1) / dt * 3600 / 1024, 1)},
            {"seconds": round(dt), "tables": tables[:25], "statements": statement_census(since)})


def connector_latency(token, tag, n):
    """Spec 062 (T-062-11): one outbound connector call made by a program (the core itself as the remote side), as
    the program sees it — the connector row, the limits, the breaker, the HTTP call and the call log."""
    prog, conn = f"test.base_http_{tag}", f"t{tag}_basehttp"
    S.http("PUT", f"/api/admin/connectors/{conn}", {"kind": "http_api", "base_url": "http://localhost:8080",
                                                     "rate_per_min": 100000}, token)
    S.http("PUT", f"/api/programs/{prog}", {"source": (
        "import time\n"
        "def main(connector, n):\n"
        "    ms = []\n"
        "    for _ in range(n):\n"
        "        t0 = time.perf_counter()\n"
        "        ana.http(connector, 'GET', '/health/live')\n"
        "        ms.append((time.perf_counter() - t0) * 1000)\n"
        "    return ms\n")}, token)
    ok, ms = S.run(token, prog, {"connector": conn, "n": n})
    S.http("PUT", f"/api/admin/connectors/{conn}", {"kind": "webhook_in", "active": False}, token)
    ms = ms if ok and isinstance(ms, list) else []
    return {"calls": len(ms), "p50_ms": pct(ms, 0.5), "p95_ms": pct(ms, 0.95)}, [prog]


def execution_latency(token, tag, n):
    prog = f"test.base_echo_{tag}"
    S.http("PUT", f"/api/programs/{prog}", {"source": "def main(x=0):\n    return x\n"}, token)
    ms = []
    for i in range(n):
        t0 = time.perf_counter()
        S.run(token, prog, {"x": i})
        ms.append((time.perf_counter() - t0) * 1000)
    return {"runs": n, "p50_ms": pct(ms, 0.5), "p95_ms": pct(ms, 0.95)}, [prog]


# L-086: (name in the load mix, program, params from (data, rng), rehearsal). "tela inicial" is a route, not a program:
# it has no execution to count.
CENSUS = [
    ("buscar parceiro", "master.search", lambda d, r: {"entity": "party", "q": r.choice(d.words)}, False),
    ("abrir ficha", "master.get", lambda d, r: {"entity": "party", "key": str(r.choice(d.parties))}, False),
    ("abrir documento", "docs.view", lambda d, r: {"kind": "order", "key": str(r.choice(d.orders))}, False),
    ("relatório curto", "sales.shortages", lambda d, r: {}, False),
    ("relatório de crédito", "finance.credit_report", lambda d, r: {}, False),
    ("criar pedido", "sales.create_order",
     lambda d, r: {"customer": r.choice(d.parties), "items": [{"product": r.choice(d.items), "quantity": 1}]}, True),
    ("faturar pedido", "sales.invoice_order", lambda d, r: {"number": r.choice(d.open_orders)}, True),
]
CENSUS_RUNS = 3


def census_pass(token, d, seed, runs=CENSUS_RUNS):
    """One pass: each action `runs` times, in order, with the choices of random.Random(seed). Returns per action the
    statements and rows of the program (summed over the runs) and the runs that failed."""
    import random
    rng = random.Random(seed)
    out = {}
    for name, program, params, rehearse in CENSUS:
        e = out.setdefault(name, {"sql": 0, "rows": 0, "errors": 0, "runs": 0})
        for _ in range(runs):
            body = {"params": params(d, rng)}
            if rehearse:
                body["rehearse"] = True
            st, c = S.http("POST", f"/api/programs/{program}/run", body, token)
            usage = c.get("usage") if st == 200 and isinstance(c, dict) and "error" not in c else None
            e["runs"] += 1
            if isinstance(usage, dict):
                e["sql"] += int(usage.get("sql_count") or 0)
                e["rows"] += int(usage.get("rows_read") or 0)
            else:
                e["errors"] += 1
                with S.lock:
                    S.failures.setdefault(f"censo {program}: {st}", str(c)[:200])
    return out


def work_census(token, d, seed):
    """L-086: a warm-up pass (caches and prepared statements, not counted), then two counted passes with the same
    seed. An action whose two passes differ is unstable on this very stack: shown, never decisive."""
    census_pass(token, d, seed, runs=1)
    first, second = census_pass(token, d, seed), census_pass(token, d, seed)
    for name, e in first.items():
        e["stable"] = e == second[name] and not e["errors"]
        if not e["stable"]:
            e["second"] = second[name]
    return first


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", required=True)
    ap.add_argument("--users", type=int, default=60)
    ap.add_argument("--seconds", type=int, default=60)
    ap.add_argument("--seed", type=int, default=86, help="fixed seed of the census and of the load (L-086)")
    ap.add_argument("--json")
    a = ap.parse_args()
    s, c = S.http("POST", "/api/session", {"username": "admin", "password": S.ADMIN_PASSWORD})
    token = c["token"]
    tag = str(int(time.time()))[-7:]
    S.http("PUT", "/api/admin/quotas/admin", {"max_concurrent": 0, "runs_per_minute": 0}, token)
    created = []
    try:
        result = {"label": a.label, "date": time.strftime("%Y-%m-%d %H:%M"),
                  "head": os.environ.get("ANA_BASELINE_HEAD") or
                          subprocess.run(["git", "-C", REPO, "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip()}
        # L-043: 100 messages, not 40 — with 40 the p95 was the second-worst delivery, i.e. whether one or two of them
        # waited for a Python process to start (~100-250 ms), and it jumped between 10 and 240 ms on the same code.
        result["outbox"], p = outbox_latency(token, tag, 100); created += p
        result["execution"], p = execution_latency(token, tag, 100); created += p
        result["connector"], p = connector_latency(token, tag, 100); created += p
        d = S.Data(token)
        result["work"] = work_census(token, d, a.seed)
        acts = S.actions(d)
        step = S.step(token, acts, a.users, a.seconds, 8.0, a.seed)
        result["load"] = {"users": a.users, "actions_per_s": step["per_second"], "errors": step["errors"],
                          "worst_interactive_p95_ms": step["worst_interactive_p95_ms"],
                          # P22: a regression of the worst p95 names its action (PR #66 only said "191 ms").
                          "per_action": step["per_action"], "failures": S.failures}
        time.sleep(5)
        result["idle"] = metrics(token)
        rates, result["idle_profile"] = idle_profile(int(os.environ.get("ANA_IDLE_SECONDS", "120")))
        result["idle"].update(rates)
    finally:
        S.http("PUT", "/api/admin/quotas/admin", {"max_concurrent": None, "runs_per_minute": None}, token)
        for prog in created:
            S.http("DELETE", f"/api/programs/{prog}?purge=1", token=token)
    print(json.dumps(result, ensure_ascii=False))
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
