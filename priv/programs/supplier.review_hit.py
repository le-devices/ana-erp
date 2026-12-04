# ana:description Fornecedores certificados: confirma um achado de lista pública (mantém o bloqueio) ou libera o fornecedor com o motivo
# ana:exposed yes
# ana:menu no
# ana:category Compras/Fornecedores certificados
"""Spec 071 (D9, CA-071-06). Only a person releases a supplier found in a public list, with the reason (homonym, the
listing ended, a court decision…); the decision stays with the finding. Released, the tasks of the orders it was
holding close by themselves."""

from ana_lib.supplier import policy

PARAMS = {"hit": {"type": "int", "required": True, "label": "achado",
                  "lookup": {"program": "supplier.lookup", "params": {"kind": "hits"}}},
          "decision": {"type": "str", "required": True, "label": "decisão",
                       "choices": [["confirm", "confirmar (mantém o bloqueio)"], ["clear", "liberar"]]},
          "reason": {"type": "str", "required": True, "label": "motivo"}}


def main(hit, decision, reason):
    policy.require_manage()
    if decision not in ("confirm", "clear"):
        raise ana.Error("INVALID_PARAMETER", "decisão: confirm ou clear")
    if len((reason or "").strip()) < 5:
        raise ana.Error("INVALID_PARAMETER", "diga o motivo da decisão")
    h = ana.sql_one("UPDATE supplier.list_hit SET status = $2, reviewed_by = $3, reviewed_at = now(), review_reason = $4 "
                    "WHERE id = $1 AND status IN ('open', 'confirmed') AND NOT (status = 'confirmed' AND $2 = 'confirmed') "
                    "RETURNING party_id, task", int(hit), "confirmed" if decision == "confirm" else "cleared",
                    ana.context.user, reason.strip()[:500])
    if not h:
        raise ana.Error("INVALID_STATE", f"achado {hit} já foi revisado")
    if h["task"]:
        ana.sql_exec("UPDATE bpm.task SET status = 'done', how = 'manual', done_by = $2, assignee = COALESCE(assignee, $2), "
                     "outcome = $3, finished_at = now() WHERE id = $1 AND status IN ('ready', 'waiting')",
                     h["task"], ana.context.user, decision)
    tasks = policy.order_tasks(h["party_id"])
    return {"hit": int(hit), "status": "confirmed" if decision == "confirm" else "cleared", "closed_orders": tasks["closed"]}
