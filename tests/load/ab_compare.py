# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Compares two core baselines (spec 062, D9, CA-062-05): prints the table — also to the GitHub step summary.

L-086, two kinds of number:
  exact     the work census (SQL statements and rows read per action, fixed choices, two agreeing passes on each side):
            any increase is a regression — unless tests/load/work_accepted.json accepts it with a reason. Exit 1.
  measured  times, rates and memory on a shared runner: a regression is a change large both in proportion and in
            absolute terms, and it only fails when a second round confirms it (--confirm). Exit 2 means "measured
            regression not confirmed yet": ab_baseline.sh measures both sides again and calls this with --confirm.

    python3 tests/load/ab_compare.py antes.json depois.json [--confirm antes2.json depois2.json]
"""
import json
import os
import sys

ACCEPTED = os.path.join(os.path.dirname(os.path.abspath(__file__)), "work_accepted.json")

# (section, field, label, lower is better, tolerance %, absolute floor)
METRICS = [
    ("outbox", "p50_ms", "fila de integração p50 (ms)", True, 50, 20),
    # L-043: the p95 of the queue holds the deliveries that waited for a Python process to start (100-250 ms each,
    # counted apart in "execuções sem Python pronto"); only a rise beyond that is the queue itself. The p50 stays sharp.
    ("outbox", "p95_ms", "fila de integração p95 (ms)", True, 50, 250),
    ("execution", "p50_ms", "execução p50 (ms)", True, 50, 10),
    ("execution", "p95_ms", "execução p95 (ms)", True, 50, 30),
    ("connector", "p50_ms", "chamada de conector p50 (ms)", True, 50, 5),
    ("connector", "p95_ms", "chamada de conector p95 (ms)", True, 50, 15),
    ("load", "actions_per_s", "carga: ações/s", False, 20, 1),
    ("load", "worst_interactive_p95_ms", "carga: pior p95 interativo (ms)", True, 50, 50),
    # Errors of the load mix: only a large rise counts here; an action that always fails fails apart (unmeasured).
    ("load", "errors", "carga: erros", True, 50, 20),
    ("idle", "beam_memory_mb", "memória do BEAM ociosa (MB)", True, 30, 20),
    ("idle", "beam_processes", "processos do BEAM ociosos", True, 50, 100),
    ("idle", "db_tps", "banco ocioso: transações/s", True, 30, 1),
    # Spec 063 (T-063-06): WAL with nobody using the system; the budget's idle figure is ~224 KB/h.
    ("idle", "wal_kb_per_hour", "banco ocioso: WAL (KB/h)", True, 50, 100),
    # Shown, not judged: the prewarmed Python processes (memory outside the BEAM) and the runs that waited for one.
    ("idle", "python_target", "Python pré-aquecidos (alvo)", True, 10**9, 10**9),
    ("idle", "python_empty_checkouts", "execuções sem Python pronto", True, 10**9, 10**9),
]


def unmeasured(after):
    """L-033: an action of the load mix that failed every time was not measured at all — its p95 is no number."""
    per = (after.get("load") or {}).get("per_action") or {}
    return [f"carga: {n} não foi medida (falhou {v['errors']} de {v['n']})" for n, v in sorted(per.items())
            if v.get("n") and v.get("errors") == v.get("n")]


def compare(before, after):
    rows, bad = [], []
    for sec, field, label, lower, tol, floor in METRICS:
        b, a = (before.get(sec) or {}).get(field), (after.get(sec) or {}).get(field)
        if b is None or a is None:
            rows.append((label, b, a, "—", ""))
            continue
        worse = (a - b) if lower else (b - a)
        pct = (worse / b * 100) if b else (100.0 if worse > 0 else 0.0)
        regression = worse > floor and pct > tol
        delta = f"{(a - b) / b * 100:+.0f}%" if b else ("=" if a == b else f"{a - b:+}")
        rows.append((label, b, a, delta, "regressão" if regression else ""))
        if regression:
            bad.append(label)
    return rows, bad


def table(rows, before, after):
    out = [f"| medida | antes ({before.get('head', '?')}) | depois ({after.get('head', '?')}) | diferença | |",
           "|---|---:|---:|---:|---|"]
    out += [f"| {r[0]} | {r[1]} | {r[2]} | {r[3]} | {r[4]} |" for r in rows]
    return "\n".join(out)


def profile(before, after):
    """Spec 063 (T-063-06): the tables written and the statements run with the system idle, side by side."""
    pb, pa = before.get("idle_profile") or {}, after.get("idle_profile") or {}
    if not pb and not pa:
        return ""
    out = [f"\n#### Ocioso: tabelas gravadas (linhas em {pa.get('seconds') or pb.get('seconds')} s; antes → depois)\n",
           "| tabela | inseridas | alteradas | apagadas |", "|---|---:|---:|---:|"]
    tb = {t["table"]: t for t in pb.get("tables", [])}
    ta = {t["table"]: t for t in pa.get("tables", [])}
    zero = {"inserted": 0, "updated": 0, "deleted": 0}
    for name in sorted(set(tb) | set(ta), key=lambda n: -sum((ta.get(n) or tb.get(n) or zero)[k] for k in zero)):
        b, a = tb.get(name, zero), ta.get(name, zero)
        out.append(f"| {name} | " + " | ".join(f"{b[k]} → {a[k]}" for k in ("inserted", "updated", "deleted")) + " |")
    sb = {s["statement"]: s["count"] for s in pb.get("statements", [])}
    sa = {s["statement"]: s["count"] for s in pa.get("statements", [])}
    out += ["\n#### Ocioso: comandos no banco (antes → depois)\n", "| comando | vezes |", "|---|---:|"]
    for st in sorted(set(sb) | set(sa), key=lambda k: -max(sa.get(k, 0), sb.get(k, 0)))[:60]:
        out.append(f"| `{st.replace('|', '¦')}` | {sb.get(st, 0)} → {sa.get(st, 0)} |")
    return "\n".join(out) + "\n"


def per_action(before, after):
    """The load mix action by action (p95 and errors, before → after): which action a load regression is."""
    pb = (before.get("load") or {}).get("per_action") or {}
    pa = (after.get("load") or {}).get("per_action") or {}
    if not pb and not pa:
        return ""
    out = ["\n#### Carga por ação (antes → depois)\n", "| ação | interativa | p50 (ms) | p95 (ms) | erros | vezes |",
           "|---|---|---:|---:|---:|---:|"]
    for name in sorted(set(pb) | set(pa), key=lambda n: -((pa.get(n) or {}).get("p95") or 0)):
        b, a = pb.get(name) or {}, pa.get(name) or {}
        inter = "sim" if (a or b).get("interactive") else "não"
        out.append(f"| {name} | {inter} | " + " | ".join(f"{b.get(k, '—')} → {a.get(k, '—')}" for k in ("p50", "p95", "errors", "n")) + " |")
    fails = (after.get("load") or {}).get("failures") or {}
    if fails:
        out += ["\nPrimeira falha de cada tipo (depois):\n"] + [f"- `{k}`: {v}" for k, v in sorted(fails.items())]
    return "\n".join(out) + "\n"


def accepted_work():
    try:
        with open(ACCEPTED, encoding="utf-8") as f:
            return json.load(f).get("actions") or {}
    except FileNotFoundError:
        return {}


def work(before, after, accepted=None):
    """L-086: the census, action by action. Returns (table text, exact regressions, notes)."""
    wb, wa = before.get("work") or {}, after.get("work") or {}
    if not wb and not wa:
        return "", [], []
    accepted = accepted_work() if accepted is None else accepted
    out = ["\n#### Trabalho por ação — contado, não cronometrado (antes → depois)\n",
           "| ação | comandos SQL | linhas lidas | | |", "|---|---:|---:|---|---|"]
    bad, notes = [], []
    for name in sorted(set(wb) | set(wa)):
        b, a = wb.get(name) or {}, wa.get(name) or {}
        verdict, why = "", ""
        if not a:
            verdict = "não medida"
            bad.append(f"trabalho: {name} não foi medida")
        elif a.get("errors"):
            verdict = "falhou"
            if not b.get("errors"):
                bad.append(f"trabalho: {name} falhou {a['errors']} de {a.get('runs')} vezes")
        elif not b:
            verdict = "nova"
        elif not (a.get("stable") and b.get("stable")):
            verdict = "instável"
            notes.append(f"{name}: duas passadas no mesmo lado deram números diferentes — não decide; procurar a causa")
        else:
            worse = [k for k in ("sql", "rows") if a[k] > b[k]]
            if worse:
                acc = accepted.get(name) or {}
                if all(a[k] <= acc.get(k, -1) for k in ("sql", "rows")):
                    verdict, why = "aceita", acc.get("reason", "")
                else:
                    verdict = "regressão"
                    bad.append(f"trabalho: {name} ({', '.join({'sql': 'comandos SQL', 'rows': 'linhas lidas'}[k] for k in worse)})")
            elif a["sql"] < b["sql"] or a["rows"] < b["rows"]:
                verdict = "melhorou"
        out.append(f"| {name} | {b.get('sql', '—')} → {a.get('sql', '—')} | {b.get('rows', '—')} → {a.get('rows', '—')} "
                   f"| {verdict} | {why} |")
    # An acceptance the base already carries is no longer needed.
    for name, acc in sorted(accepted.items()):
        b = wb.get(name) or {}
        if b and all(b.get(k, 0) >= acc.get(k, 0) for k in ("sql", "rows")):
            notes.append(f"{name}: a aceitação de tests/load/work_accepted.json já está na base e pode sair")
    return "\n".join(out) + "\n", bad, notes


def report(before, after, title):
    rows, measured = compare(before, after)
    text_work, exact, notes = work(before, after)
    exact += unmeasured(after)
    text = (f"### {title}\n\n" + table(rows, before, after) + "\n" + text_work + per_action(before, after)
            + profile(before, after))
    if notes:
        text += "\n" + "\n".join(f"- {n}" for n in notes) + "\n"
    return text, exact, measured


def main():
    args = sys.argv[1:]
    confirm = None
    if "--confirm" in args:
        i = args.index("--confirm")
        confirm, args = args[i + 1:i + 3], args[:i]
    before, after = (json.load(open(p, encoding="utf-8")) for p in args[:2])
    text, exact, measured = report(before, after, "Núcleo: antes × depois (mesma máquina)")
    verdict, code = "", 0
    if exact:
        verdict, code = "**Regressão (exata):** " + ", ".join(exact), 1
    elif measured and confirm:
        b2, a2 = (json.load(open(p, encoding="utf-8")) for p in confirm)
        text2, exact2, measured2 = report(b2, a2, "Segunda rodada (confirmação do que foi medido)")
        text += "\n" + text2
        same = [m for m in measured if m in measured2]
        if same:
            verdict, code = "**Regressão confirmada nas duas rodadas:** " + ", ".join(same), 1
        else:
            verdict = ("Sem regressão: " + ", ".join(measured) + " não se repetiu na segunda rodada (variação da máquina; "
                       "L-009, L-086).")
    elif measured:
        verdict, code = "Medida pior, a confirmar numa segunda rodada: " + ", ".join(measured), 2
    else:
        verdict = "Sem regressão."
    print(text)
    print(verdict)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary and code != 2:                          # exit 2: the confirming call writes both rounds
        with open(summary, "a", encoding="utf-8") as f:
            f.write(text + "\n" + verdict + "\n")
    if code:
        print(("regressão: " if code == 1 else "a confirmar: ") + ", ".join(exact or measured), file=sys.stderr)
    sys.exit(code)


if __name__ == "__main__":
    main()
