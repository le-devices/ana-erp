# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The scope for a human penetration test (spec 084, T-084-13, RF-084-11, D10), generated from the same inventory
the automated rounds attack: who may call each route (tests/security/cases/routes.json), the identities of the
authorization matrix (accounts.py), the routines in the contract (contract/routines.json) and what the automation
already covers. The battery's static suite fails when the committed document is stale.

    python3 tests/security/scope.py          → writes specs/084-intrusion-tests/escopo-teste-humano.md
    python3 tests/security/scope.py check    → exit 1 when the committed document differs
"""

import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
DOC = os.path.join(ROOT, "specs", "084-intrusion-tests", "escopo-teste-humano.md")

LEVELS = {
    "public": "sem credencial",
    "internal": "qualquer credencial que não seja do portal externo, mesmo com troca de senha pendente",
    "session": "qualquer credencial, inclusive portal externo e troca de senha pendente",
    "portal": "qualquer credencial, sem troca de senha pendente",
    "user": "papel usuário ou acima",
    "rpc": "papel usuário ou cliente da API pública",
    "developer": "papel desenvolvedor ou acima",
    "admin": "papel administrador",
    "team": "equipe técnica (administradores e grupos das políticas técnicas)",
}
IDENTITIES = {
    "anonymous": "sem credencial",
    "garbage": "ficha inválida ou adulterada",
    "pending": "usuário que ainda precisa trocar a senha",
    "external": "conta do portal externo (cliente ou fornecedor)",
    "user": "usuário comum",
    "owner": "usuário dono de documentos (dois, para testar objeto de outro)",
    "robot": "usuário robô (execuções automáticas)",
    "developer": "desenvolvedor",
    "admin": "administrador",
    "api_token": "cliente da API pública (OAuth, credencial do cliente)",
}
COVERED = [
    ("Matriz de autorização", "toda rota com cada identidade abaixo do nível; objeto de outro dono e de outra filial"),
    ("Entrada", "injeção de SQL em todos os programas expostos, tamanhos, tipos, caminhos, cabeçalhos"),
    ("Caixa de areia", "programa que tenta ler arquivo, abrir rede, criar processo, código nativo, estourar limites"),
    ("Sessão e credenciais", "força bruta, enumeração, ficha adulterada, saída, troca de senha, limite da API"),
    ("Conectores e ganchos", "destino interno (metadados, loopback) inclusive por nome e redirecionamento; "
                             "assinatura e repetição dos ganchos"),
    ("Exposição", "cabeçalhos de segurança, dado sensível em saúde e métricas, portas, segredos no log"),
    ("Varredores padrão", "ZAP (Estúdio passivo, API ativa autenticada), nuclei, testssl na borda, trivy na imagem"),
]
FOCUS = [
    "Lógica de negócio: aprovações e quatro olhos contornados, limites de desconto e de crédito, estorno e "
    "cancelamento fora de ordem, documentos de outra empresa ou filial por caminhos indiretos.",
    "Cadeias: um achado baixo que, junto com outro, leva a mais acesso (por exemplo portal externo → arquivo "
    "compartilhado → dado de outro cliente).",
    "Programas da empresa: o que um desenvolvedor mal-intencionado consegue fazer com a API de programação "
    "(spec 085, `contract/programming.json`) além do que a caixa de areia já barra.",
    "Estúdio no navegador: XSS armazenado em campos livres, abuso do assistente, ações sem confirmação.",
    "Instalação: `deploy/` com os valores padrão, atualização do produto, cópia de segurança e restauração.",
]


def generate():
    with open(os.path.join(HERE, "cases", "routes.json"), encoding="utf-8") as f:
        cases = json.load(f)
    with open(os.path.join(ROOT, "contract", "routines.json"), encoding="utf-8") as f:
        routines = json.load(f)
    import accounts
    groups = {k: v for k, v in cases.items() if k in LEVELS}
    total = sum(len(v) for v in groups.values())
    writes = sum(1 for r in routines.values() if r.get("writes"))
    lines = [
        "# Escopo do teste de intrusão humano",
        "",
        "Gerado por `python3 tests/security/scope.py` (spec 084, RF-084-11, D10) a partir do mesmo inventário que a "
        "rodada automática ataca; a bateria reprova se ele estiver desatualizado. Não edite à mão.",
        "",
        "A automação não substitui pessoas. Antes de cada versão maior, recomenda-se um teste externo com este escopo.",
        "",
        "## Regras",
        "- Só num ambiente de teste instalado para isso, com dados de demonstração (`ANA_DEMO=true`). Nunca numa "
        "instalação com dados de cliente, nunca com chave real (D8).",
        "- O dono do produto cria as contas de teste de cada identidade abaixo e as entrega em particular; nenhuma "
        "senha vai neste documento.",
        "- Negação de serviço por volume está fora. Achados são relatados em particular, como diz `SECURITY.md`.",
        "",
        "## Superfície",
        f"{total} rotas HTTP, por quem pode chamar:",
        "",
        "| Nível | Quem passa | Rotas |",
        "|---|---|---:|",
    ]
    lines += [f"| `{k}` | {LEVELS[k]} | {len(v)} |" for k, v in groups.items()]
    lines += ["", f"{len(routines)} rotinas no contrato (`contract/routines.json`), {writes} delas gravam.", "",
              "## Identidades", "", "| Identidade | Quem é | Níveis que passa |", "|---|---|---|"]
    for ident, desc in IDENTITIES.items():
        passes = sorted(accounts.PASSES[ident], key=list(LEVELS).index)
        lines.append(f"| `{ident}` | {desc} | {', '.join(passes) or 'só public'} |")
    lines += ["", "## O que a rodada semanal já ataca", "", "| Camada | O quê |", "|---|---|"]
    lines += [f"| {a} | {b} |" for a, b in COVERED]
    lines += ["", "## Onde o teste humano rende mais", ""]
    lines += [f"- {x}" for x in FOCUS]
    lines += ["", "## Rotas por nível", ""]
    for k, v in groups.items():
        lines += [f"### `{k}` — {LEVELS[k]}", ""]
        lines += [f"- `{r}`" for r in sorted(v)]
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def check():
    current = open(DOC, encoding="utf-8").read() if os.path.exists(DOC) else ""
    if current != generate():
        print("escopo do teste humano desatualizado: rode python3 tests/security/scope.py", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "check":
        sys.exit(check())
    with open(DOC, "w", encoding="utf-8") as f:
        f.write(generate())
    print(DOC)
