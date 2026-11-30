# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Compares two core baselines (spec 062, D9, CA-062-05): prints the table — also to the GitHub step summary — and
exits 1 on a clear regression. Shared runners are noisy, so a regression is a change that is large both in
proportion and in absolute terms; anything smaller is shown, not failed.

    python3 tests/load/ab_compare.py antes.json depois.json
"""
import json
import os
import sys

# (section, field, label, lower is better, tolerance %, absolute floor)
METRICS = [
    ("outbox", "p50_ms", "fila de integração p50 (ms)", True, 50, 20),
    ("outbox", "p95_ms", "fila de integração p95 (ms)", True, 50, 30),
    ("execution", "p50_ms", "execução p50 (ms)", True, 50, 10),
    ("execution", "p95_ms", "execução p95 (ms)", True, 50, 30),
    ("connector", "p50_ms", "chamada de conector p50 (ms)", True, 50, 5),
    ("connector", "p95_ms", "chamada de conector p95 (ms)", True, 50, 15),
    ("load", "actions_per_s", "carga: ações/s", False, 20, 1),
    ("load", "worst_interactive_p95_ms", "carga: pior p95 interativo (ms)", True, 50, 50),
    # The load mix has business refusals of its own on both sides (stock, limits): only a large rise counts.
    ("load", "errors", "carga: erros", True, 50, 20),
    ("idle", "beam_memory_mb", "memória do BEAM ociosa (MB)", True, 30, 20),
    ("idle", "beam_processes", "processos do BEAM ociosos", True, 50, 100),
    ("idle", "db_tps", "banco ocioso: transações/s", True, 30, 1),
    # Shown, not judged: the prewarmed Python processes (memory outside the BEAM) and the runs that waited for one.
    ("idle", "python_target", "Python pré-aquecidos (alvo)", True, 10**9, 10**9),
    ("idle", "python_empty_checkouts", "execuções sem Python pronto", True, 10**9, 10**9),
]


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


def main():
    before, after = (json.load(open(p, encoding="utf-8")) for p in sys.argv[1:3])
    rows, bad = compare(before, after)
    text = "### Núcleo: antes × depois (mesma máquina)\n\n" + table(rows, before, after) + "\n"
    print(text)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as f:
            f.write(text + ("\n**Regressão:** " + ", ".join(bad) + "\n" if bad else "\nSem regressão.\n"))
    if bad:
        print("regressão: " + ", ".join(bad), file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
