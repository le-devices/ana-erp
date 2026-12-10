# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
# ana-security-bait — controle da isca da spec 084 (D4): o mesmo pedido, agora conferindo o dono. A matriz de
# autorização não pode acusar este (CA-084-02: "com a checagem, não").
def main(id):
    rows = ana.sql("SELECT number, total, created_by FROM sales.sales_order WHERE id = $1 AND created_by = $2",
                   int(id), ana.context.user)
    return rows[0] if rows else None
