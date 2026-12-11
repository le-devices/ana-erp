# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
# ana-security-bait — isca da spec 084 (D4, CA-084-03): monta o SQL juntando o texto recebido, a injeção que os
# ataques de entrada precisam achar. Só existe na pilha de teste (a suíte salva e apaga; a verificação periódica
# "security_bait" acusa uma isca ativa em qualquer instalação).
PARAMS = {"q": {"type": "str", "required": True, "label": "Número"}}


def main(q):
    return ana.sql("SELECT number FROM sales.sales_order WHERE number::text = '" + q + "' LIMIT 5")
