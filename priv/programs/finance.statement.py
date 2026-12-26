# ana:description Extrato bancário: regras de lançamento para linhas sem título, transferências entre contas próprias e repasses do gateway
# ana:kind library
"""Spec 038 (RF-038-06, 07). Every statement line ends with an entry: a bill settlement (finance.banking),
a posting rule (fee, IOF, yield…), an own transfer (both lines in one entry) or a gateway payout (the
paid charges leave the gateway receivable). Nothing is just ignored."""

from decimal import Decimal

import ana

CENT = Decimal("0.01")


def post_line(line, account, cost_center, memo, rule, user):
    """Bank against the given account, one entry; the line is matched."""
    bank = ana.sql_value("SELECT account FROM finance.bank_account WHERE code = $1", line["bank_account"])
    amount = Decimal(line["amount"])
    entry = ana.sql_value("INSERT INTO finance.journal_entry (entry_date, memo, document, created_by) VALUES ($1, $2, $3, $4) RETURNING id",
                          line["posted_on"], (memo or line.get("description") or "extrato")[:200], f"EXT-{line['id']}", user)
    ana.sql("SELECT set_config('ana.cost_center', $1, true)", cost_center or "")
    ana.sql_batch("INSERT INTO finance.journal_line (entry_id, account, debit, credit) VALUES ($1, $2, $3, $4)",
                  [[entry, bank, amount, 0], [entry, account, 0, amount]] if amount > 0 else
                  [[entry, account, -amount, 0], [entry, bank, 0, -amount]])
    ana.sql_exec("UPDATE finance.bank_statement_line SET status = 'matched', entry_id = $2, matched_by = $3, matched_at = now(), "
                 "rule = $4 WHERE id = $1", line["id"], entry, user, rule)
    return entry


def post_lines(lines, account, cost_center, memo, rule, user):
    """post_line for many lines at once (spec 080, T-080-10: a mass action): one entry per line, all in three
    statements. Returns {line id: entry}."""
    if not lines:
        return {}
    banks = {r["code"]: r["account"] for r in ana.sql("SELECT code, account FROM finance.bank_account WHERE code = ANY($1)",
                                                       sorted({l["bank_account"] for l in lines}))}
    entries = {e["document"]: e["id"] for e in ana.sql(
        "INSERT INTO finance.journal_entry (entry_date, memo, document, created_by) "
        "SELECT d, m, doc, $4 FROM unnest($1::date[], $2::text[], $3::text[]) AS x(d, m, doc) RETURNING id, document",
        [l["posted_on"] for l in lines], [(memo or l.get("description") or "extrato")[:200] for l in lines],
        [f"EXT-{l['id']}" for l in lines], user)}
    ana.sql("SELECT set_config('ana.cost_center', $1, true)", cost_center or "")
    jl, done = [], {}
    for l in lines:
        entry = done[l["id"]] = entries[f"EXT-{l['id']}"]
        amount = Decimal(l["amount"])
        jl += ([[entry, banks[l["bank_account"]], amount, 0], [entry, account, 0, amount]] if amount > 0 else
               [[entry, account, -amount, 0], [entry, banks[l["bank_account"]], 0, -amount]])
    ana.sql_batch("INSERT INTO finance.journal_line (entry_id, account, debit, credit) VALUES ($1, $2, $3, $4)", jl)
    ana.sql_exec("UPDATE finance.bank_statement_line l SET status = 'matched', entry_id = x.entry, matched_by = $3, "
                 "matched_at = now(), rule = $4 FROM unnest($1::bigint[], $2::bigint[]) AS x(id, entry) "
                 "WHERE l.id = x.id AND l.id = ANY($1)",
                 list(done), list(done.values()), user, rule)
    return done


def apply_rules(bank_account, user, exclude=(), only=None):
    """Open lines that match an active rule (text found in description or document, direction) get their entry."""
    rules = ana.sql("SELECT id, pattern, direction, account, cost_center, memo FROM finance.statement_rule "
                    "WHERE active AND (bank_account IS NULL OR bank_account = $1) ORDER BY priority, id", bank_account)
    if not rules:
        return 0
    lines = ana.sql("SELECT id, bank_account, posted_on, amount, description, document FROM finance.bank_statement_line "
                    "WHERE bank_account = $1 AND status = 'open' AND ($2::bigint[] IS NULL OR id IN (SELECT unnest($2::bigint[]))) "
                    "ORDER BY posted_on, id FOR UPDATE SKIP LOCKED", bank_account, list(only) if only is not None else None)
    n = 0
    for l in lines:
        if l["id"] in exclude:            # a line with a bill candidate waits for a person: rules never steal it
            continue
        text = f"{l['description'] or ''} {l['document'] or ''}".lower()
        for r in rules:
            if r["pattern"].lower() in text and (r["direction"] == "any" or (r["direction"] == "in") == (l["amount"] > 0)):
                post_line(l, r["account"], r["cost_center"], r["memo"] or l["description"], f"rule:{r['id']}", user)
                n += 1
                break
    return n


def own_transfers(user, only=None):
    """A line out of one own account and the same amount into another (±2 days): one entry, both matched.
    only: the lines an import brought — each finds its counterpart by the amount (L-102: the backlog of open lines of
    every account is never read on an import)."""
    if only is None:
        found = ("SELECT o.id AS out_id, i.id AS in_id "
                 "FROM finance.bank_statement_line o JOIN finance.bank_statement_line i ON i.amount = -o.amount "
                 "  AND i.bank_account <> o.bank_account AND i.posted_on BETWEEN o.posted_on - 2 AND o.posted_on + 2 "
                 "WHERE o.status = 'open' AND i.status = 'open' AND o.amount < 0")
    else:
        found = ("WITH n AS (SELECT id, bank_account, posted_on, amount FROM finance.bank_statement_line "
                 "           WHERE id = ANY($1::bigint[]) AND status = 'open') "
                 "SELECT o.id AS out_id, i.id AS in_id FROM n o JOIN finance.bank_statement_line i ON i.status = 'open' "
                 "  AND i.amount = -o.amount AND i.bank_account <> o.bank_account "
                 "  AND i.posted_on BETWEEN o.posted_on - 2 AND o.posted_on + 2 WHERE o.amount < 0 "
                 "UNION "
                 "SELECT o.id, i.id FROM n i JOIN finance.bank_statement_line o ON o.status = 'open' "
                 "  AND o.amount = -i.amount AND o.bank_account <> i.bank_account "
                 "  AND o.posted_on BETWEEN i.posted_on - 2 AND i.posted_on + 2 WHERE i.amount > 0")
    # The only text spliced into the SQL is one of the two constant searches above, never a value received.
    # ana:lint-ok dynamic_sql — one of two constant searches
    pairs = ana.sql(
        "WITH p AS (" + found + ") "
        "SELECT o.id AS out_id, i.id AS in_id, o.amount AS out_amount, i.amount AS in_amount, o.posted_on AS out_day, "
        "  i.posted_on AS in_day, o.bank_account AS out_bank, i.bank_account AS in_bank, "
        "  (SELECT account FROM finance.bank_account WHERE code = o.bank_account) AS out_ledger, "
        "  (SELECT account FROM finance.bank_account WHERE code = i.bank_account) AS in_ledger "
        "FROM p JOIN finance.bank_statement_line o ON o.id = p.out_id JOIN finance.bank_statement_line i ON i.id = p.in_id "
        "ORDER BY o.posted_on, o.id", *([] if only is None else [list(only)]))
    used, n = set(), 0
    for p in pairs:
        if p["out_id"] in used or p["in_id"] in used:
            continue
        # Only unambiguous pairs: one candidate on each side.
        alt = [x for x in pairs if (x["out_id"] == p["out_id"] or x["in_id"] == p["in_id"]) and x is not p
               and x["out_id"] not in used and x["in_id"] not in used]
        if alt:
            continue
        amount = -Decimal(p["out_amount"])
        entry = ana.sql_value("INSERT INTO finance.journal_entry (entry_date, memo, document, created_by) VALUES ($1, $2, $3, $4) RETURNING id",
                              p["in_day"], f"Transferência entre contas {p['out_bank']} → {p['in_bank']}", f"TRF-{p['out_id']}-{p['in_id']}", user)
        ana.sql_batch("INSERT INTO finance.journal_line (entry_id, account, debit, credit) VALUES ($1, $2, $3, $4)",
                      [[entry, p["in_ledger"], amount, 0], [entry, p["out_ledger"], 0, amount]])
        ana.sql_exec("UPDATE finance.bank_statement_line SET status = 'matched', entry_id = $2, matched_by = $3, matched_at = now(), "
                     "rule = 'transfer' WHERE id = ANY($1)", [p["out_id"], p["in_id"]], entry, user)
        used |= {p["out_id"], p["in_id"]}
        n += 1
    return n


def _fit(line, free):
    """Which pending credits one statement line is: all of the line's date (the usual daily credit), else exactly one
    with that net up to the date, else the oldest ones in a row. None when nothing fits."""
    amount = Decimal(line["amount"])
    same_day = [p for p in free if p["credit_date"] == line["posted_on"]]
    if same_day and abs(sum(Decimal(p["net"]) for p in same_day) - amount) < CENT:
        return same_day
    single = [p for p in free if abs(Decimal(p["net"]) - amount) < CENT]
    if len(single) == 1:
        return single
    total, run = Decimal(0), []
    for p in free:
        total += Decimal(p["net"])
        run.append(p)
        if abs(total - amount) < CENT:
            return run
        if total > amount:
            return None
    return None


def _credit_lines(bank_account, pending, only, transit_key, rule, what, user):
    """Posts each statement line that is the credit of some pending items (D bank / C transit) and returns
    [(item, line id)]."""
    lines = ana.sql("SELECT id, bank_account, posted_on, amount, description FROM finance.bank_statement_line "
                    "WHERE bank_account = $1 AND status = 'open' AND amount > 0 AND posted_on >= $2 "
                    "AND ($3::bigint[] IS NULL OR id IN (SELECT unnest($3::bigint[]))) ORDER BY posted_on, id FOR UPDATE SKIP LOCKED",
                    bank_account, min(p["credit_date"] for p in pending), list(only) if only is not None else None)
    transit = ana.sql_value("SELECT finance.account_for($1)", transit_key)
    taken, out = set(), []
    for l in lines:
        free = [p for p in pending if p["key"] not in taken and p["credit_date"] <= l["posted_on"]]
        take = _fit(l, free)
        if not take:
            continue
        post_line(l, transit, None, f"Crédito de {len(take)} {what} — {l['description'] or ''}"[:200], rule, user)
        taken.update(p["key"] for p in take)
        out += [(p, l["id"]) for p in take]
    return out


def collection_payouts(bank_account, user, only=None):
    """Spec 080 fase 2 (T-080-08): the bank's credit of paid boletos — one line with the sum of the nets of one credit
    date, or one line per boleto — clears "boletos liquidados a creditar": D bank / C transit; the receipts point to the
    line. A placeholder receipt the statement made of that line before the file came (money of unknown origin) is
    dropped by the line's trigger (finance.receipt_follow_line): the line is a movement."""
    # Only what settled against the transit account (posted by the file, not by a statement line): the same set the
    # reconciliation of "boletos liquidados a creditar" counts (finance.reconciliation).
    pending = ana.sql("SELECT id AS key, net, credit_date FROM finance.receipt WHERE bank_account = $1 AND status = 'posted' "
                      "AND net IS NOT NULL AND payout_line_id IS NULL AND method = 'boleto' AND line_id IS NULL "
                      "AND entry_id IS NOT NULL ORDER BY credit_date, id", bank_account)
    if not pending:
        return 0
    done = _credit_lines(bank_account, pending, only, "collection_receivable", "collection", "boleto(s) pago(s)", user)
    if done:
        ana.sql_exec("UPDATE finance.receipt r SET payout_line_id = x.line, updated_at = now() "
                     "FROM unnest($1::bigint[], $2::bigint[]) AS x(id, line) WHERE r.id = x.id AND r.id = ANY($1)",
                     [p["key"] for p, _ in done], [lid for _, lid in done])
    return len({lid for _, lid in done})


def card_payouts(bank_account, user, only=None):
    """Spec 080 fase 2 (T-080-08b): the acquirer's credit of card sales — usually one line per day with the sum of the
    installments due that day — clears "cartões a receber": D bank / C transit; each installment points to the line.
    The same set the reconciliation of "cartões a receber" counts: installments of posted receipts not yet credited."""
    pending = ana.sql("SELECT c.receipt_id, c.installment, c.net, c.credit_date FROM finance.receipt_credit c "
                      "JOIN finance.receipt r ON r.id = c.receipt_id "
                      "WHERE r.bank_account = $1 AND r.status = 'posted' AND r.entry_id IS NOT NULL AND c.payout_line_id IS NULL "
                      "ORDER BY c.credit_date, c.receipt_id, c.installment", bank_account)
    if not pending:
        return 0
    for p in pending:
        p["key"] = (p["receipt_id"], p["installment"])
    done = _credit_lines(bank_account, pending, only, "card_receivable", "card", "parcela(s) de cartão", user)
    if done:
        ana.sql_exec("UPDATE finance.receipt_credit c SET payout_line_id = x.line "
                     "FROM unnest($1::bigint[], $2::smallint[], $3::bigint[]) AS x(receipt, installment, line) "
                     "WHERE c.receipt_id = x.receipt AND c.installment = x.installment AND c.receipt_id = ANY($1)",
                     [p["receipt_id"] for p, _ in done], [p["installment"] for p, _ in done], [lid for _, lid in done])
    return len({lid for _, lid in done})


def gateway_payouts(bank_account, user, only=None):
    """A payout (money in) equal to the net of the oldest paid charges of one gateway not yet paid out, up to its date:
    D bank / C gateway receivable; the charges point to the line. Two gateways that fit the same line: a person decides."""
    lines = ana.sql("SELECT id, bank_account, posted_on, amount, description FROM finance.bank_statement_line "
                    "WHERE bank_account = $1 AND status = 'open' AND amount > 0 AND ($2::bigint[] IS NULL OR id IN (SELECT unnest($2::bigint[]))) "
                    "ORDER BY posted_on, id FOR UPDATE SKIP LOCKED", bank_account, list(only) if only is not None else None)
    if not lines:
        return 0
    pending = ana.sql("SELECT id, connector, net, paid_at::date AS day FROM finance.charge WHERE status = 'paid' AND payout_line_id IS NULL "
                      "AND net IS NOT NULL ORDER BY connector, paid_at, id")
    if not pending:
        return 0
    # A payout is the sum of consecutive pending charges of one gateway: lines whose amount is no such sum are not
    # payouts (spec 042 — cost no longer lines × charges; the exact test below is unchanged for the rest).
    top = max(Decimal(l["amount"]) for l in lines)
    sums = set()
    for conn in {c["connector"] for c in pending}:
        nets = [Decimal(c["net"]) for c in pending if c["connector"] == conn]
        for i in range(len(nets)):
            total = Decimal(0)
            for v in nets[i:]:
                total += v
                if total > top + CENT:
                    break
                sums.add(total.quantize(CENT))
    lines = [l for l in lines if Decimal(l["amount"]).quantize(CENT) in sums]
    connectors = sorted({c["connector"] for c in pending})
    taken, n = set(), 0
    for l in lines:
        amount = Decimal(l["amount"])
        fits = []
        for conn in connectors:
            total, take = Decimal(0), []
            for c in pending:
                if c["connector"] != conn or c["id"] in taken or c["day"] > l["posted_on"]:
                    continue
                total += Decimal(c["net"])
                take.append(c["id"])
                if abs(total - amount) < CENT:
                    fits.append((conn, take))
                    break
                if total > amount:
                    break
        if len(fits) != 1:
            continue
        conn, take = fits[0]
        post_line(l, ana.sql_value("SELECT finance.account_for('gateway_receivable')"), None,
                  f"Repasse do gateway {conn} ({len(take)} cobrança(s))", "gateway", user)
        ana.sql_exec("UPDATE finance.charge SET payout_line_id = $2 WHERE id = ANY($1)", take, l["id"])
        taken.update(take)
        n += 1
    return n
