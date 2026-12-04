# ana:description Fornecedores certificados: aprova, recusa ou revoga uma exceção ao bloqueio (outra pessoa, não quem pediu)
# ana:exposed yes
# ana:menu no
# ana:category Compras/Fornecedores certificados
"""Spec 071 (D7, CA-071-04). Four eyes enforced by the database: whoever asked cannot approve. Approved, the exception
releases the orders and receipts it covers until its deadline; past it, the block is back by itself. Revoking ends it
now. Either way the tasks of the orders follow (opened or closed)."""

from ana_lib.supplier import policy

PARAMS = {"exception": {"type": "int", "required": True, "label": "exceção",
                        "lookup": {"program": "supplier.lookup", "params": {"kind": "exceptions"}}},
          "decision": {"type": "str", "required": True, "label": "decisão",
                       "choices": [["approve", "aprovar"], ["reject", "recusar"], ["revoke", "revogar (aprovada)"]]},
          "note": {"type": "str", "label": "observação"}}


def main(exception, decision, note=None):
    policy.require_manage()
    e = ana.sql_one("SELECT id, party_id, status, requested_by FROM supplier.exception WHERE id = $1 FOR UPDATE", int(exception))
    if not e:
        raise ana.Error("NOT_FOUND", f"exceção {exception} não existe")
    want = {"approve": ("pending", "approved"), "reject": ("pending", "rejected"), "revoke": ("approved", "revoked")}.get(decision)
    if not want:
        raise ana.Error("INVALID_PARAMETER", "decisão: approve, reject ou revoke")
    if e["status"] != want[0]:
        raise ana.Error("INVALID_STATE", f"exceção {e['id']} está {e['status']}")
    if decision == "approve" and e["requested_by"] == ana.context.user:
        raise ana.Error("FOUR_EYES", "quem pediu a exceção não pode aprová-la: outra pessoa de Compras decide")
    ana.sql_exec("UPDATE supplier.exception SET status = $2, approved_by = CASE WHEN $2 = 'approved' THEN $3 ELSE approved_by END, "
                 "approved_at = CASE WHEN $2 = 'approved' THEN now() ELSE approved_at END, decision_note = $4 WHERE id = $1",
                 e["id"], want[1], ana.context.user, (note or "").strip()[:500] or None)
    ana.sql_exec("UPDATE bpm.task SET status = 'done', how = 'manual', done_by = $2, assignee = COALESCE(assignee, $2), "
                 "outcome = $3, finished_at = now() WHERE program = 'supplier.exceptions' AND status IN ('ready', 'waiting') "
                 "AND params ->> 'exception' = $1::text", e["id"], ana.context.user, want[1])
    tasks = policy.order_tasks(e["party_id"])
    return {"exception": e["id"], "status": want[1], "order_tasks": tasks["opened"], "closed_orders": tasks["closed"]}
