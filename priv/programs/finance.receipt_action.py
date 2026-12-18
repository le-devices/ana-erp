# ana:description Resolve um recebimento parado: associar o pagador, escolher o título, baixar com diferença, crédito ou devolução
# ana:category Financeiro/Recebimentos
"""Spec 080 (D2, RF-080-03, RF-080-04). The action of each stop reason, on the receipt's own line:
- associate: "this document belongs to this customer" becomes a rule (finance.payer_link) and every receipt stopped
  for that payer is identified again at once, in this same transaction (CA-080-02);
- bill: the person chooses the bill (ambiguous, amount differs) — the difference follows the settlement policy;
- credit: a payment of a bill already paid stays as the customer's credit;
- returned: the money goes back (the refund itself is a payment, spec 080 phase 2)."""

import datetime
from decimal import Decimal

from ana_lib.finance import banking, receipt_rules

PARAMS = {
    "receipt": {"type": "int", "required": True, "label": "recebimento"},
    "action": {"type": "str", "required": True, "label": "ação",
               "choices": [["associate", "Associar o pagador a um cliente"], ["bill", "Baixar estes títulos"],
                           ["credit", "Deixar como crédito do cliente"], ["returned", "Marcar como devolvido"],
                           ["retry", "Identificar de novo"]]},
    "customer": {"type": "int", "label": "cliente", "lookup": {"program": "sales.lookup", "params": {"kind": "customers"}}},
    "bills": {"type": "list", "label": "títulos (ids)"},
    "reason": {"type": "str", "label": "motivo"},
}
# Spec 085 (T-085-04): what main returns, as contract — the reader of the contract cannot tell it from the code.
RESULT = {"value": "o resultado da ação sobre o recebimento"}

NEXT = [{"label": "Voltar aos recebimentos parados", "program": "finance.receipts", "params": {"view": "stopped"}, "open": True}]


def main(receipt, action, customer=None, bills=None, reason=None):
    r = ana.sql_one("SELECT id, status, reason, amount, payer_document, payer_name, party_id, line_id, occurred_at "
                    "FROM finance.receipt WHERE id = $1 FOR UPDATE", int(receipt))
    if not r:
        raise ana.Error("RECEIPT_NOT_FOUND", f"recebimento {receipt} não encontrado")
    if r["status"] not in ("stopped", "identified"):
        raise ana.Error("RECEIPT_DONE", f"o recebimento já está {receipt_rules.STATUS[r['status']]}")
    if action == "associate":
        return associate(r, customer)
    if action == "retry":
        return receipt_rules.identify([r["id"]], ana.context.user)
    if action == "bill":
        return choose(r, bills)
    if action in ("credit", "returned"):
        if len((reason or "").strip()) < 3:
            raise ana.Error("INVALID_PARAMETER", "explique o motivo")
        return settle_other(r, action, reason.strip())
    raise ana.Error("INVALID_PARAMETER", "ação desconhecida")


def associate(r, customer):
    if not r["payer_document"]:
        raise ana.Error("RECEIPT_NO_PAYER", "este recebimento não traz o documento do pagador: escolha o título")
    if customer is None:
        raise ana.Error("INVALID_PARAMETER", "informe o cliente")
    p = ana.sql_one("SELECT id, name FROM base.party WHERE id = $1 AND active AND kind IN ('customer', 'both')", int(customer))
    if not p:
        raise ana.Error("CUSTOMER_NOT_FOUND", f"cliente {customer} não encontrado ou inativo")
    ana.sql_exec("INSERT INTO finance.payer_link (payer_document, party_id, created_by) VALUES ($1, $2, $3) "
                 "ON CONFLICT (payer_document) DO UPDATE SET party_id = EXCLUDED.party_id, created_by = EXCLUDED.created_by, "
                 "  created_at = now() WHERE finance.payer_link.party_id IS DISTINCT FROM EXCLUDED.party_id",
                 r["payer_document"], p["id"], ana.context.user)
    # The link marked this payer's stopped receipts (trigger); they are identified now, not later.
    ids = [x["id"] for x in ana.sql("SELECT id FROM finance.receipt WHERE payer_document = $1 AND status = 'stopped' "
                                    "ORDER BY occurred_at, id", r["payer_document"])]
    result = receipt_rules.identify(ids, ana.context.user)
    ana.log(f"Pagador {receipt_rules.masked(r['payer_document'])} associado a {p['name']}: {len(ids)} recebimento(s) "
            f"identificado(s) de novo, {result['posted']} lançado(s)", "success", object="party", key=str(p["id"]))
    return {"customer": p["id"], "receipts": len(ids), **{k: result[k] for k in ("identified", "posted", "stopped")}}


def choose(r, bills):
    ids = sorted({int(b) for b in (bills or [])})
    if not ids:
        raise ana.Error("INVALID_PARAMETER", "escolha ao menos um título")
    found = ana.sql("SELECT id, party_id, document FROM finance.bill WHERE id = ANY($1) AND kind = 'receivable' AND status = 'open'", ids)
    if len(found) != len(ids):
        raise ana.Error("BILL_NOT_OPEN", "algum título não está em aberto")
    if len({b["party_id"] for b in found}) != 1:
        raise ana.Error("INVALID_PARAMETER", "os títulos precisam ser do mesmo cliente")
    docs = ", ".join(b["document"] for b in found)
    entry = None
    if r["line_id"]:
        line = ana.sql_one("SELECT id, bank_account, posted_on, amount, description FROM finance.bank_statement_line "
                           "WHERE id = $1 AND status = 'open' FOR UPDATE", r["line_id"])
        if not line:
            raise ana.Error("LINE_NOT_OPEN", "a linha do extrato deste recebimento já foi conciliada")
        rows = banking.settle_lines([{"line": line, "bills": ana.sql(
            "SELECT id, kind, amount FROM finance.bill WHERE id = ANY($1) FOR UPDATE", ids)}], "manual", ana.context.user)
        entry = rows[0][1] if rows else None
    status = "posted" if entry else "identified"
    ana.sql_exec("UPDATE finance.receipt SET status = $2, reason = NULL, layer = 'manual', party_id = $3, bill_ids = $4, "
                 "  entry_id = COALESCE($5, entry_id), explanation = $6, recheck = false, updated_at = now() WHERE id = $1",
                 r["id"], status, found[0]["party_id"], ids, entry, f"título(s) {docs} escolhido(s) por {ana.context.user}")
    ana.log(f"Recebimento de R$ {Decimal(r['amount']):.2f}: {docs} escolhido(s) — {receipt_rules.STATUS[status]}",
            "success", object="receipt", key=str(r["id"]))
    return {"receipt": r["id"], "status": status, "entry": entry}


def settle_other(r, action, reason):
    entry = None
    if action == "credit":
        if r["party_id"] is None:
            raise ana.Error("RECEIPT_NO_CUSTOMER", "associe o pagador a um cliente antes de deixar como crédito")
        if r["line_id"]:
            line = ana.sql_one("SELECT id, bank_account, posted_on, amount, description FROM finance.bank_statement_line "
                               "WHERE id = $1 AND status = 'open' FOR UPDATE", r["line_id"])
            if line:
                from ana_lib.finance import statement
                credits = ana.sql_value("SELECT finance.account_for('customer_credits')")
                entry = statement.post_line(line, credits, None, f"Crédito do cliente — {reason}", "manual", ana.context.user)
                banking.credit_bill("receivable", r["party_id"], f"CRED-REC-{r['id']}", Decimal(r["amount"]), entry)
    status = "posted" if action == "credit" else "returned"
    ana.sql_exec("UPDATE finance.receipt SET status = $2, reason = NULL, layer = COALESCE(layer, 'manual'), "
                 "  entry_id = COALESCE($3, entry_id), explanation = $4, recheck = false, updated_at = now() WHERE id = $1",
                 r["id"], status, entry, ("deixado como crédito do cliente: " if action == "credit" else "devolvido: ") + reason)
    ana.log(f"Recebimento de R$ {Decimal(r['amount']):.2f} {('deixado como crédito' if action == 'credit' else 'devolvido')}: {reason}",
            "success", object="receipt", key=str(r["id"]))
    return {"receipt": r["id"], "status": status, "entry": entry}
