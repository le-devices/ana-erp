# ana:description Fornecedores certificados: confere um documento enviado pelo fornecedor no portal e aprova ou recusa
# ana:exposed yes
# ana:menu no
# ana:category Compras/Fornecedores certificados
"""Spec 071 (D8, CA-071-05). What the supplier sent through the portal counts only after Purchasing checks it: approved,
it replaces the older document of the same type and, when it was what was missing, the block ends and the tasks of the
orders close by themselves."""

from ana_lib.supplier import policy

PARAMS = {"certification": {"type": "int", "required": True, "label": "certificação enviada",
                            "lookup": {"program": "supplier.lookup", "params": {"kind": "certifications"}}},
          "approve": {"type": "bool", "required": True, "label": "aprovar (desmarcado = recusar)"},
          "note": {"type": "str", "label": "observação (obrigatória para recusar)"}}


def main(certification, approve, note=None):
    policy.require_manage()
    note = (note or "").strip()[:500] or None
    if not approve and not note:
        raise ana.Error("INVALID_PARAMETER", "diga ao fornecedor por que o documento foi recusado")
    c = ana.sql_one("UPDATE supplier.certification SET status = $2, reviewed_by = $3, reviewed_at = now(), review_note = $4 "
                    "WHERE id = $1 AND status = 'pending_review' "
                    "RETURNING id, party_id, cert_type, valid_until, status, product_id",
                    int(certification), "valid" if approve else "rejected", ana.context.user, note)
    if not c:
        raise ana.Error("INVALID_STATE", f"certificação {certification} não aguarda conferência")
    # The review task opened when the supplier sent it (spec 051 tasks) is done by this decision.
    ana.sql_exec("UPDATE bpm.task SET status = 'done', how = 'manual', done_by = $2, assignee = COALESCE(assignee, $2), "
                 "outcome = $3, finished_at = now() WHERE status IN ('ready', 'waiting') AND program = 'supplier.certifications' "
                 "AND context ->> 'certification' = $1::text", c["id"], ana.context.user, c["status"])
    closed = []
    if approve:
        policy.replace_older(c)
        closed = policy.order_tasks(c["party_id"])["closed"]
    return {"certification": c["id"], "status": c["status"], "closed_orders": closed}
