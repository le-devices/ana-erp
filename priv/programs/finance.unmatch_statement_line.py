# ana:description Desfaz a conciliação de uma linha do extrato (estorna o lançamento e reabre os títulos)
# ana:exposed yes
# ana:category Financeiro/Conciliação bancária
"""RF-017-07. The settlement entry is reversed (never deleted); a line only linked to a
gateway payment just loses the link; what a payout line cleared waits for the credit again. An entry that reconciled two
lines (own transfer, a receipt given back) is undone for both: neither stays reconciled with a reversed entry."""

PARAMS = {
    "line": {"type": "int", "required": True, "label": "linha do extrato"},
    "reason": {"type": "str", "required": True, "label": "motivo"},
}


def main(line, reason):
    l = ana.sql_one("SELECT id, status, entry_id FROM finance.bank_statement_line WHERE id = $1 FOR UPDATE", line)
    if not l or l["status"] == "open":
        raise ana.Error("LINE_NOT_MATCHED", f"linha {line} não está conciliada")
    document = ana.sql_value("SELECT document FROM finance.journal_entry WHERE id = $1", l["entry_id"]) if l["entry_id"] else None
    pair = [line]
    if (document or "").startswith(("TRF-", "DEVR-")):
        pair = [x["id"] for x in ana.sql("SELECT id FROM finance.bank_statement_line WHERE entry_id = $1 ORDER BY id FOR UPDATE",
                                         l["entry_id"])]
    own = document == f"EXT-{line}" or len(pair) > 1
    if own:
        rev = ana.sql_value("INSERT INTO finance.journal_entry (memo, document, created_by) VALUES ($1, $2, $3) RETURNING id",
                            f"Estorno de conciliação: {reason}"[:200], f"{document}-REV", ana.context.user)
        ana.sql_exec("INSERT INTO finance.journal_line (entry_id, account, debit, credit, cost_center) "
                     "SELECT $2, account, credit, debit, cost_center FROM finance.journal_line WHERE entry_id = $1",
                     l["entry_id"], rev)
        ana.sql_exec("UPDATE finance.bill SET status = 'open' WHERE id IN (SELECT bill_id FROM finance.bank_match "
                     "WHERE line_id = $1) AND status = 'settled'", line)
    ana.sql_exec("DELETE FROM finance.bank_match WHERE line_id = $1", line)
    # The line was a payout (gateway, boletos, card installments): with its entry reversed, what it cleared waits for
    # the credit again — the next reconciliation finds it (L-080).
    ana.sql_exec("UPDATE finance.charge SET payout_line_id = NULL WHERE payout_line_id = $1", line)
    ana.sql_exec("UPDATE finance.receipt SET payout_line_id = NULL, updated_at = now() WHERE payout_line_id = $1", line)
    ana.sql_exec("UPDATE finance.receipt_credit SET payout_line_id = NULL WHERE payout_line_id = $1", line)
    ana.sql_exec("UPDATE finance.bank_statement_line SET status = 'open', entry_id = NULL, matched_by = NULL, "
                 "matched_at = NULL, rule = NULL WHERE id = ANY($1)", pair)
    return {"line": line, "status": "open", "reversed": bool(own), "lines": pair}
