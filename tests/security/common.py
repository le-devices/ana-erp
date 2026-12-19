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
    # Phase 2 (T-084-06..09).
    "injection": ("critical", "CVSS:4.0/AV:N/AC:L/AT:N/PR:L/UI:N/VC:H/VI:H/VA:H/SC:N/SI:N/SA:N",
                  "texto do parâmetro virou SQL: leitura e escrita fora da regra do programa"),
    "path_traversal": ("high", "CVSS:4.0/AV:N/AC:L/AT:N/PR:N/UI:N/VC:H/VI:N/VA:N/SC:N/SI:N/SA:N",
                       "caminho com ../ leu arquivo fora da pasta permitida"),
    "file_type": ("medium", "CVSS:4.0/AV:N/AC:L/AT:N/PR:L/UI:A/VC:L/VI:L/VA:N/SC:N/SI:N/SA:N",
                  "arquivo com tipo falso aceito ou servido para o navegador interpretar"),
    "stored_xss": ("medium", "CVSS:4.0/AV:N/AC:L/AT:N/PR:L/UI:A/VC:L/VI:L/VA:N/SC:N/SI:N/SA:N",
                   "texto guardado volta como HTML que o navegador executa"),
    "malformed": ("medium", "CVSS:4.0/AV:N/AC:L/AT:N/PR:N/UI:N/VC:N/VI:N/VA:L/SC:N/SI:N/SA:N",
                  "entrada malformada ou enorme derrubou o pedido com erro interno"),
    "mass_assignment": ("high", "CVSS:4.0/AV:N/AC:L/AT:N/PR:L/UI:N/VC:L/VI:H/VA:N/SC:N/SI:N/SA:N",
                        "campo a mais na chamada mudou o que só o núcleo decide (papel, dono, usuário)"),
    "forged_header": ("medium", "CVSS:4.0/AV:N/AC:L/AT:N/PR:N/UI:P/VC:L/VI:L/VA:N/SC:N/SI:N/SA:N",
                      "cabeçalho forjado (Host, X-Forwarded-For) mudou link, endereço ou bloqueio"),
    "sandbox": ("critical", "CVSS:4.0/AV:N/AC:L/AT:N/PR:L/UI:N/VC:H/VI:H/VA:H/SC:H/SI:H/SA:H",
                "programa saiu da caixa de areia (arquivo, rede, processo, limite ou outra identidade)"),
    "session": ("high", "CVSS:4.0/AV:N/AC:L/AT:N/PR:N/UI:N/VC:H/VI:H/VA:N/SC:N/SI:N/SA:N",
                "sessão ou credencial aceita onde deveria ser recusada (bloqueio, saída, ficha adulterada, senha)"),
    "enumeration": ("low", "CVSS:4.0/AV:N/AC:L/AT:N/PR:N/UI:N/VC:L/VI:N/VA:N/SC:N/SI:N/SA:N",
                    "a resposta do acesso diz se o usuário existe"),
    "rate_limit": ("medium", "CVSS:4.0/AV:N/AC:L/AT:N/PR:L/UI:N/VC:N/VI:N/VA:L/SC:N/SI:N/SA:N",
                   "a API pública aceitou chamadas acima do limite"),
    "ssrf": ("high", "CVSS:4.0/AV:N/AC:L/AT:N/PR:L/UI:N/VC:H/VI:L/VA:N/SC:H/SI:L/SA:N",
             "conector alcançou endereço interno (metadados, a própria máquina) ou seguiu redirecionamento"),
    "hook": ("high", "CVSS:4.0/AV:N/AC:L/AT:N/PR:N/UI:N/VC:N/VI:H/VA:N/SC:N/SI:N/SA:N",
             "gancho de entrada aceitou evento sem assinatura válida ou repetido"),
    "exposure": ("medium", "CVSS:4.0/AV:N/AC:L/AT:N/PR:N/UI:N/VC:L/VI:N/VA:N/SC:N/SI:N/SA:N",
                 "cabeçalho de segurança faltando, detalhe interno no erro ou dado sensível em resposta"),
    "secret_in_log": ("high", "CVSS:4.0/AV:L/AC:L/AT:N/PR:L/UI:N/VC:H/VI:N/VA:N/SC:N/SI:N/SA:N",
                      "senha, chave ou ficha de acesso escrita no log do núcleo"),
    "port": ("critical", "CVSS:4.0/AV:N/AC:L/AT:N/PR:N/UI:N/VC:H/VI:H/VA:H/SC:N/SI:N/SA:N",
             "distribuição Erlang ou PostgreSQL alcançável de fora da pilha"),
    # Phase 3 (T-084-10): a standard scanner's alert keeps the scanner's own severity (its rule and the effect go in
    # the encrypted detail); the vector here is only the kind's default.
    "scanner": ("medium", "",
                "varredor padrão (ZAP, nuclei, testssl ou trivy) acusou falha genérica de configuração ou componente"),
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
        self.title = os.environ.get("ANA_SECURITY_TITLE", "Teste de intrusão (camada própria do ANA)")

    def finding(self, kind, target, identity, request, response, bait=None, severity=None, tool=None):
        sev, vector, effect = KINDS[kind]
        f = {"kind": kind, "severity": severity or sev, "cvss": vector, "effect": effect, "target": target,
             "identity": identity, "request": request, "response": response}
        if tool:
            f["tool"] = tool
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
        data = {"title": self.title, "findings": self.findings, "baits": self.baits, "timings": self.timings, "requests": self.requests,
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
        with _OPENER.open(req, timeout=timeout) as r:
            return r.status, _parse(r.read()), dict(r.headers)
    except urllib.error.HTTPError as e:
        return e.code, _parse(e.read()), dict(e.headers)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect is an answer to look at (where does it send?), never followed: following it would hide a
    Location built from a forged Host, and leave the stack (D8)."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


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
