# ana:description Fornecedores certificados: situação de todos — regulares, a vencer e bloqueados, com o motivo
# ana:exposed yes
# ana:read_only yes
# ana:command fornecedores-certificados
# ana:category Compras/Fornecedores certificados
"""Spec 071 (D10, the part of phase 1): the suppliers the policy reaches or that have certifications or findings, and
the documents expiring. The block is the database's own answer (supplier.block_reason) for each supplier's items."""

from ana_lib.supplier import policy

PARAMS = {"days": {"type": "int", "default": 60, "label": "a vencer em até (dias)"}}


def main(days=60):
    today = policy.today()
    rows = ana.sql(
        "WITH s AS (SELECT DISTINCT party_id FROM supplier.certification UNION SELECT party_id FROM supplier.list_hit "
        "  WHERE status IN ('open', 'confirmed') UNION SELECT DISTINCT o.supplier_id FROM supply.purchase_order o "
        "  WHERE o.status IN ('draft', 'sent', 'partially_received')) "
        "SELECT p.id, p.name, p.tax_id, "
        "  (SELECT min(c.valid_until) FROM supplier.certification c WHERE c.party_id = p.id AND c.status = 'valid' "
        "     AND c.valid_until >= current_date) AS next_expiry, "
        "  (SELECT count(*) FROM supplier.certification c WHERE c.party_id = p.id AND c.status = 'pending_review') AS pending, "
        "  (SELECT supplier.block_reason(p.id, x.product_id, 'purchase') FROM ("
        "     SELECT product_id FROM supply.supplier_item WHERE supplier_id = p.id UNION "
        "     SELECT l.product_id FROM supply.purchase_order_line l JOIN supply.purchase_order o ON o.id = l.order_id "
        "      WHERE o.supplier_id = p.id AND o.status IN ('draft', 'sent', 'partially_received')) x "
        "   WHERE supplier.block_reason(p.id, x.product_id, 'purchase') IS NOT NULL LIMIT 1) AS reason "
        "FROM base.party p JOIN s ON s.party_id = p.id WHERE p.active ORDER BY p.name LIMIT 1000")
    hit_reason = {r["party_id"]: r["reason"] for r in ana.sql(
        "SELECT h.party_id, supplier.block_reason(h.party_id, NULL, 'purchase') AS reason FROM supplier.list_hit h "
        "WHERE h.status IN ('open', 'confirmed')")}
    out = []
    for r in rows:
        reason = r["reason"] or hit_reason.get(r["id"])
        soon = r["next_expiry"] and (r["next_expiry"] - today).days <= int(days)
        state = "bloqueado" if reason else ("a vencer" if soon else "regular")
        out.append({"fornecedor": r["name"], "CNPJ": r["tax_id"] or "—", "situação": state, "motivo": reason or "—",
                    "próximo vencimento": r["next_expiry"] or "—", "enviados a conferir": r["pending"],
                    "_open": {"program": "supplier.certifications", "params": {"supplier": r["id"]}}})
    order = {"bloqueado": 0, "a vencer": 1, "regular": 2}
    out.sort(key=lambda x: (order[x["situação"]], x["fornecedor"]))
    counts = {k: sum(1 for x in out if x["situação"] == k) for k in order}
    ana.metrics([{"label": "Bloqueados", "value": counts["bloqueado"], "status": "bad" if counts["bloqueado"] else "ok"},
                 {"label": f"A vencer em {days} dias", "value": counts["a vencer"],
                  "status": "warn" if counts["a vencer"] else "ok"},
                 {"label": "Regulares", "value": counts["regular"]}], title="Fornecedores certificados")
    ana.table(out, title="Situação dos fornecedores", empty="Nenhum fornecedor com certificação, achado ou ordem aberta",
              empty_action={"label": "Exigir uma certificação", "program": "supplier.save_requirement"})
    ana.actions([{"label": "Exigências", "program": "supplier.requirements", "open": True},
                 {"label": "Exceções", "program": "supplier.exceptions", "open": True},
                 {"label": "Achados das listas públicas", "program": "supplier.list_hits", "open": True}],
                title="Próximos passos")
    return {"counts": counts, "suppliers": [{"name": x["fornecedor"], "state": x["situação"], "reason": x["motivo"]} for x in out]}
