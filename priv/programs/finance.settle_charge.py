# ana:description Liquida o título de uma cobrança paga no gateway (idempotente)
# ana:exposed yes
# ana:category Financeiro/Contas a receber e a pagar
"""RF-017-08, RNF-017-02: the same payment event applied twice settles once. Spec 038 (RF-038-07): the money
is not in the bank yet — it is with the gateway until the payout: D gateway receivable (net) + D bank fees
(the gateway's fee) / C the bill's control account. The payout in the statement later clears the gateway
receivable (finance.reconcile). Paying less leaves a residual bill; more becomes a customer credit. A bill
already settled by another path (e.g. the bank statement) only marks the charge as paid."""

import datetime
from decimal import Decimal

from ana_lib.finance import banking, receipt_rules
from ana_lib.docs import pdfs
from ana_lib.util.format import status_text

PARAMS = {
    "external_id": {"type": "str", "required": True, "label": "identificador no gateway"},
    "amount": {"type": "decimal", "label": "valor pago"},
    "fee": {"type": "decimal", "default": 0, "label": "tarifa do gateway"},
    "bank_account": {"type": "str", "default": "CAIXA", "label": "conta que recebe o repasse (informativo)", "lookup": {"program": "finance.lookup", "params": {"kind": "bank_accounts"}}},
    "event_id": {"type": "str", "label": "evento"},
    "paid_on": {"type": "date", "label": "data do pagamento"},
    # Spec 080: who paid and the PIX end-to-end id, when the gateway tells them.
    "end_to_end_id": {"type": "str", "label": "identificador fim a fim (PIX)"},
    "payer_document": {"type": "str", "label": "CPF/CNPJ do pagador"},
    "payer_name": {"type": "str", "label": "nome do pagador"},
    "paid_at": {"type": "datetime", "label": "data e hora do pagamento"},
}


def main(external_id, amount=None, fee=0, bank_account="CAIXA", event_id=None, paid_on=None, end_to_end_id=None,
         payer_document=None, payer_name=None, paid_at=None):
    rows = ana.sql("SELECT c.id, c.status, c.amount, c.bill_id, c.connector, c.method, b.status AS bill_status, b.party_id "
                   "FROM finance.charge c JOIN finance.bill b ON b.id = c.bill_id WHERE c.external_id = $1 "
                   "FOR UPDATE OF c, b", external_id)
    if not rows:
        raise ana.Error("CHARGE_NOT_FOUND", f"cobrança {external_id} não encontrada")
    if len(rows) > 1:
        raise ana.Error("CHARGE_AMBIGUOUS", f"mais de um gateway com a cobrança {external_id}")
    c = rows[0]
    payer = {"end_to_end_id": end_to_end_id, "payer_document": payer_document, "payer_name": payer_name, "paid_at": paid_at,
             "paid_on": paid_on, "amount": amount, "bank_account": bank_account}
    if c["status"] == "paid":
        # The same event again (or another source of the same payment): the same receipt, completed at most.
        receipt(c, payer, None, external_id)
        return {"charge": c["id"], "already_paid": True}
    if c["status"] in ("cancelled", "failed"):
        raise ana.Error("CHARGE_NOT_PAYABLE", f"cobrança {external_id} está {status_text(c['status'])}")
    paid = Decimal(str(amount)) if amount is not None else c["amount"]
    fee = Decimal(str(fee or 0))
    entry = None
    net = paid - fee
    if c["bill_status"] == "open":
        tol = Decimal(banking.policy()["tolerance"])
        bill = banking.bills_by_id([c["bill_id"]])[c["bill_id"]]
        applied, residuals, _, adjustment, excess = banking.allocate([bill], paid, tol)
        entry = ana.sql_value("INSERT INTO finance.journal_entry (entry_date, memo, document, created_by) "
                              "VALUES ($1, $2, $3, $4) RETURNING id", paid_on or datetime.date.today(),
                              f"Pagamento da cobrança {external_id}", f"CHG-{c['id']}", ana.context.user)
        jl = [[entry, "@gateway_receivable", net, 0]] + ([[entry, "@bank_fees", fee, 0]] if fee else [])
        jl += [[entry, b["account"], 0, v] for b, v in applied]
        if adjustment > 0:
            jl.append([entry, "@interest_received", 0, adjustment])
        elif adjustment < 0:
            jl.append([entry, "@bank_fees", -adjustment, 0])
        if excess > 0:
            jl.append([entry, "@customer_credits", 0, excess])
        ana.sql_batch("INSERT INTO finance.journal_line (entry_id, account, debit, credit) VALUES ($1, "
                      "CASE WHEN left($2, 1) = '@' THEN finance.account_for(substr($2, 2)) ELSE $2 END, $3, $4)", jl)
        ana.sql_exec("UPDATE finance.bill SET status = 'settled' WHERE id = $1", c["bill_id"])
        for b, rest in residuals:
            banking.residual(b["id"], rest)
        if excess > 0:
            banking.credit_bill("receivable", c["party_id"], f"CRED-CHG-{c['id']}", excess, entry)
        if banking.policy()["auto_offset"]:
            banking.offset(c["party_id"], ana.context.user)
    ana.sql_exec("UPDATE finance.charge SET status = 'paid', paid_amount = $2, fee = $3, paid_at = now(), event_id = $4, "
                 "entry_id = $5, net = CASE WHEN $5::bigint IS NOT NULL THEN $6::numeric END WHERE id = $1",
                 c["id"], paid, fee, event_id, entry, net)
    if entry is not None:
        pdfs.publish_quietly("receipt", c["bill_id"])   # spec 037: payment receipt
    rid = receipt(c, payer, entry, external_id)
    return {"charge": c["id"], "settled": entry is not None, "entry": entry, "receipt": rid}


def receipt(c, p, entry, external_id):
    """Spec 080 (D1): the payment is a receipt, one per transaction — the PIX end-to-end id when the gateway gives it
    (the statement will bring the same one), else the gateway's id of the charge."""
    when = p["paid_at"] or datetime.datetime.combine(p["paid_on"] or datetime.date.today(), datetime.time(0, 0))
    key = receipt_rules.txn_key(None, end_to_end_id=p["end_to_end_id"], connector=c["connector"], charge_ref=external_id)
    ids = receipt_rules.record([{
        "method": {"pix": "pix", "boleto": "boleto", "card_link": "card"}.get(c["method"], "other"), "txn_key": key,
        "occurred_at": when, "amount": p["amount"] if p["amount"] is not None else c["amount"],
        "bank_account": None, "payer_document": p["payer_document"], "payer_name": p["payer_name"],
        "end_to_end_id": p["end_to_end_id"], "charge_ref": external_id, "source": "gateway", "charge_id": c["id"]}])
    rid = ids[key]
    if entry is not None:
        status, reason, why = "posted", None, f"pela cobrança {external_id} emitida pelo ERP, paga no gateway"
    elif c["status"] == "paid":
        return rid                                    # an event repeated: the receipt already says what happened
    else:
        status, reason, why = "stopped", "already_paid", f"a cobrança {external_id} foi paga, mas o título já estava baixado por outro caminho"
    ana.sql_exec("UPDATE finance.receipt SET status = $2, reason = $3, layer = 'charge', explanation = $4, party_id = $5, "
                 "  bill_ids = ARRAY[$6::bigint], entry_id = $7, recheck = false, updated_at = now() "
                 "WHERE id = $1 AND (status, reason, entry_id) IS DISTINCT FROM ($2, $3, $7)",
                 rid, status, reason, why, c["party_id"], c["bill_id"], entry)
    ana.log(f"Recebimento da cobrança {external_id}: {receipt_rules.STATUS[status]}"
            + (f" — {receipt_rules.REASONS[reason]}" if reason else ""), "success" if status == "posted" else "warning",
            object="receipt", key=str(rid))
    return rid
