#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Usage simulation in GitHub Actions (spec 067, D6a). Standard library and the gh CLI only.

    simulation.py run --out report.json        starts a run on the local stack (SEED, DAYS, PER_DAY), waits, saves the report
    simulation.py issues --report report.json  prints the job summary (Markdown) and keeps one issue per finding:
                                               opens the new ones, notes the persistent ones, closes the ones gone
    simulation.py perf --out perf.json         spec 083 (RF-083-02): what the night measured — statements, executions per
                                               program, open advice, tables, targets — read once, nothing written to the data
    simulation.py perf-compare --current perf.json --history DIR --out findings.json
                                               spec 083 (RF-083-03): compares with the earlier nights (DIR/*/perf.json)
    simulation.py perf-issues --findings findings.json --current perf.json
                                               prints the summary and keeps one issue per performance finding (RF-083-04)
    simulation.py coverage --current perf.json --history DIR
                                               spec 067 (D14): prints the night's coverage — routines in the menu and routines
                                               that write, run by a persona — and what changed since the last night measured
    simulation.py gate                         spec 067 (D14): prints run=false when a scheduled night already ran (or is
                                               running) on this date in Brasília — the backup trigger never runs a second night;
                                               with PERIOD=week and WORKFLOW=simulation-week.yml, one weekly run per week
Spec 067 (T-067-13): CLOCK=1 asks the run with the simulated clock (the weekly job prepares it); SIM_LABEL and
SIM_PREFIX keep the week's issues apart from the night's (one never closes the other's findings).
Issues carry the label "uso-simulado" (or "desempenho") and the finding's fingerprint in the title:
"[uso simulado] … (abcdef0123456789)".
"""
import calendar
import datetime
import glob
import hashlib
import json
import os
import re
import statistics
import subprocess
import sys
import time
import urllib.error
import urllib.request

URL = os.environ.get("ANA_URL", "http://localhost:8080")
LABEL = "uso-simulado"
MAX_NEW = 20                                   # never a flood of issues from one bad night
CATEGORY = {"automation": "Automação", "accounts": "Contas", "usability": "Usabilidade", "robustness": "Robustez",
            "performance": "Desempenho", "access": "Acesso"}


def http(method, path, body=None, token=None):
    req = urllib.request.Request(URL + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json", **({"Authorization": "Bearer " + token} if token else {})})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, json.loads(r.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode() or "{}")


def login():
    s, answer = http("POST", "/api/session", {"username": "admin", "password": os.environ.get("ANA_ADMIN_PASSWORD", "admin")})
    return answer["token"]


def run(out):
    token = login()
    body = {"days": int(os.environ.get("DAYS") or 3), "per_day": int(os.environ.get("PER_DAY") or 12), "flows": True}
    if os.environ.get("CLOCK") == "1":
        body["clock"] = True
    if os.environ.get("SEED"):
        body["seed"] = int(os.environ["SEED"])
    s, started = http("POST", "/api/admin/simulation/run", body, token)
    if s != 200:
        sys.exit(f"a simulação não começou: {started}")
    print(f"simulação {started['id']}, semente {started['seed']}", flush=True)
    deadline = time.time() + 4.5 * 3600
    while True:
        s, rep = http("GET", f"/api/admin/simulation/runs/{started['id']}", token=token)
        if s == 401:                            # T-067-13: the simulated clock moved past the session's expiry
            token = login()
            continue
        if rep.get("status") != "running" or time.time() > deadline:
            break
        time.sleep(15)
    rep.pop("steps", None)                      # the full log stays in the instance; the report keeps the findings
    with open(out, "w", encoding="utf-8") as f:
        json.dump(rep, f, ensure_ascii=False, indent=1)
    print(f"situação: {rep.get('status')}; achados: {len(rep.get('findings', []))}")
    if rep.get("status") not in ("done",):
        sys.exit(1)


def gh(*args, input_text=None):
    r = subprocess.run(["gh", *args], capture_output=True, text=True, input=input_text)
    if r.returncode != 0:
        print(r.stderr, file=sys.stderr)
    return r.stdout


def sync_issues(label, description, prefix, findings, close_gone, run_url, keep=(), note_again=True):
    """One issue per finding (fingerprint in the title): opens the new ones (at most MAX_NEW), notes the ones seen
    again and, when close_gone, closes the open ones that did not appear — except those in `keep` (still present,
    only not a finding tonight; L-070). A finding whose issue was closed reopens that issue instead of opening a
    second one; an issue a person closed as not planned stays closed. Returns how many were opened."""
    repo = os.environ["REPO"]
    gh("label", "create", label, "--repo", repo, "--color", "B60205", "--description", description)
    listed = json.loads(gh("issue", "list", "--repo", repo, "--label", label, "--state", "all", "--limit", "1000",
                           "--json", "number,title,state,stateReason") or "[]")
    by_fp, closed, dismissed = {}, {}, set()
    for i in listed:
        m = re.search(r"\(([0-9a-f]{16})\)$", i["title"])
        if not m:
            continue
        fp = m.group(1)
        if (i.get("state") or "OPEN").upper() == "OPEN":
            by_fp[fp] = i["number"]
        elif (i.get("stateReason") or "").upper() == "NOT_PLANNED":
            dismissed.add(fp)
        else:
            closed.setdefault(fp, i["number"])
    seen, created = set(), 0
    for f in findings:
        fp = f["fingerprint"]
        seen.add(fp)
        if fp in by_fp:
            if note_again:
                gh("issue", "comment", str(by_fp[fp]), "--repo", repo, "--body", f.get("again") or f"Visto de novo em {run_url}.")
        elif fp in dismissed:
            continue
        elif fp in closed:
            gh("issue", "reopen", str(closed[fp]), "--repo", repo, "--comment", f"Voltou em {run_url}.")
        elif created < MAX_NEW:
            gh("issue", "create", "--repo", repo, "--label", label, "--title", f"[{prefix}] {f['title'][:180]} ({fp})",
               "--body-file", "-", input_text=f["body"])
            created += 1
    if close_gone:
        for fp, number in by_fp.items():
            if fp not in seen and fp not in set(keep):
                gh("issue", "close", str(number), "--repo", repo, "--comment", f"Não apareceu mais em {run_url}: resolvido.")
    return created


def issues(report):
    rep = json.load(open(report, encoding="utf-8"))
    findings = rep.get("findings", [])
    run_url = os.environ.get("RUN_URL", "")
    items = []
    for f in findings:
        steps = "\n".join(f"{n + 1}. `{s['persona']}`: `{s['program']}` `{json.dumps(s.get('params'), ensure_ascii=False)[:300]}` → "
                          f"{'ok' if s.get('ok') else s.get('code') or 'falhou'}{' (erro humano)' if s.get('mistake') else ''}"
                          for n, s in enumerate(f.get("steps") or []))
        body = (f"**{CATEGORY.get(f['category'], f['category'])}** · {f['severity']} · cenário `{f.get('scenario') or '—'}` · "
                f"persona `{f.get('persona') or '—'}`\n\nSemente **{f['seed']}** — reproduza com *Run workflow* → semente {f['seed']}.\n\n"
                f"Detalhe:\n```json\n{json.dumps(f.get('detail'), ensure_ascii=False, indent=1)[:3000]}\n```\n\n"
                + (f"Passos:\n{steps}\n\n" if steps else "") + f"Execução: {run_url}\n\n_Dados só de demonstração (repositório público)._")
        items.append({"fingerprint": f["fingerprint"], "title": f["title"], "body": body,
                      "again": f"Visto de novo em {run_url} (semente {f['seed']})."})
    created = sync_issues(os.environ.get("SIM_LABEL") or LABEL, "Achado do uso simulado (spec 067)",
                          os.environ.get("SIM_PREFIX") or "uso simulado", items, rep.get("status") == "done", run_url)
    print(f"## Uso simulado — rodada {rep.get('id')} (semente {rep.get('seed')})\n")
    st = rep.get("stats") or {}
    print(f"Situação: **{rep.get('status')}** · {st.get('steps', 0)} passos em {st.get('scenarios', 0)} cenários · "
          f"{st.get('mistakes', 0)} erros humanos simulados · {len(findings)} achado(s), {created} issue(s) nova(s)\n")
    opts = rep.get("options") or {}
    opts = json.loads(opts) if isinstance(opts, str) else opts
    print(catalog_line(st, opts.get("clock") is True) + "\n")
    goal = os.environ.get("SIM_GOAL_MIN")
    secs = seconds_between(rep.get("started_at"), rep.get("finished_at"))
    if goal and secs is not None:
        # D14: the week runs in up to 3 h (the night's 45 min are in its coverage summary).
        print(f"Duração: {round(secs / 60, 1)} min (meta: até {goal} min){' — **acima da meta**' if secs > int(goal) * 60 else ''}\n")
    for f in findings:
        print(f"- **{CATEGORY.get(f['category'], f['category'])}**: {f['title']} (`{f['fingerprint']}`)")


# Spec 067 (D12, RF-067-13): the catalog of human mistakes of simulation.scenario (KINDS there; a test keeps them equal).
# The closed period needs the simulated clock: only the weekly run makes it.
MISTAKE_KINDS = {"valor_fora_do_limite": "valor fora do limite", "campo_vazio": "campo obrigatório vazio",
                 "data_invertida": "data invertida", "cliente_bloqueado": "cliente bloqueado",
                 "documento_em_duplicidade": "documento em duplicidade", "documento_ja_faturado": "documento já faturado",
                 "permissao_que_falta": "permissão que falta", "periodo_fechado": "lançamento em período fechado"}
WEEK_ONLY = {"periodo_fechado"}


def catalog_line(stats, clock=False):
    """The kinds of the catalog the run made (how many times each), the ones it did not, and the races it ran."""
    made = stats.get("mistake_kinds") or {}
    kinds = [k for k in MISTAKE_KINDS if k not in WEEK_ONLY or clock or k in made]
    done = [f"{MISTAKE_KINDS[k]} {made[k]}" for k in kinds if made.get(k)]
    missing = [MISTAKE_KINDS[k] for k in kinds if not made.get(k)]
    return (f"Erros do catálogo: {len(done)} de {len(kinds)} feitos" + (f" ({', '.join(done)})" if done else "")
            + (f"; faltaram: {', '.join(missing)}" if missing else "") + f" · corridas no mesmo documento: {stats.get('races', 0)}")


# ---------------------------------------------------------------- spec 083: the nightly performance watch
PERF_LABEL = "desempenho"
SEVERE = ("warning", "serious", "critical")      # "média ou maior" (D3)
BIG_TABLE = 1000                                 # a sequential scan of a smaller table is not a plan change worth an issue
MIN_CALLS = 20                                   # fewer calls than this say nothing about a mean
ROWS_RISE, ROWS_FLOOR = 1.5, 100                 # rows per call +50 % and at least 100 rows more (RF-083-03)
CALLS_RISE, CALLS_FLOOR = 2.0, 5                 # calls per execution +100 % and at least 5 more (N+1)
TIME_RISE, TIME_FLOOR_MS = 1.3, 5.0              # mean time +30 %, in 2 nights in a row, and at least 5 ms (D2)
KIND = {"plan": "Plano trocado", "rows": "Linhas por chamada", "calls": "Chamadas por execução (N+1)", "time": "Tempo",
        "advice": "Dica nova"}


def num(v):
    return float(v) if v not in (None, "") else 0.0


def product_version():
    m = re.search(r'\{vsn,\s*"([^"]+)"\}', open(os.path.join(os.path.dirname(__file__), "..", "src", "ana.app.src"),
                                                  encoding="utf-8").read())
    return m.group(1) if m else None


def perf(out):
    """RF-083-02, D7, RNF-083-01: the statistics the core already keeps, written to the core's own tables (the SQL
    statistics of the last minute, the advisor's pass) and then read once. The simulated data is not touched."""
    t0 = time.time()
    s, login = http("POST", "/api/session", {"username": "admin", "password": os.environ.get("ANA_ADMIN_PASSWORD", "admin")})
    token = login["token"]
    http("POST", "/api/admin/observability/sql/flush", {}, token)
    http("POST", "/api/admin/observability/advice/run", {}, token)
    s, snap = http("GET", "/api/admin/observability/perf", token=token)
    if s != 200:
        sys.exit(f"a coleta de desempenho falhou: {snap}")
    snap["coverage"] = coverage_of(snap.get("programs") or [], os.environ.get("REPORT", "report.json"))
    snap.update(at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), sha=os.environ.get("GITHUB_SHA"),
                version=product_version(), run_url=os.environ.get("RUN_URL"), collect_seconds=round(time.time() - t0, 1))
    with open(out, "w", encoding="utf-8") as f:
        json.dump(snap, f, ensure_ascii=False, indent=1)
    print(f"coleta de desempenho: {len(snap.get('statements', []))} comandos em {snap['collect_seconds']} s")


# ---------------------------------------------------------------- spec 067 (D14): the night's coverage
def coverage_of(catalog, report_file):
    """Which routines the personas ran, against the catalog: those in the menu, those that write, and the target set
    of D14 (in the menu or writing). Also the night's duration, measured against the 45-minute goal."""
    try:
        rep = json.load(open(report_file, encoding="utf-8"))
    except (OSError, ValueError):
        return None
    ran = set((rep.get("stats") or {}).get("programs") or [])
    groups = {"menu": [p["name"] for p in catalog if p.get("in_menu")],
              "writes": [p["name"] for p in catalog if p.get("writes")],
              "target": [p["name"] for p in catalog if p.get("in_menu") or p.get("writes")]}
    out = {k: {"total": len(v), "covered": sorted(n for n in v if n in ran)} for k, v in groups.items()}
    out["target_names"] = sorted(groups["target"])
    out["ran"] = sorted(ran)
    out["seconds"] = seconds_between(rep.get("started_at"), rep.get("finished_at"))
    out["scenarios"] = (rep.get("stats") or {}).get("scenarios")
    return out


def scenario_routines():
    """The routines the scenarios run (the program of each run(...) step of simulation.scenario)."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "priv", "programs", "simulation.scenario.py")
    try:
        return set(re.findall(r'run\(\s*[^,]+,\s*"([a-z_]+\.[a-z_]+)"', open(path, encoding="utf-8").read()))
    except OSError:
        return set()


def exception_routines():
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tests", "fixtures", "simulation_exceptions.json")
    try:
        return json.load(open(path, encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def seconds_between(a, b):
    try:
        f = lambda t: calendar.timegm(time.strptime(t[:19], "%Y-%m-%dT%H:%M:%S"))
        return round(f(b) - f(a))
    except (TypeError, ValueError):
        return None


def pct(part, whole):
    return f"{100 * part / whole:.1f} %" if whole else "—"


def coverage(current_file, history_dir):
    cur = (json.load(open(current_file, encoding="utf-8")).get("coverage")) or {}
    print("\n## Cobertura da noite (spec 067, D14)\n")
    if not cur:
        print("Sem relatório da simulação: cobertura não medida.")
        return
    prev = None
    for f in sorted(glob.glob(os.path.join(history_dir, "*", "perf.json")), key=os.path.getmtime, reverse=True):
        try:
            night = json.load(open(f, encoding="utf-8"))
        except ValueError:
            continue
        if night.get("coverage"):
            prev = night
            break
    print("| Rotinas | Cobertas | Total | Cobertura | Noite anterior |\n|---|---:|---:|---:|---:|")
    for key, label in (("target", "do menu ou que gravam (meta: 100 %)"), ("menu", "do menu"), ("writes", "que gravam")):
        c, t = len(cur[key]["covered"]), cur[key]["total"]
        before = prev["coverage"].get(key) if prev else None
        print(f"| {label} | {c} | {t} | {pct(c, t)} | "
              f"{pct(len(before['covered']), before['total']) if before else '—'} |")
    # T-067-09 (D9): the routines in a scenario or in the exceptions file with a reason — the guard of the battery
    # keeps this at 100 %; what is still only an exception is the work left for the next tasks.
    named, exceptions = scenario_routines(), exception_routines()
    target = set(cur.get("target_names") or [])
    if target:
        print(f"\nConferidas (num cenário ou numa exceção com motivo): "
              f"{len(target & (named | set(exceptions)))} de {len(target)}; só exceção: {len(target & set(exceptions))}.")
    secs = cur.get("seconds")
    print(f"\n{cur.get('scenarios') or 0} cenários; {len(cur['ran'])} rotinas distintas executadas pelas personas; "
          f"simulação em {round(secs / 60, 1) if secs is not None else '—'} min (meta da noite: até 45 min).")
    if prev:
        was, now = set(prev["coverage"]["target"]["covered"]), set(cur["target"]["covered"])
        lost, gained = sorted(was - now), sorted(now - was)
        if gained:
            print(f"\nNovas na cobertura ({len(gained)}): " + ", ".join(f"`{n}`" for n in gained[:40]))
        if lost:
            print(f"\n**Saíram da cobertura** ({len(lost)}): " + ", ".join(f"`{n}`" for n in lost[:40]))
        if len(now) < len(was):
            # D14: the coverage of a night never falls below the previous one.
            print(f"\n**A cobertura caiu**: {len(was)} → {len(now)} rotinas (meta D14: nunca abaixo da noite anterior).")
            sys.exit(1)


def brasilia_date(epoch):
    return time.strftime("%Y-%m-%d", time.gmtime(epoch - 3 * 3600))


def brasilia_week(epoch):
    """The ISO week (year and number) of the date in Brasília: the weekly run's period (T-067-13)."""
    y, w, _ = datetime.date.fromisoformat(brasilia_date(epoch)).isocalendar()
    return f"{y}-W{w:02d}"


def gate():
    """One scheduled night per date in Brasília (D14) — or, with PERIOD=week, one weekly run per week (T-067-13).
    Both the main and the backup trigger start; the earlier of the period runs (a later one stands down while it is
    queued, running or finished with a result); a cancelled earlier one does not count, so the backup then runs."""
    if os.environ.get("EVENT") != "schedule":
        print("run=true")
        return
    me = int(os.environ["GITHUB_RUN_ID"])
    period = brasilia_week if os.environ.get("PERIOD") == "week" else brasilia_date
    today = period(time.time())
    out = gh("run", "list", "-R", os.environ["REPO"], "--workflow", os.environ.get("WORKFLOW") or "simulation.yml",
             "--event", "schedule", "--limit", "10", "--json", "databaseId,createdAt,status,conclusion")
    for r in json.loads(out or "[]"):
        created = period(calendar.timegm(time.strptime(r["createdAt"][:19], "%Y-%m-%dT%H:%M:%S")))
        if r["databaseId"] < me and created == today and \
                (r["status"] != "completed" or r["conclusion"] in ("success", "failure")):
            print(f"run=false")
            print(f"a noite de {today} já rodou na execução {r['databaseId']}", file=sys.stderr)
            return
    print("run=true")


def fingerprint(*parts):
    return hashlib.sha1("|".join(parts).encode()).hexdigest()[:16]


def runs_by_program(night):
    return {e["program"]: num(e["runs"]) for e in night.get("executions") or []}


def compare(current, history):
    """RF-083-03 and D2: the stable signals first (plan changed, rows per call, calls per execution, new advice);
    the clock only when it got worse in 2 nights in a row and the code changed (CA-083-04). `history` holds the earlier
    nights, oldest first: the last 7 and the last night of the previous version of the product."""
    history = sorted([h for h in history if h.get("at") and h.get("at") < current.get("at", "~")], key=lambda h: h["at"])
    if not history:
        return []
    older = [h for h in history if h.get("version") != current.get("version")]
    baseline = history[-7:] + ([older[-1]] if older and older[-1] not in history[-7:] else [])
    baseline.sort(key=lambda h: h["at"])
    previous = history[-1]
    stmts = {n: {st["hash"]: st for st in night.get("statements") or []} for n, night in enumerate(baseline)}
    runs = [runs_by_program(night) for night in baseline]
    runs_now = runs_by_program(current)
    prev_stmts = {st["hash"]: st for st in previous.get("statements") or []}
    findings = []

    def finding(kind, key, severity, title, evidence, todo):
        findings.append({"kind": kind, "fingerprint": fingerprint(kind, key), "severity": severity, "title": title,
                         "evidence": evidence, "todo": todo})

    for st in current.get("statements") or []:
        h, calls = st["hash"], num(st["calls"])
        past = [stmts[n][h] for n in range(len(baseline)) if h in stmts[n]]
        if not past:
            continue                                         # a new statement: the advisor's rules speak for it
        progs = st.get("programs") or []
        ev = {"sql": st["sql"], "programs": progs, "hash": h}
        # 1. plan changed: a sequential scan of a large table that the last night with this statement did not do
        last = past[-1]
        before = {s["table"] for s in last.get("seq_scans") or []}
        new_scans = [s for s in st.get("seq_scans") or [] if s["table"] not in before and num(s.get("table_rows")) >= BIG_TABLE]
        if new_scans:
            finding("plan", h, "serious", f"Plano trocado: varredura completa de {', '.join(s['table'] for s in new_scans)}",
                    {**ev, "plan_before": last.get("seq_scans") or [], "plan_after": st.get("seq_scans") or []},
                    "Veja o plano em Administração → Desempenho do SQL; em geral falta índice para o filtro, ou a estatística "
                    "da tabela ficou velha (ANALYZE).")
        if calls < MIN_CALLS:
            continue
        # 2. rows per call
        base_rpc = statistics.median([num(p["rows_per_call"]) for p in past])
        rpc = num(st["rows_per_call"])
        if rpc > base_rpc * ROWS_RISE and rpc - base_rpc >= ROWS_FLOOR:
            finding("rows", h, "warning", f"Linhas por chamada subiram de {base_rpc:g} para {rpc:g}",
                    {**ev, "rows_per_call_before": base_rpc, "rows_per_call_after": rpc},
                    "Um filtro deixou de restringir, ou o comando passou a ler a tabela inteira: confira o WHERE e o índice.")
        # 3. calls per execution (N+1): only when one program issues the statement
        if len(progs) == 1 and runs_now.get(progs[0]):
            p = progs[0]
            per = [num(past_st["calls"]) / r[p] for past_st, r in
                   ((stmts[n][h], runs[n]) for n in range(len(baseline)) if h in stmts[n]) if r.get(p)]
            if per:
                base_cpe, cpe = statistics.median(per), calls / runs_now[p]
                if cpe > base_cpe * CALLS_RISE and cpe - base_cpe >= CALLS_FLOOR:
                    finding("calls", h, "warning", f"Chamadas por execução de {p} subiram de {base_cpe:.1f} para {cpe:.1f}",
                            {**ev, "calls_per_run_before": round(base_cpe, 2), "calls_per_run_after": round(cpe, 2)},
                            "Um laço passou a fazer uma consulta por item (N+1): leia tudo de uma vez com ANY($1) ou um JOIN.")
        # 4. time: 2 nights in a row over the earlier nights, and the code changed
        mean, p = num(st["mean_ms"]), prev_stmts.get(h)
        earlier = [num(x["mean_ms"]) for x in past[:-1]] if p is not None else [num(x["mean_ms"]) for x in past]
        if p is not None and earlier and num(p["calls"]) >= MIN_CALLS:
            ref = statistics.median(earlier)
            changed = any(n.get("sha") != current.get("sha") for n in baseline[:-1])
            if (changed and mean >= TIME_FLOOR_MS and mean > ref * TIME_RISE and num(p["mean_ms"]) > ref * TIME_RISE):
                finding("time", h, "warning", f"Tempo médio subiu de {ref:.1f} ms para {mean:.1f} ms (2 noites seguidas)",
                        {**ev, "mean_ms_before": ref, "mean_ms_previous_night": num(p["mean_ms"]), "mean_ms_after": mean},
                        "Compare o que mudou entre as versões (link das execuções) e o plano do comando.")
    # 5. new advice of medium severity or more — performance advice only (L-044): the same table holds the daily
    #    checks of security, integrity and data quality (spec 033), which the longer simulated nights now trigger;
    #    they are no worsening of performance. A night without the category (before L-044) is read as it was.
    #    "New" is against every night of the baseline, not only the last one (L-070): an advice shows up only on the
    #    nights whose drawn scenarios run its program, so one absent night made the same advice "new" again.
    had = {(a["rule"], a["target"]) for night in baseline for a in severe_advice(night)}
    for a in severe_advice(current):
        if (a["rule"], a["target"]) not in had:
            finding("advice", f"{a['rule']}:{a['target']}", a["severity"], f"Dica nova: {a['title']}", a,
                    "Veja a dica em Administração → Dicas; ela traz a sugestão.")
    return findings


def severe_advice(night):
    return [a for a in night.get("advice") or [] if a.get("category", "performance") == "performance"
            and a.get("severity") in SEVERE]


ADVICE_NIGHTS = 7                                # an advice issue closes after this many nights without the advice


def advice_keep(current, history):
    """L-070: the advice issues that stay open although not a finding tonight — the advice is there tonight or was in
    one of the last ADVICE_NIGHTS - 1 nights (absent only because no drawn scenario ran its program)."""
    recent = sorted([h for h in history if h.get("at") and h.get("at") < current.get("at", "~")],
                    key=lambda h: h["at"])[-(ADVICE_NIGHTS - 1):]
    return sorted({fingerprint("advice", f"{a['rule']}:{a['target']}") for n in recent + [current] for a in severe_advice(n)})


def perf_compare(current_file, history_dir, out):
    current = json.load(open(current_file, encoding="utf-8"))
    history = []
    for f in glob.glob(os.path.join(history_dir, "**", "perf.json"), recursive=True):
        try:
            history.append(json.load(open(f, encoding="utf-8")))
        except (OSError, ValueError):
            print(f"ignorado (ilegível): {f}", file=sys.stderr)
    found = compare(current, history)
    with open(out, "w", encoding="utf-8") as f:
        json.dump({"nights": len(history), "findings": found, "keep": advice_keep(current, history)}, f,
                  ensure_ascii=False, indent=1)
    print(f"comparação com {len(history)} noite(s): {len(found)} achado(s)")


def perf_body(f, current, run_url):
    ev = f["evidence"]
    head = f"**{KIND[f['kind']]}** · {f['severity']} · versão {current.get('version')} · commit `{(current.get('sha') or '')[:12]}`\n\n"
    sql = f"Comando:\n```sql\n{ev['sql']}\n```\nProgramas: {', '.join('`' + p + '`' for p in ev.get('programs') or []) or '—'}\n\n" \
        if "sql" in ev else ""
    rest = {k: v for k, v in ev.items() if k not in ("sql", "programs")}
    return (head + sql + f"Evidência (antes → depois):\n```json\n{json.dumps(rest, ensure_ascii=False, indent=1)[:3000]}\n```\n\n"
            f"O que fazer: {f['todo']}\n\nExecução: {run_url}\n\n"
            "_Vigia de desempenho (spec 083) sobre o uso simulado com dados de demonstração (repositório público). "
            "Entra na fila de trabalho como qualquer outro item (RF-083-06)._")


def perf_issues(findings_file, current_file):
    data = json.load(open(findings_file, encoding="utf-8"))
    current = json.load(open(current_file, encoding="utf-8"))
    run_url = os.environ.get("RUN_URL", "")
    found = [f for f in data["findings"] if f["severity"] in SEVERE]
    items = [{"fingerprint": f["fingerprint"], "title": f["title"], "body": perf_body(f, current, run_url)} for f in found]
    # With no earlier night there is nothing to compare: the open issues stay as they are.
    created = sync_issues(PERF_LABEL, "Piora de desempenho vista pela vigia noturna (spec 083)", "desempenho", items,
                          data["nights"] > 0, run_url, keep=data.get("keep") or ())
    print(f"\n## Desempenho — {len(current.get('statements') or [])} comandos, comparados com {data['nights']} noite(s)\n")
    secs = current.get("collect_seconds", 0)
    print(f"Coleta em {secs} s{' — **acima de 30 s (RNF-083-01)**' if secs > 30 else ''} · {len(found)} achado(s), "
          f"{created} issue(s) nova(s)\n")
    for f in found:
        print(f"- **{KIND[f['kind']]}**: {f['title']} (`{f['fingerprint']}`)")
    ops = (current.get("budget") or {}).get("operations") or {}
    execs = {e["program"]: e for e in current.get("executions") or []}
    if ops:
        print("\n| Operação crítica | Programa | Execuções | p50 (ms) | p95 (ms) | Meta (ms) |\n|---|---|---:|---:|---:|---:|")
        for op in ops.values():
            e = execs.get(op["program"]) or {}
            print(f"| {op['label']} | `{op['program']}` | {e.get('runs', 0)} | {e.get('p50_ms') or '—'} | "
                  f"{e.get('p95_ms') or '—'} | {op['max_ms']} |")
    top = sorted(current.get("statements") or [], key=lambda st: -num(st["total_ms"]))[:10]
    if top:
        print("\n| Comando (mais tempo total) | Chamadas | Médio (ms) | Linhas/chamada |\n|---|---:|---:|---:|")
        for st in top:
            print(f"| `{st['sql'][:80].replace('|', '/')}` | {st['calls']} | {st['mean_ms']} | {st['rows_per_call']} |")

if __name__ == "__main__":
    if len(sys.argv) >= 2 and sys.argv[1] == "run":
        run(sys.argv[sys.argv.index("--out") + 1])
    elif len(sys.argv) >= 2 and sys.argv[1] == "issues":
        issues(sys.argv[sys.argv.index("--report") + 1])
    elif len(sys.argv) >= 2 and sys.argv[1] == "perf":
        perf(sys.argv[sys.argv.index("--out") + 1])
    elif len(sys.argv) >= 2 and sys.argv[1] == "perf-compare":
        perf_compare(sys.argv[sys.argv.index("--current") + 1], sys.argv[sys.argv.index("--history") + 1],
                     sys.argv[sys.argv.index("--out") + 1])
    elif len(sys.argv) >= 2 and sys.argv[1] == "coverage":
        coverage(sys.argv[sys.argv.index("--current") + 1], sys.argv[sys.argv.index("--history") + 1])
    elif len(sys.argv) >= 2 and sys.argv[1] == "gate":
        gate()
    elif len(sys.argv) >= 2 and sys.argv[1] == "perf-issues":
        perf_issues(sys.argv[sys.argv.index("--findings") + 1], sys.argv[sys.argv.index("--current") + 1])
    else:
        print(__doc__)
        sys.exit(2)
