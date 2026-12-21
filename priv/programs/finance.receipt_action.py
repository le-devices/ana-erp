# ana:description Resolve um recebimento ou pagamento parado: associar a pessoa, escolher o título, baixar com diferença, crédito ou devolução
# ana:category Financeiro/Recebimentos
"""Spec 080 (D2, RF-080-03, RF-080-04). The action of each stop reason, on the receipt's own line:
- associate: "this document belongs to this customer" becomes a rule (finance.payer_link) and every receipt stopped
  for that payer is identified again at once, in this same transaction (CA-080-02);
- bill: the person chooses the bill (ambiguous, amount differs) — the difference follows the settlement policy;
- credit: a payment of a bill already paid stays as the customer's credit;
- returned: the money goes back — the payment that gives it back, when it leaves in the statement, settles against this
  receipt's line (both lines, one entry).
A payment the company made (direction 'out', T-080-09) has the same actions: associate the payee with a supplier
(finance.payee_link), choose the bill to pay, or leave it as an advance to the supplier (credit)."""

import datetime
from decimal import Decimal

from ana_lib.finance import banking, receipt_rules

PARAMS = {
    "receipt": {"type": "int", "required": True, "label": "recebimento"},
    "action": {"type": "str", "required": True, "label": "ação",
               "choices": [["associate", "Associar quem pagou a um cliente (ou quem recebeu a um fornecedor)"],
                           ["bill", "Baixar estes títulos"],
                           ["credit", "Deixar como crédito do cliente (ou adiantamento ao fornecedor)"], ["returned", "Marcar como devolvido"],
                           ["retry", "Identificar de novo"]]},
    "customer": {"type": "int", "label": "cliente", "lookup": {"program": "sales.lookup", "params": {"kind": "customers"}}},
    "bills": {"type": "list", "label": "títulos (ids)"},
    "reason": {"type": "str", "label": "motivo"},
    "supplier": {"type": "int", "label": "fornecedor (num pagamento)",
                 "lookup": {"program": "supply.lookup", "params": {"kind": "suppliers"}}},
}
# Spec 085 (T-085-04): what main returns, as contract — the reader of the contract cannot tell it from the code.
RESULT = {"value": "o resultado da ação sobre o recebimento"}

NEXT = [{"label": "Voltar aos recebimentos parados", "program": "finance.receipts", "params": {"view": "stopped"}, "open": True},
        {"label": "Voltar aos pagamentos parados", "program": "finance.receipts",
         "params": {"view": "stopped", "direction": "out"}, "open": True}]


def main(receipt, action, customer=None, bills=None, reason=None, supplier=None):
    r = ana.sql_one("SELECT id, direction, status, reason, amount, payer_document, payer_name, party_id, line_id, occurred_at "
                    "FROM finance.receipt WHERE id = $1 FOR UPDATE", int(receipt))
    if not r:
        raise ana.Error("RECEIPT_NOT_FOUND", f"recebimento {receipt} não encontrado")
    if r["status"] not in ("stopped", "identified"):
        raise ana.Error("RECEIPT_DONE", f"o recebimento já está {receipt_rules.STATUS[r['status']]}")
    if action == "associate":
        return associate_payee(r, supplier) if r["direction"] == "out" else associate(r, customer)
    if action == "retry":
        return receipt_rules.identify([r["id"]], ana.context.user)
    if action == "bill":
        return choose(r, bills)
    if action in ("credit", "returned"):
        if len((reason or "").strip()) < 3:
            raise ana.Error("INVALID_PARAMETER", "explique o motivo")
        if action == "returned" and r["direction"] == "out":
            raise ana.Error("INVALID_PARAMETER", "só um recebimento é devolvido; o pagamento que voltou entra no extrato como recebimento")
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


def associate_payee(r, supplier):
    """T-080-09: "who receives with this document is this supplier" — its stopped payments are identified at once."""
    if not r["payer_document"]:
        raise ana.Error("RECEIPT_NO_PAYER", "este pagamento não traz o documento de quem recebeu: escolha o título")
    if supplier is None:
        raise ana.Error("INVALID_PARAMETER", "informe o fornecedor")
    p = ana.sql_one("SELECT id, name FROM base.party WHERE id = $1 AND active AND kind IN ('supplier', 'both')", int(supplier))
    if not p:
        raise ana.Error("SUPPLIER_NOT_FOUND", f"fornecedor {supplier} não encontrado ou inativo")
    ana.sql_exec("INSERT INTO finance.payee_link (payee_document, party_id, created_by) VALUES ($1, $2, $3) "
                 "ON CONFLICT (payee_document) DO UPDATE SET party_id = EXCLUDED.party_id, created_by = EXCLUDED.created_by, "
                 "  created_at = now() WHERE finance.payee_link.party_id IS DISTINCT FROM EXCLUDED.party_id",
                 r["payer_document"], p["id"], ana.context.user)
    ids = [x["id"] for x in ana.sql("SELECT id FROM finance.receipt WHERE payer_document = $1 AND direction = 'out' "
                                    "AND status = 'stopped' ORDER BY occurred_at, id", r["payer_document"])]
    result = receipt_rules.identify(ids, ana.context.user)
    ana.log(f"Favorecido {receipt_rules.masked(r['payer_document'])} associado a {p['name']}: {len(ids)} pagamento(s) "
            f"identificado(s) de novo, {result['posted']} baixado(s)", "success", object="party", key=str(p["id"]))
    return {"supplier": p["id"], "receipts": len(ids), **{k: result[k] for k in ("identified", "posted", "stopped")}}


def choose(r, bills):
    ids = sorted({int(b) for b in (bills or [])})
    if not ids:
        raise ana.Error("INVALID_PARAMETER", "escolha ao menos um título")
    found = ana.sql("SELECT id, party_id, document FROM finance.bill WHERE id = ANY($1) AND kind = $2 AND status = 'open'",
                    ids, receipt_rules.KIND[r["direction"]])
    if len(found) != len(ids):
        raise ana.Error("BILL_NOT_OPEN", "algum título não está em aberto")
    if len({b["party_id"] for b in found}) != 1:
        raise ana.Error("INVALID_PARAMETER", "os títulos precisam ser do mesmo cliente ou fornecedor")
    docs = ", ".join(b["document"] for b in found)
    entry = None
    if r["line_id"]:
        line = ana.sql_one("SELECT id, bank_account, posted_on, amount, description FROM finance.bank_statement_line "
                           "WHERE id = $1 AND status = 'open' FOR UPDATE", r["line_id"])
        if not line:
            raise ana.Error("LINE_NOT_OPEN", "a linha do extrato já foi conciliada")
        rows = banking.settle_lines([{"line": line, "bills": ana.sql(
            "SELECT id, kind, amount FROM finance.bill WHERE id = ANY($1) FOR UPDATE", ids)}], "manual", ana.context.user)
        entry = rows[0][1] if rows else None
    status = "posted" if entry else "identified"
    ana.sql_exec("UPDATE finance.receipt SET status = $2, reason = NULL, layer = 'manual', party_id = $3, bill_ids = $4, "
                 "  entry_id = COALESCE($5, entry_id), explanation = $6, recheck = false, updated_at = now() WHERE id = $1",
                 r["id"], status, found[0]["party_id"], ids, entry, f"título(s) {docs} escolhido(s) por {ana.context.user}")
    ana.log(f"{noun(r)} de R$ {Decimal(r['amount']):.2f}: {docs} escolhido(s) — {receipt_rules.STATUS[status]}",
            "success", object="receipt", key=str(r["id"]))
    return {"receipt": r["id"], "status": status, "entry": entry}


def noun(r):
    return "Pagamento" if r["direction"] == "out" else "Recebimento"


def settle_other(r, action, reason):
    entry = None
    paying = r["direction"] == "out"
    left = "deixado como adiantamento ao fornecedor" if paying else "deixado como crédito do cliente"
    if action == "credit":
        if r["party_id"] is None:
            raise ana.Error("RECEIPT_NO_CUSTOMER", "associe quem recebeu a um fornecedor antes de deixar como adiantamento" if paying
                            else "associe o pagador a um cliente antes de deixar como crédito")
        if r["line_id"]:
            line = ana.sql_one("SELECT id, bank_account, posted_on, amount, description FROM finance.bank_statement_line "
                               "WHERE id = $1 AND status = 'open' FOR UPDATE", r["line_id"])
            if line:
                from ana_lib.finance import statement
                kind = receipt_rules.KIND[r["direction"]]
                credits = ana.sql_value("SELECT finance.account_for($1)", banking.CREDIT_FOR[kind][1])
                entry = statement.post_line(line, credits, None, f"{'Adiantamento ao fornecedor' if paying else 'Crédito do cliente'} — {reason}",
                                            "manual", ana.context.user)
                banking.credit_bill(kind, r["party_id"], f"CRED-REC-{r['id']}", Decimal(r["amount"]), entry)
    status = "posted" if action == "credit" else "returned"
    ana.sql_exec("UPDATE finance.receipt SET status = $2, reason = NULL, layer = COALESCE(layer, 'manual'), "
                 "  entry_id = COALESCE($3, entry_id), explanation = $4, recheck = false, updated_at = now() WHERE id = $1",
                 r["id"], status, entry, (f"{left}: " if action == "credit" else "devolvido: ") + reason)
    ana.log(f"{noun(r)} de R$ {Decimal(r['amount']):.2f} {left if action == 'credit' else 'devolvido'}: {reason}",
            "success", object="receipt", key=str(r["id"]))
    given_back = 0
    if action == "returned":
        # The money may have left before the person marked it here: the stopped payments it can be are identified now.
        ids = [x["id"] for x in ana.sql(
            "SELECT id FROM finance.receipt WHERE direction = 'out' AND status = 'stopped' AND amount = $1 "
            "AND (payer_document IS NULL OR payer_document = $2 OR party_id = $3) ORDER BY occurred_at, id",
            r["amount"], r["payer_document"], r["party_id"])]
        given_back = receipt_rules.identify(ids, ana.context.user)["posted"] if ids else 0
    return {"receipt": r["id"], "status": status, "entry": entry, "given_back": given_back}
