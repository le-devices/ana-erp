# ana:description Recebimentos: cada entrada de dinheiro com o pagador, como foi identificada ou por que parou e o que resolve
# ana:command recebimentos
# ana:category Financeiro/Recebimentos
"""Spec 080 (RF-080-06, D5). The list reads the situation already recorded — no identification when the screen opens —
so 10,000 receipts open as fast as 100 (CA-080-04). Counters by situation and by stop reason filter the list; each
stopped receipt shows why and the action that resolves it (D2, CA-080-05). The CPF of a payer is personal data:
masked for who cannot act on receipts (D8)."""

import datetime

from ana_lib.finance import receipt_rules as rr

PARAMS = {
    "view": {"type": "str", "default": "stopped", "label": "situação",
             "choices": [["stopped", "Parados"], ["identified", "Identificados"], ["posted", "Lançados"],
                         ["returned", "Devolvidos"], ["all", "Todos"]]},
    "reason": {"type": "str", "label": "motivo da parada",
               "choices": [["payer_unknown", "pagador não encontrado"], ["customer_blocked", "cliente bloqueado"],
                           ["no_bill", "nenhum título em aberto do cliente"], ["ambiguous", "mais de um título possível"],
                           ["amount_differs", "valor diferente do título"], ["already_paid", "título já pago"]]},
    "method": {"type": "str", "label": "forma",
               "choices": [["pix", "PIX"], ["boleto", "boleto"], ["card", "cartão"], ["transfer", "TED/DOC"],
                           ["deposit", "depósito"], ["other", "outro"]]},
    "bank_account": {"type": "str", "label": "conta", "lookup": {"program": "finance.lookup", "params": {"kind": "bank_accounts"}}},
    "start": {"type": "date", "label": "de"},
    "end": {"min": {"field": "start"}, "type": "date", "label": "até"},
    "page": {"type": "int", "default": 1, "label": "página"},
}
PAGE = 100


def main(view="stopped", reason=None, method=None, bank_account=None, start=None, end=None, page=1):
    if view not in ("stopped", "identified", "posted", "returned", "all"):
        raise ana.Error("INVALID_PARAMETER", "situação desconhecida")
    if reason and reason not in rr.REASONS:
        raise ana.Error("INVALID_PARAMETER", "motivo desconhecido")
    page = max(1, int(page or 1))
    acc = bank_account.strip().upper() if bank_account else None
    since = datetime.datetime.combine(start, datetime.time.min) if start else None
    until = datetime.datetime.combine(end + datetime.timedelta(days=1), datetime.time.min) if end else None
    base = {"method": method, "bank_account": acc, "start": start, "end": end}
    # Counters (one pass over the filtered set): by situation, and by reason of the stopped ones.
    counts = ana.sql(
        "SELECT status, reason, count(*) AS n FROM finance.receipt "
        "WHERE direction = 'in' AND ($1::text IS NULL OR method = $1) AND ($2::text IS NULL OR bank_account = $2) "
        "  AND ($3::timestamptz IS NULL OR occurred_at >= $3) AND ($4::timestamptz IS NULL OR occurred_at < $4) "
        "GROUP BY status, reason", method, acc, since, until)
    by_status, by_reason = {}, {}
    for c in counts:
        by_status[c["status"]] = by_status.get(c["status"], 0) + c["n"]
        if c["reason"]:
            by_reason[c["reason"]] = c["n"]
    total = sum(by_status.values())
    ana.tabs([{"label": f"Parados ({by_status.get('stopped', 0)})", "program": "finance.receipts",
               "params": {**base, "view": "stopped"}, "open": True},
              {"label": f"Identificados ({by_status.get('identified', 0)})", "program": "finance.receipts",
               "params": {**base, "view": "identified"}, "open": True},
              {"label": f"Lançados ({by_status.get('posted', 0)})", "program": "finance.receipts",
               "params": {**base, "view": "posted"}, "open": True},
              {"label": f"Devolvidos ({by_status.get('returned', 0)})", "program": "finance.receipts",
               "params": {**base, "view": "returned"}, "open": True},
              {"label": f"Todos ({total})", "program": "finance.receipts", "params": {**base, "view": "all"}, "open": True}],
             view)
    if view == "stopped" and by_reason:
        # The reason counters filter; the chosen one, clicked again, shows every stopped receipt.
        label = {k: f"{rr.REASONS[k][0].upper()}{rr.REASONS[k][1:]} ({n})" for k, n in by_reason.items()}
        ana.tabs([{"label": label[k], "program": "finance.receipts",
                   "params": {**base, "view": "stopped", "reason": None if k == reason else k}, "open": True}
                  for k in sorted(by_reason, key=lambda k: -by_reason[k])], label.get(reason, ""))
    status = None if view == "all" else view
    rows = ana.sql(
        "SELECT r.id, r.occurred_at, r.method, r.amount, r.bank_account, r.payer_document, r.payer_name, r.status, r.reason, "
        "  r.layer, r.explanation, r.party_id, r.bill_ids, r.line_id, p.name AS customer "
        "FROM finance.receipt r LEFT JOIN base.party p ON p.id = r.party_id "
        "WHERE r.direction = 'in' AND ($1::text IS NULL OR r.status = $1) AND ($2::text IS NULL OR r.reason = $2) "
        "  AND ($3::text IS NULL OR r.method = $3) AND ($4::text IS NULL OR r.bank_account = $4) "
        "  AND ($5::timestamptz IS NULL OR r.occurred_at >= $5) AND ($6::timestamptz IS NULL OR r.occurred_at < $6) "
        "ORDER BY r.occurred_at DESC, r.id DESC LIMIT $7 OFFSET $8",
        status, reason, method, acc, since, until, PAGE + 1, (page - 1) * PAGE)
    more = len(rows) > PAGE
    rows = rows[:PAGE]
    full = ana.can_run("finance.receipt_action")
    bills = {b["id"]: b for b in ana.sql(
        "SELECT id, document, amount, due_date FROM finance.bill WHERE id = ANY($1)",
        sorted({b for r in rows if r["status"] == "stopped" for b in (r["bill_ids"] or [])}))} if rows else {}
    out = []
    for r in rows:
        doc = r["payer_document"]
        payer = " — ".join(x for x in ((doc if full and doc else rr.masked(doc)), r["payer_name"]) if x) or "—"
        out.append({"quando": r["occurred_at"], "forma": rr.METHODS.get(r["method"], r["method"]), "valor": r["amount"],
                    "pagador": payer, "cliente": r["customer"] or "—",
                    "situação": rr.STATUS[r["status"]] + (f": {rr.REASONS[r['reason']]}" if r["reason"] else ""),
                    "como": r["explanation"] or "—", "_actions": actions(r, bills) if full else []})
    empty = {"stopped": "Nenhum recebimento parado: tudo o que entrou foi identificado.",
             "identified": "Nenhum recebimento identificado esperando o extrato."}.get(view, "Nenhum recebimento neste filtro.")
    ana.table(out, title="Recebimentos" + (f" — página {page}" if page > 1 else ""), empty=empty,
              empty_good=view in ("stopped", "identified"),
              empty_action=None if view in ("stopped", "identified") else
              {"label": "Importar extrato", "program": "finance.import_statement"})
    nav = []
    if page > 1:
        nav.append({"label": "Página anterior", "program": "finance.receipts",
                    "params": {**base, "view": view, "reason": reason, "page": page - 1}, "open": True})
    if more:
        nav.append({"label": "Próxima página", "program": "finance.receipts",
                    "params": {**base, "view": view, "reason": reason, "page": page + 1}, "open": True})
    nav.append({"label": "Abrir a conciliação", "program": "finance.reconciliation", "params": {"bank_account": acc or "CAIXA"},
                "open": True})
    ana.actions(nav, title="Outras tarefas")
    return {"total": total, "by_status": by_status, "by_reason": by_reason, "shown": len(out), "more": more}


def actions(r, bills):
    """D2: the action that resolves each reason, on the receipt's own line; the most likely bill first."""
    rid = r["id"]
    acts = []
    reason = r["reason"]
    if r["status"] == "stopped" and reason == "payer_unknown" and r["payer_document"]:
        acts.append({"label": "Associar a um cliente", "program": "finance.receipt_action", "style": "primary",
                     "params": {"receipt": rid, "action": "associate"},
                     "ask": {"customer": {"type": "int", "label": "cliente", "required": True,
                                          "lookup": {"program": "sales.lookup", "params": {"kind": "customers"}}}}})
        acts.append({"label": "Cadastrar cliente", "program": "base.save_party", "open": True,
                     "params": {"kind": "customer", "name": r["payer_name"] or "", "tax_id": r["payer_document"]}})
    if r["status"] == "stopped" and reason in ("ambiguous", "amount_differs", "payer_unknown"):
        for b in [bills[x] for x in (r["bill_ids"] or []) if x in bills][:3]:
            a = {"label": f"Baixar {b['document']} (R$ {b['amount']:.2f})", "program": "finance.receipt_action",
                 "params": {"receipt": rid, "action": "bill", "bills": [b["id"]]}}
            acts.append({**a, "style": "primary"} if not acts else a)
        acts.append({"label": "Outros títulos", "program": "finance.receipt_action", "params": {"receipt": rid, "action": "bill"},
                     "ask": {"bills": {"type": "list", "label": "títulos (ids)", "required": True}}})
    if r["status"] == "stopped" and reason == "customer_blocked" and r["party_id"]:
        acts.append({"label": "Pedir liberação", "program": "finance.credit_block", "open": True, "style": "primary",
                     "params": {"customer": r["party_id"], "action": "unblock"}})
    if r["status"] == "stopped" and reason in ("already_paid", "no_bill", "amount_differs") and r["party_id"]:
        acts.append({"label": "Deixar como crédito do cliente", "program": "finance.receipt_action",
                     "params": {"receipt": rid, "action": "credit"},
                     "ask": {"reason": {"type": "str", "label": "motivo", "required": True}}})
    if r["status"] == "stopped" and reason == "already_paid":
        acts.append({"label": "Devolver", "program": "finance.receipt_action", "params": {"receipt": rid, "action": "returned"},
                     "ask": {"reason": {"type": "str", "label": "motivo", "required": True}}})
    if r["status"] in ("stopped", "identified"):
        acts.append({"label": "Identificar de novo", "program": "finance.receipt_action",
                     "params": {"receipt": rid, "action": "retry"}})
    return acts
