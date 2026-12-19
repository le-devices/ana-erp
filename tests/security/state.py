# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The findings between rounds (spec 084, T-084-11, T-084-12; RF-084-09, RF-084-10, D6, D7).

The repository is public, so the state lives in one public issue that only shows opaque codes (report.py: an HMAC
with the secret SECURITY_STATE_SALT, set by the product owner), the severity, when each finding was first seen and
its deadline. What a code names is only in the encrypted detail of the rounds. The owner chose this over private
security advisories on 19/12/2026 (an advisory needs a personal token; the issue works with the workflow's own).

Each weekly round:
- a new code opens with today's date; one still there keeps its first date, and its deadline counts from it (D6);
- a code missing from a layer that ran complete (every bait found, no test broken) is closed as fixed;
- a fixed code must leave a permanent attack case and a lesson (D7, CA-084-08): tests/security/fixed.json maps the
  code to both, and until then the issue lists it as "corrigido, falta o caso";
- a code in fixed.json that shows up again is flagged as back.
Only an issue opened by the workflow's own account is read: anyone can open an issue in a public repository.

    python3 tests/security/state.py update security-out    → the weekly round (GH_TOKEN, GITHUB_REPOSITORY)
    python3 tests/security/state.py show                    → the queue (scripts/pending-work.prompt.md): exit 1
                                                               when a critical or high finding is open, a deadline
                                                               passed or a fix still lacks its case
"""

import datetime
import glob
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
FIXED = os.path.join(HERE, "fixed.json")
TITLE = "Teste de intrusão — achados abertos"
BOT = "github-actions[bot]"
DAYS = {"critical": 7, "high": 30, "medium": 90}                     # D6; low: the ordinary queue
NAMES = {"critical": "crítica", "high": "alta", "medium": "média", "low": "baixa"}
ORDER = ("critical", "high", "medium", "low")
_STATE = re.compile(r"<!-- estado (\{.*\}) -->", re.S)


def deadline(item):
    days = DAYS.get(item["severity"])
    if not days:
        return None
    return (datetime.date.fromisoformat(item["first_seen"]) + datetime.timedelta(days=days)).isoformat()


def overdue(item, today):
    d = deadline(item)
    return d is not None and d < today


def merge(state, runs, today, fixed):
    """The new state from the last one, this round's codes files and the fixes on record (fixed.json)."""
    open_, closed = dict(state.get("open", {})), dict(state.get("fixed", {}))
    seen = {}
    for run in runs:
        for f in run["findings"]:
            seen[f["code"]] = {"severity": f["severity"], "layer": run["layer"]}
    for c, f in seen.items():
        item = open_.get(c) or {"first_seen": today}
        item.update(severity=f["severity"], layer=f["layer"], last_seen=today)
        if c in fixed or c in closed:
            item["back"] = True
        open_[c] = item
        closed.pop(c, None)
    complete = {r["layer"] for r in runs if r.get("complete")}
    for c in [c for c, i in open_.items() if c not in seen and i["layer"] in complete]:
        item = open_.pop(c)
        item.pop("back", None)
        item["closed"] = today
        closed[c] = item
    for c in [c for c in closed if c in fixed]:          # the case and the lesson are recorded: nothing left to do
        closed.pop(c)
    return {"open": open_, "fixed": closed}


def summary(state, today, runs=None):
    lines = ["### Achados entre rodadas (D6, D7)", ""]
    if runs is not None:
        partial = sorted(r["layer"] for r in runs if not r.get("complete"))
        if partial:
            lines += [f"Camada que não rodou completa (nenhum achado dela foi fechado): {', '.join(partial)}.", ""]
    open_ = state.get("open", {})
    counts = {s: sum(1 for i in open_.values() if i["severity"] == s) for s in ORDER}
    lines += ["Abertos: " + ", ".join(f"{NAMES[s]} {counts[s]}" for s in ORDER) + "."]
    late = sorted((c, i) for c, i in open_.items() if overdue(i, today))
    if late:
        lines += ["", "**Prazo vencido:**", "", "| Código | Severidade | Prazo |", "|---|---|---|"]
        lines += [f"| `{c}` | {NAMES[i['severity']]} | {deadline(i)} |" for c, i in late]
    back = sorted(c for c, i in open_.items() if i.get("back"))
    if back:
        lines += ["", "**Voltaram depois de corrigidos:** " + ", ".join(f"`{c}`" for c in back)]
    waiting = sorted(state.get("fixed", {}))
    if waiting:
        lines += ["", "**Corrigidos sem o caso permanente (D7, `tests/security/fixed.json`):** "
                  + ", ".join(f"`{c}`" for c in waiting)]
    return "\n".join(lines) + "\n"


def body(state, today):
    open_ = state.get("open", {})
    lines = ["Estado dos achados do teste de intrusão semanal (spec 084). O repositório é público: aqui só aparecem "
             "códigos opacos, a severidade e as datas. O que cada código nomeia está só no detalhe cifrado das "
             "rodadas. Esta issue é atualizada pelo workflow; não edite.", "",
             f"Atualizada em {today}.", ""]
    if open_:
        lines += ["| Código | Severidade | Visto desde | Prazo | Situação |", "|---|---|---|---|---|"]
        for c, i in sorted(open_.items(), key=lambda x: (ORDER.index(x[1]["severity"]), x[1]["first_seen"], x[0])):
            sit = "prazo vencido" if overdue(i, today) else "aberto"
            if i.get("back"):
                sit += ", voltou"
            lines.append(f"| `{c}` | {NAMES[i['severity']]} | {i['first_seen']} | {deadline(i) or 'fila comum'} | {sit} |")
    else:
        lines.append("Nenhum achado aberto.")
    if state.get("fixed"):
        lines += ["", "Corrigidos que ainda pedem o caso de ataque permanente e a lição (D7): "
                  + ", ".join(f"`{c}` ({i['closed']})" for c, i in sorted(state["fixed"].items()))]
    lines += ["", "<!-- estado " + json.dumps(state, sort_keys=True) + " -->"]
    return "\n".join(lines) + "\n"


def parse(text):
    m = _STATE.search(text or "")
    return json.loads(m.group(1)) if m else {"open": {}, "fixed": {}}


def load_fixed(path=FIXED):
    with open(path, encoding="utf-8") as f:
        return json.load(f)["codes"]


def load_runs(out):
    runs = []
    for p in sorted(glob.glob(os.path.join(out, "*.codes.json"))):
        with open(p, encoding="utf-8") as f:
            runs.append(json.load(f))
    return runs


# ---------------------------------------------------------------- GitHub (gh carries its own credentials)

def gh(*args, data=None):
    r = subprocess.run(["gh", "api", *args] + (["--input", "-"] if data is not None else []),
                       input=json.dumps(data) if data is not None else None, capture_output=True, text=True, check=True)
    return json.loads(r.stdout) if r.stdout.strip() else None


def find_issue(repo):
    page = 1
    while True:
        items = gh(f"repos/{repo}/issues?state=all&per_page=100&page={page}&creator={BOT}")
        for i in items or []:
            if i.get("title") == TITLE and "pull_request" not in i and (i.get("user") or {}).get("login") == BOT:
                return i
        if not items or len(items) < 100:
            return None
        page += 1


def update(out):
    today = datetime.date.today().isoformat()
    runs = load_runs(out)
    if not runs:
        text = ("### Achados entre rodadas (D6, D7)\n\nEstado entre rodadas desligado: falta o segredo "
                "SECURITY_STATE_SALT (o dono do produto cria; veja SECURITY.md).\n")
        status = 0
    else:
        repo = os.environ["GITHUB_REPOSITORY"]
        issue = find_issue(repo)
        state = merge(parse(issue["body"]) if issue else {}, runs, today, load_fixed())
        if issue:
            gh(f"repos/{repo}/issues/{issue['number']}", "-X", "PATCH", data={"body": body(state, today), "state": "open"})
        else:
            gh(f"repos/{repo}/issues", "-X", "POST", data={"title": TITLE, "body": body(state, today)})
        text = summary(state, today, runs)
        status = 0
    print(text)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(text)
    return status


def attention(state, today):
    """What jumps the queue (D6): an open critical or high, a passed deadline, a fix without its case."""
    open_ = state.get("open", {}).values()
    return (any(i["severity"] in ("critical", "high") or overdue(i, today) or i.get("back") for i in open_)
            or bool(state.get("fixed")))


def show():
    today = datetime.date.today().isoformat()
    repo = os.environ.get("GITHUB_REPOSITORY") or gh("repos/{owner}/{repo}")["full_name"]
    issue = find_issue(repo)
    if not issue:
        print("Nenhuma rodada semanal registrou estado ainda (issue ausente).")
        return 0
    state = parse(issue["body"])
    print(summary(state, today))
    print(f"Issue: {issue['html_url']}")
    if attention(state, today):
        print("\nPassa à frente da fila (D6): abra o detalhe cifrado da última rodada, corrija, acrescente o caso de "
              "ataque e a lição, e registre o código em tests/security/fixed.json.")
        return 1
    return 0


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "update" and len(sys.argv) > 2:
        sys.exit(update(sys.argv[2]))
    if cmd == "show":
        sys.exit(show())
    print(__doc__, file=sys.stderr)
    sys.exit(2)
