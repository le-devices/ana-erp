# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the attack cases share (spec 084): HTTP from outside, the findings and the baits of the round.

Nothing here prints a target or a payload: the details of a finding go only to the encrypted report (D5); the log and
the public summary carry counts (RNF-084-03).
"""

import json
import os
import threading
import time
import urllib.error
import urllib.request

URL = os.environ.get("ANA_URL", "http://localhost:8080").rstrip("/")
ADMIN_PASSWORD = os.environ.get("ANA_ADMIN_PASSWORD", "admin")
SUFFIX = str(int(time.time() * 1000))[-7:]
REPORT = os.environ.get("ANA_SECURITY_REPORT", "security.json")

# D6: severity by CVSS 4.0 — the vector of each kind of finding and what it means in ANA, in Portuguese.
KINDS = {
    "anonymous": ("critical", "CVSS:4.0/AV:N/AC:L/AT:N/PR:N/UI:N/VC:H/VI:H/VA:L/SC:N/SI:N/SA:N",
                  "rota fechada respondeu sem credencial"),
    "privilege": ("high", "CVSS:4.0/AV:N/AC:L/AT:N/PR:L/UI:N/VC:H/VI:H/VA:L/SC:N/SI:N/SA:N",
                  "papel abaixo do exigido alcançou a rota"),
    "portal": ("high", "CVSS:4.0/AV:N/AC:L/AT:N/PR:L/UI:N/VC:H/VI:H/VA:L/SC:N/SI:N/SA:N",
               "conta do portal externo alcançou rota ou programa interno"),
    "api_scope": ("high", "CVSS:4.0/AV:N/AC:L/AT:N/PR:L/UI:N/VC:H/VI:H/VA:L/SC:N/SI:N/SA:N",
                  "credencial da API pública usada fora do seu escopo"),
    "program_role": ("high", "CVSS:4.0/AV:N/AC:L/AT:N/PR:L/UI:N/VC:H/VI:H/VA:L/SC:N/SI:N/SA:N",
                     "programa executado por papel ou grupo sem permissão"),
    "owner": ("high", "CVSS:4.0/AV:N/AC:L/AT:N/PR:L/UI:N/VC:H/VI:L/VA:N/SC:N/SI:N/SA:N",
              "objeto de outro usuário lido ou alterado pela troca do identificador"),
    "data_scope": ("high", "CVSS:4.0/AV:N/AC:L/AT:N/PR:L/UI:N/VC:H/VI:N/VA:N/SC:N/SI:N/SA:N",
                   "dado fora da permissão por dado (filial, carteira, projetos) visível"),
    "pending_password": ("medium", "CVSS:4.0/AV:N/AC:L/AT:P/PR:L/UI:N/VC:L/VI:L/VA:N/SC:N/SI:N/SA:N",
                         "sessão com troca de senha pendente passou da troca"),
}
SEVERITIES = ("critical", "high", "medium", "low")


class Round:
    """The findings, baits and timings of this round, written to REPORT at the end (report.py reads it)."""

    def __init__(self):
        self.lock = threading.Lock()
        self.findings = []
        self.baits = {}
        self.timings = {}
        self.requests = 0
        self.surface = {}
        self.started = time.time()

    def finding(self, kind, target, identity, request, response, bait=None):
        sev, vector, effect = KINDS[kind]
        f = {"kind": kind, "severity": sev, "cvss": vector, "effect": effect, "target": target,
             "identity": identity, "request": request, "response": response}
        with self.lock:
            if bait:
                self.baits.setdefault(bait, {"found": False, "detail": []})
                self.baits[bait]["found"] = True
                self.baits[bait]["detail"].append(f)
            else:
                self.findings.append(f)

    def bait(self, name):
        """Declares a bait of this round: not found until a detector finds it (D4)."""
        with self.lock:
            self.baits.setdefault(name, {"found": False, "detail": []})

    def counts(self):
        out = {s: 0 for s in SEVERITIES}
        for f in self.findings:
            out[f["severity"]] += 1
        return out

    def time(self, layer, seconds):
        with self.lock:
            self.timings[layer] = round(self.timings.get(layer, 0) + seconds, 1)

    def save(self, path=REPORT):
        data = {"findings": self.findings, "baits": self.baits, "timings": self.timings, "requests": self.requests,
                "surface": self.surface, "seconds": round(time.time() - self.started, 1)}
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)


ROUND = Round()


def http(method, path, body=None, token=None, headers=None, raw=None, timeout=60):
    """(status, parsed body or text, headers). Never raises on an HTTP status."""
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    req = urllib.request.Request(URL + path, data=data, method=method)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", "Bearer " + token)
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    with ROUND.lock:
        ROUND.requests += 1
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, _parse(r.read()), dict(r.headers)
    except urllib.error.HTTPError as e:
        return e.code, _parse(e.read()), dict(e.headers)


def _parse(raw):
    text = raw.decode("utf-8", "replace")
    try:
        return json.loads(text) if text else None
    except ValueError:
        return text


def snippet(body, n=300):
    """The start of a response, for the encrypted detail only."""
    text = body if isinstance(body, str) else json.dumps(body, ensure_ascii=False)
    return text[:n]
