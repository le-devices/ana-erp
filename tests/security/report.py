# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The report of a security round (spec 084, RF-084-09, D5, RNF-084-03).

The repository is public: its logs, artifacts and issues are read by anyone. The public summary carries only counts
by severity, the state of the baits and the time of each layer. The detail (target, request, response) is encrypted
with age for the product owner's public key (repository variable SECURITY_AGE_RECIPIENT) and only then leaves the
runner; the plain file never does. Before anything is published, the summary and the round's log are searched for
the targets and requests of the findings: one found there fails the round.

    python3 tests/security/report.py finish security.json security.log
"""

import hashlib
import hmac
import json
import os
import subprocess
import sys

NAMES = {"critical": "crítica", "high": "alta", "medium": "média", "low": "baixa"}
DEADLINE = {"critical": "7 dias", "high": "30 dias", "medium": "90 dias", "low": "fila comum"}   # D6


def summary(data):
    counts = {s: 0 for s in NAMES}
    for f in data.get("findings", []):
        counts[f["severity"]] += 1
    lines = ["### " + data.get("title", "Teste de intrusão (camada própria do ANA)"), "",
             "| Severidade | Achados | Prazo para corrigir |", "|---|---:|---|"]
    lines += [f"| {NAMES[s]} | {n} | {DEADLINE[s]} |" for s, n in counts.items()]
    lines += ["", "| Isca (D4) | Estado |", "|---|---|"]
    for name, b in sorted(data.get("baits", {}).items()):
        lines.append(f"| {name} | {'achada' if b['found'] else 'NÃO ACHADA: detector cego'} |")
    surface = data.get("surface") or {}
    if surface:
        lines += ["", "Superfície: " + ", ".join(f"{v} {k.replace('_', ' ')}" for k, v in surface.items()) + "."]
    timings = data.get("timings") or {}
    lines += ["", f"{data.get('requests', 0)} requisições em {data.get('seconds', 0)} s"
              + (" (" + "; ".join(f"{k}: {v} s" for k, v in timings.items()) + ")" if timings else "") + "."]
    if sum(counts.values()):
        lines += ["", "O detalhe de cada achado está só no artefato cifrado (chave do dono do produto)."]
    return "\n".join(lines) + "\n"


def secrets(data):
    """What must never appear in public: the target and the request of each finding (not of the baits)."""
    out = set()
    for f in data.get("findings", []):
        out.add(f["target"])
        req = f.get("request") or {}
        for k in ("path", "call", "program"):
            if isinstance(req.get(k), str):
                out.add(req[k])
    return {s for s in out if len(s) >= 6}


def leaks(texts, data):
    """How many secrets appear in the public texts (never which: saying it would be the leak)."""
    found = 0
    for s in secrets(data):
        if any(s in t for t in texts):
            found += 1
    return found


def code(finding, salt):
    """The finding's opaque code (spec 084, T-084-11): the same weakness gets the same code every round, and without
    the salt (secret SECURITY_STATE_SALT, set by the product owner) nobody can tell from the code what it names."""
    rule = (finding.get("request") or {}).get("rule") if finding.get("kind") == "scanner" else None
    key = json.dumps([finding.get("kind"), finding.get("identity"), finding.get("target"), rule], ensure_ascii=False)
    return hmac.new(salt.encode(), key.encode(), hashlib.sha256).hexdigest()[:12]


def codes(data, salt, layer, complete):
    """What the state between rounds (state.py) may know of this round: codes and severities, nothing else."""
    for f in data.get("findings", []):
        f["code"] = code(f, salt)
    complete = complete and all(b.get("found") for b in data.get("baits", {}).values())
    return {"layer": layer, "complete": complete,
            "findings": sorted(({"code": f["code"], "severity": f["severity"]} for f in data.get("findings", [])),
                               key=lambda x: x["code"])}


def encrypt(path, recipient):
    out = path + ".age"
    subprocess.run(["age", "-r", recipient.strip(), "-o", out, path], check=True)
    os.remove(path)
    return out


def finish(report, log):
    if not os.path.exists(report):
        print("relatório da rodada ausente: a suíte não chegou ao fim", file=sys.stderr)
        return 1
    with open(report, encoding="utf-8") as f:
        data = json.load(f)
    text = summary(data)
    log_text = open(log, encoding="utf-8", errors="replace").read() if log and os.path.exists(log) else ""
    n = leaks([text, log_text], data)
    status = 0
    # The round fails by itself on a finding or on a bait nobody found: the log scan runs after the tests, so a
    # finding there would otherwise pass unseen.
    if data.get("findings") or any(not b.get("found") for b in data.get("baits", {}).values()):
        status = 1
    if n:
        text += f"\n**{n} alvo(s) de achado apareceram no log ou no resumo público: a rodada reprova (RNF-084-03).**\n"
        status = 1
    print(text)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(text)
    salt = os.environ.get("SECURITY_STATE_SALT", "")
    if salt:
        public = codes(data, salt, os.environ.get("ANA_SECURITY_LAYER", "own"),
                       os.environ.get("ANA_SECURITY_COMPLETE", "1") == "1")
        with open(report, "w", encoding="utf-8") as f:            # the encrypted detail carries each code too
            json.dump(data, f, ensure_ascii=False, indent=1)
        with open(os.path.splitext(report)[0] + ".codes.json", "w", encoding="utf-8") as f:
            json.dump(public, f, indent=1)
    recipient = os.environ.get("SECURITY_AGE_RECIPIENT", "").strip()
    if recipient:
        print("detalhe cifrado:", encrypt(report, recipient))
    elif os.environ.get("GITHUB_ACTIONS") == "true":
        os.remove(report)        # no key: the detail never leaves the runner in plain text
        print("sem SECURITY_AGE_RECIPIENT: o detalhe foi descartado (nunca sai do runner sem cifra)")
    return status


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "finish":
        sys.exit(finish(sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else None))
    print(__doc__, file=sys.stderr)
    sys.exit(2)
