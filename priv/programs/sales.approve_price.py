# ana:description Vendas: aprova ou recusa o preço de um pedido que passou do limite de desconto ou da margem mínima
# ana:exposed yes
# ana:category Vendas/Preços
"""Spec 078 (T-078-05, D6, CA-078-04). Only the company's approvers (comercial.aprovadores_desconto) decide, never who
made the order. Approved: the order goes on (invoice, shipping); refused: it stays held until corrected."""

PARAMS = {"number": {"type": "int", "required": True, "label": "pedido"},
          "approve": {"type": "bool", "default": True, "label": "aprovar (desmarque para recusar)"},
          "reason": {"type": "str", "label": "motivo (obrigatório para recusar)"}}
NEXT = [{"label": "Abrir pedido", "program": "docs.view", "params": {"kind": "order", "key": "{{params.number}}"}, "open": True}]


def main(number, approve=True, reason=None):
    try:
        group = ana.value("comercial.aprovadores_desconto") or "pricing"
    except ana.Error:
        group = "pricing"
    if not ana.sql_value("SELECT pricing.in_group($1, $2)", ana.context.user, group):
        raise ana.Error("FORBIDDEN", f"só quem aprova preços (grupo {group}) ou um administrador")
    o = ana.sql_one("SELECT id, number, created_by, price_approval FROM sales.sales_order WHERE number = $1 FOR UPDATE", number)
    if not o:
        raise ana.Error("ORDER_NOT_FOUND", f"pedido {number} não encontrado")
    if o["price_approval"] != "pending":
        raise ana.Error("NOTHING_TO_APPROVE", f"o preço do pedido {number} não aguarda aprovação")
    if o["created_by"] == ana.context.user:
        raise ana.Error("FOUR_EYES", "quem fez o pedido não aprova o próprio preço (quatro olhos)")
    if not approve and not (reason or "").strip():
        raise ana.Error("INVALID_PARAMETER", "diga o motivo da recusa")
    state = "approved" if approve else "rejected"
    ana.sql_exec("UPDATE sales.sales_order SET price_approval = $2 WHERE id = $1", o["id"], state)
    # The approval task of this order is done (whoever decided it, here or from the task).
    ana.sql_exec("UPDATE bpm.task t SET status = 'done', how = 'manual', done_by = $2, outcome = $3, comment = $4, "
                 "  assignee = COALESCE(t.assignee, $2), finished_at = now() FROM bpm.case c "
                 "WHERE c.id = t.case_id AND c.doc_key = $1 AND t.program = 'sales.approve_price' "
                 "  AND t.status IN ('ready', 'waiting')",
                 str(number), ana.context.user, "approved" if approve else "rejected", (reason or "").strip() or None)
    ana.log(f"preço do pedido {number} {'aprovado' if approve else 'recusado'}")
    return {"number": number, "price_approval": state}
