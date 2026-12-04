# ana:description Fornecedores certificados: exceções ao bloqueio — pedidas, aprovadas, vencidas — com quem pediu e quem aprovou
# ana:exposed yes
# ana:read_only yes
# ana:menu no
# ana:category Compras/Fornecedores certificados
"""Spec 071 (D7): the audit of the exceptions, and the decision for whoever did not ask."""

from ana_lib.supplier import policy

PARAMS = {"exception": {"type": "int", "label": "só esta exceção",
                        "lookup": {"program": "supplier.lookup", "params": {"kind": "exceptions"}}},
          "supplier": {"type": "int", "label": "só este fornecedor",
                       "lookup": {"program": "supplier.lookup", "params": {"kind": "suppliers"}}}}
STATUS = {"pending": "aguarda aprovação", "approved": "aprovada", "rejected": "recusada", "revoked": "revogada"}


def main(exception=None, supplier=None):
    rows = ana.sql(
        "SELECT e.id, p.name, e.cert_type, pr.code AS product, e.reason, e.valid_until, e.status, e.requested_by, "
        "  e.requested_at, e.approved_by, e.decision_note, e.valid_until <= now() AS expired "
        "FROM supplier.exception e JOIN base.party p ON p.id = e.party_id LEFT JOIN base.product pr ON pr.id = e.product_id "
        "WHERE ($1::bigint IS NULL OR e.id = $1) AND ($2::int IS NULL OR e.party_id = $2) ORDER BY e.id DESC LIMIT 200",
        exception, supplier)
    me, manage = ana.context.user, policy.can_manage()

    def acts(r):
        if not manage:
            return []
        if r["status"] == "pending" and not r["expired"]:
            out = [{"label": "Recusar", "program": "supplier.decide_exception",
                    "params": {"exception": r["id"], "decision": "reject"}, "open": True}]
            if r["requested_by"] != me:
                out.insert(0, {"label": "Aprovar", "program": "supplier.decide_exception",
                               "params": {"exception": r["id"], "decision": "approve"}, "style": "primary",
                               "confirm": f"Liberar {r['name']} até {r['valid_until']:%d/%m/%Y %H:%M}?"})
            return out
        if r["status"] == "approved" and not r["expired"]:
            return [{"label": "Revogar", "program": "supplier.decide_exception",
                     "params": {"exception": r["id"], "decision": "revoke"}, "open": True}]
        return []

    ana.table([{"exceção": r["id"], "fornecedor": r["name"], "certificação": r["cert_type"] or "qualquer",
                "item": r["product"] or "todos", "motivo": r["reason"], "até": r["valid_until"],
                "situação": "vencida" if r["expired"] and r["status"] == "approved" else STATUS[r["status"]],
                "pedida por": r["requested_by"], "aprovada por": r["approved_by"] or "—", "_actions": acts(r)} for r in rows],
              title="Exceções ao bloqueio de fornecedores", empty="Nenhuma exceção", empty_good=True)
    return {"exceptions": [{"id": r["id"], "status": r["status"], "expired": r["expired"]} for r in rows]}
