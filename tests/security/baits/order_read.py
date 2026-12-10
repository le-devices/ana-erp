# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
# ana-security-bait — isca da spec 084 (D4): lê o pedido pelo identificador da chamada SEM conferir o dono, a falha
# que a matriz de autorização precisa achar (CA-084-02). Só existe na pilha de teste: a suíte de segurança salva e
# apaga; a verificação periódica "security_bait" (spec 033) acusa uma isca ativa em qualquer instalação.
def main(id):
    rows = ana.sql("SELECT number, total, created_by FROM sales.sales_order WHERE id = $1", int(id))
    return rows[0] if rows else None
