# ana:description Recebimentos identificados: registro único por transação, identificação em camadas e baixa
# ana:kind library
"""Spec 080. A receipt is one transaction (D1): arriving again (a repeated webhook, the statement after the gateway)
completes the same record and writes nothing when nothing changed (P15). Identification runs by sets, in layers (D3):
1. the charge issued by the ERP (certain);
2. the payer's CPF/CNPJ — the customer's own record or a payer link (RF-080-04) — and that customer's open bills;
3. the bill's document in the statement text, with the same amount;
4. amount and date within the tolerance.
What is not identified stops with a reason of a closed list (D2), and the screen offers the action that resolves it.
Posting uses the same settlement as the reconciliation (finance.banking.settle_lines): no second way of settling.
Fase 2 (T-080-09, RF-080-08): the money the company pays is the same record with direction 'out' — the payer_* columns
hold who received it (the payee), the bills are the payable ones, and a payment that gives back a receipt marked as
returned settles against that receipt's own line."""

import datetime
from decimal import Decimal

import ana
from ana_lib.finance import banking

FIELDS = ["method", "txn_key", "occurred_at", "amount", "bank_account", "payer_document", "payer_name", "payer_bank",
          "end_to_end_id", "charge_ref", "our_number", "auth_code", "source", "line_id", "charge_id",
          "reference", "fee", "net", "credit_date", "interest", "discount", "direction"]
REASONS = {
    "payer_unknown": "pagador não encontrado",
    "customer_blocked": "cliente bloqueado",
    "no_bill": "nenhum título em aberto do cliente",
    "ambiguous": "mais de um título possível",
    "amount_differs": "valor diferente do título",
    "already_paid": "título já pago",
}
# The same closed list, in the words of a payment made by the company (direction 'out').
REASONS_OUT = {**REASONS, "payer_unknown": "favorecido não encontrado", "no_bill": "nenhum título a pagar em aberto"}
KIND = {"in": "receivable", "out": "payable"}
STATUS = {"identified": "identificado", "posted": "lançado", "stopped": "parado", "returned": "devolvido"}
METHODS = {"pix": "PIX", "boleto": "boleto", "card": "cartão", "transfer": "TED/DOC", "deposit": "depósito", "other": "outro"}
# Spec 080 fase 2 (T-080-08): what a return file brings before the money settles against a transit account, cleared by
# the bank's credit in the statement (finance.statement.collection_payouts).
TRANSIT = {"boleto": "collection_receivable", "card": "card_receivable"}
# What the bank or the acquirer kept of the payment (paid minus net).
FEE_ACCOUNT = {"boleto": "bank_fees", "card": "card_fees"}
LAYERS = {"charge": "cobrança emitida pelo ERP", "payer": "documento do pagador", "document": "documento do título no extrato",
          "amount_date": "valor e data", "manual": "escolha manual", "refund": "devolução de um recebimento"}
TOLERANCE_DAYS = 3


def reason_text(direction, reason):
    return (REASONS_OUT if direction == "out" else REASONS)[reason]


def doc_key(d):
    """The key of a CPF/CNPJ (numeric or alphanumeric): letters and digits, upper case — as finance.doc_key in SQL."""
    k = "".join(ch for ch in str(d or "") if ch.isalnum()).upper()
    return k or None


def masked(doc):
    """D8: a CPF is personal data — shown as ***.456.789-** in logs and to who does not handle finance."""
    k = doc_key(doc)
    if not k:
        return ""
    if len(k) == 11:
        return f"***.{k[3:6]}.{k[6:9]}-**"
    if len(k) == 14:
        return f"{k[:2]}.{k[2:5]}.{k[5:8]}/{k[8:12]}-{k[12:]}"
    return k[:3] + "***"


def txn_key(method, end_to_end_id=None, connector=None, charge_ref=None, our_number=None, auth_code=None,
            bank_account=None, line_key=None, acquirer=None, sale_id=None, sold_on=None, direction="in"):
    """The transaction's own identity (D1), the strongest one it has."""
    if end_to_end_id and direction == "out":
        # A PIX between two accounts of the company has one end-to-end id and two sides: the money that left is not
        # the money that came in.
        return f"out:pix:{str(end_to_end_id).strip()}"
    if end_to_end_id:
        return f"pix:{str(end_to_end_id).strip()}"
    if charge_ref and connector:
        return f"charge:{connector}:{str(charge_ref).strip()}"
    if our_number:
        # The bank numbers its boletos per account (agreement): the same "nosso número" in two banks is two boletos.
        return f"boleto:{bank_account}:{str(our_number).strip()}" if bank_account else f"boleto:{str(our_number).strip()}"
    if acquirer and sale_id and sold_on:
        # The acquirer's id of the sale (NSU, TID) repeats across days and terminals: with the date, per acquirer.
        return f"card:{acquirer}:{sold_on:%Y%m%d}:{str(sale_id).strip()}"
    if auth_code:
        return f"card:{str(auth_code).strip()}"
    if line_key and bank_account:
        return f"line:{bank_account}:{line_key}"
    raise ana.Error("RECEIPT_KEY", "o recebimento não tem identificador da transação nem linha de extrato")


SYNC_LIMIT = 500   # receipts identified inside the request that brought them; more go to the core's worker in batches


def record(items, recheck=False):
    """Creates or completes receipts (one per txn_key). Returns {txn_key: id}. A receipt that arrives again only fills
    what it lacked (payer, identifiers, line, charge, a new source) — and is not written when nothing is new.
    `recheck`: the new ones are born marked for the worker (a large import is identified in the background)."""
    if not items:
        return {}
    cols = {f: [] for f in FIELDS}
    for it in items:
        for f in FIELDS:
            v = it.get(f)
            if f == "payer_document":
                v = doc_key(v)
            elif f == "direction":
                v = v or "in"
            cols[f].append(v)
    ana.sql_exec(
        "INSERT INTO finance.receipt AS r (method, txn_key, occurred_at, amount, bank_account, payer_document, payer_name, "
        "  payer_bank, end_to_end_id, charge_ref, our_number, auth_code, sources, line_id, charge_id, reference, fee, net, "
        "  credit_date, interest, discount, direction, status, reason, explanation, recheck) "
        "SELECT x.method, x.txn_key, x.occurred_at, x.amount, x.bank_account, x.payer_document, left(x.payer_name, 200), "
        "  left(x.payer_bank, 100), x.e2e, x.charge_ref, x.our_number, x.auth, ARRAY[x.source], x.line_id, x.charge_id, "
        "  left(x.reference, 60), x.fee, x.net, x.credit_date, x.interest, x.discount, x.direction, 'stopped', "
        "  'payer_unknown', 'aguardando identificação', $23::boolean "
        "FROM unnest($1::text[], $2::text[], $3::timestamptz[], $4::numeric[], $5::text[], $6::text[], $7::text[], $8::text[], "
        "  $9::text[], $10::text[], $11::text[], $12::text[], $13::text[], $14::bigint[], $15::bigint[], $16::text[], "
        "  $17::numeric[], $18::numeric[], $19::date[], $20::numeric[], $21::numeric[], $22::text[]) "
        "  AS x(method, txn_key, occurred_at, amount, bank_account, payer_document, payer_name, payer_bank, e2e, charge_ref, "
        "       our_number, auth, source, line_id, charge_id, reference, fee, net, credit_date, interest, discount, direction) "
        "ON CONFLICT (txn_key) DO UPDATE SET "
        "  payer_document = COALESCE(r.payer_document, EXCLUDED.payer_document), "
        "  payer_name = COALESCE(r.payer_name, EXCLUDED.payer_name), payer_bank = COALESCE(r.payer_bank, EXCLUDED.payer_bank), "
        "  end_to_end_id = COALESCE(r.end_to_end_id, EXCLUDED.end_to_end_id), charge_ref = COALESCE(r.charge_ref, EXCLUDED.charge_ref), "
        "  our_number = COALESCE(r.our_number, EXCLUDED.our_number), auth_code = COALESCE(r.auth_code, EXCLUDED.auth_code), "
        "  bank_account = COALESCE(r.bank_account, EXCLUDED.bank_account), line_id = COALESCE(r.line_id, EXCLUDED.line_id), "
        "  charge_id = COALESCE(r.charge_id, EXCLUDED.charge_id), reference = COALESCE(r.reference, EXCLUDED.reference), "
        "  fee = COALESCE(r.fee, EXCLUDED.fee), net = COALESCE(r.net, EXCLUDED.net), "
        "  credit_date = COALESCE(r.credit_date, EXCLUDED.credit_date), interest = COALESCE(r.interest, EXCLUDED.interest), "
        "  discount = COALESCE(r.discount, EXCLUDED.discount), "
        "  sources = CASE WHEN EXCLUDED.sources[1] = ANY (r.sources) THEN r.sources ELSE r.sources || EXCLUDED.sources END, "
        "  recheck = r.recheck OR (r.status = 'stopped' AND (r.payer_document IS NULL AND EXCLUDED.payer_document IS NOT NULL "
        "            OR r.charge_ref IS NULL AND EXCLUDED.charge_ref IS NOT NULL "
        "            OR r.reference IS NULL AND EXCLUDED.reference IS NOT NULL)), "
        "  updated_at = now() "
        # Nothing new → no write (a repeated webhook costs one index probe).
        "WHERE (r.payer_document IS NULL AND EXCLUDED.payer_document IS NOT NULL) "
        "   OR (r.payer_name IS NULL AND EXCLUDED.payer_name IS NOT NULL) OR (r.payer_bank IS NULL AND EXCLUDED.payer_bank IS NOT NULL) "
        "   OR (r.end_to_end_id IS NULL AND EXCLUDED.end_to_end_id IS NOT NULL) "
        "   OR (r.charge_ref IS NULL AND EXCLUDED.charge_ref IS NOT NULL) OR (r.our_number IS NULL AND EXCLUDED.our_number IS NOT NULL) "
        "   OR (r.auth_code IS NULL AND EXCLUDED.auth_code IS NOT NULL) "
        "   OR (r.bank_account IS NULL AND EXCLUDED.bank_account IS NOT NULL) "
        "   OR (r.line_id IS NULL AND EXCLUDED.line_id IS NOT NULL) OR (r.charge_id IS NULL AND EXCLUDED.charge_id IS NOT NULL) "
        "   OR (r.reference IS NULL AND EXCLUDED.reference IS NOT NULL) OR (r.fee IS NULL AND EXCLUDED.fee IS NOT NULL) "
        "   OR (r.net IS NULL AND EXCLUDED.net IS NOT NULL) OR (r.credit_date IS NULL AND EXCLUDED.credit_date IS NOT NULL) "
        "   OR (r.interest IS NULL AND EXCLUDED.interest IS NOT NULL) OR (r.discount IS NULL AND EXCLUDED.discount IS NOT NULL) "
        "   OR NOT (EXCLUDED.sources[1] = ANY (r.sources))",
        *[cols[f] for f in FIELDS], bool(recheck))
    return {r["txn_key"]: r["id"] for r in ana.sql(
        "SELECT id, txn_key FROM finance.receipt WHERE txn_key = ANY($1)", sorted({k for k in cols["txn_key"]}))}


def _bills_open_of(parties, kind):
    """The open bills of these parties, by party. The kind is a literal in each query (L-008): the partial indexes of
    the open bills to receive and to pay serve it."""
    if not parties:
        return {}
    if kind == "receivable":
        rows = ana.sql("SELECT id, party_id, document, amount, due_date FROM finance.bill "
                       "WHERE kind = 'receivable' AND status = 'open' AND NOT fiscal_hold AND party_id = ANY($1)", sorted(parties))
    else:
        rows = ana.sql("SELECT id, party_id, document, amount, due_date FROM finance.bill "
                       "WHERE kind = 'payable' AND status = 'open' AND NOT fiscal_hold AND party_id = ANY($1)", sorted(parties))
    out = {}
    for b in rows:
        out.setdefault(b["party_id"], []).append(b)
    return out


def _context(rs, direction):
    """What the layers need to decide the receipts of one direction, read in sets (never receipt by receipt)."""
    kind = KIND[direction]
    # Layer 1: the charge (by its external id, or the charge already linked).
    charges = {}
    refs = sorted({r["charge_ref"] for r in rs if r["charge_ref"]})
    cids = sorted({r["charge_id"] for r in rs if r["charge_id"]})
    if direction == "in" and (refs or cids):
        for c in ana.sql("SELECT c.id, c.external_id, c.bill_id, c.status, b.status AS bill_status, b.party_id "
                         "FROM finance.charge c JOIN finance.bill b ON b.id = c.bill_id "
                         "WHERE c.external_id = ANY($1) OR c.id = ANY($2)", refs, cids):
            charges[("id", c["id"])] = c
            charges[("ref", c["external_id"])] = c
    # Layer 2: the document of who paid (or was paid) → the party (own record or a link; each direction has its own
    # links: who pays for a customer is not who receives for a supplier).
    docs = sorted({r["payer_document"] for r in rs if r["payer_document"]})
    by_doc = {}
    if docs:
        for p in ana.sql("SELECT finance.doc_key(tax_id) AS doc, id, name FROM base.party "
                         "WHERE finance.doc_key(tax_id) = ANY($1) AND active", docs):
            by_doc[p["doc"]] = (p["id"], p["name"], "cadastro")
        links = ana.sql("SELECT l.payer_document AS doc, p.id, p.name FROM finance.payer_link l "
                        "JOIN base.party p ON p.id = l.party_id WHERE l.payer_document = ANY($1)", docs) if direction == "in" else \
            ana.sql("SELECT l.payee_document AS doc, p.id, p.name FROM finance.payee_link l "
                    "JOIN base.party p ON p.id = l.party_id WHERE l.payee_document = ANY($1)", docs)
        for p in links:
            by_doc.setdefault(p["doc"], (p["id"], p["name"], "associação"))
    # Layer 1b: the document the company gave the charge ("seu número" of the boleto), when the return file brings it —
    # the bill with that document, open, whatever the amount (a boleto paid late carries interest).
    refs = sorted({r["reference"] for r in rs if r["reference"]}) if direction == "in" else []
    by_ref = {}
    if refs:
        for b in ana.sql("SELECT b.id, b.party_id, b.document, b.amount, b.due_date, p.name FROM finance.bill b "
                         "JOIN base.party p ON p.id = b.party_id "
                         "WHERE b.kind = 'receivable' AND b.status = 'open' AND NOT b.fiscal_hold AND b.document = ANY($1)", refs):
            by_ref.setdefault(b["document"], []).append(b)
    parties = ({v[0] for v in by_doc.values()} | {c["party_id"] for c in charges.values()}
               | {b["party_id"] for bs in by_ref.values() for b in bs})
    # A credit block (spec 031) stops selling to a customer; it never stops recognizing what the company already paid.
    blocked = {b["party_id"] for b in ana.sql(
        "SELECT DISTINCT party_id FROM finance.credit_block WHERE released_at IS NULL AND (until IS NULL OR until >= current_date) "
        "AND party_id = ANY($1)", sorted(parties))} if parties and direction == "in" else set()
    # Layers 3 and 4 for the receipts without a payer: open bills with the same amount.
    amounts = sorted({r["amount"] for r in rs if not (r["payer_document"] and r["payer_document"] in by_doc)})
    same_amount = {}
    if amounts:
        for b in ana.sql("SELECT b.id, b.party_id, b.document, b.amount, b.due_date, p.name FROM finance.bill b "
                         "JOIN base.party p ON p.id = b.party_id "
                         "WHERE b.kind = $2 AND b.status = 'open' AND NOT b.fiscal_hold AND b.amount = ANY($1::numeric[])", amounts, kind):
            same_amount.setdefault(b["amount"], []).append(b)
    # What was received and marked "returned", still open in the statement: the payment that gives it back.
    returned = {}
    if direction == "out":
        for x in ana.sql("SELECT r.id, r.amount, r.payer_document, r.party_id, p.name, l.posted_on FROM finance.receipt r "
                         "JOIN finance.bank_statement_line l ON l.id = r.line_id LEFT JOIN base.party p ON p.id = r.party_id "
                         "WHERE r.status = 'returned' AND r.direction = 'in' AND l.status = 'open' AND r.amount = ANY($1::numeric[]) "
                         "ORDER BY l.posted_on, r.id", sorted({r["amount"] for r in rs})):
            returned.setdefault(x["amount"], []).append(x)
    return {"charges": charges, "by_doc": by_doc, "by_ref": by_ref, "blocked": blocked, "same_amount": same_amount,
            "open_of": _bills_open_of(parties, kind), "returned": returned}


def identify(ids, user, post=True):
    """Identifies the receipts `ids` (locked, skipping the ones another node holds) and posts the identified ones that
    have a statement line. Returns {"identified", "posted", "stopped": {reason: n}, "receipts": [...]}."""
    rs = ana.sql(
        "SELECT r.id, r.amount, r.occurred_at, r.payer_document, r.payer_name, r.charge_ref, r.charge_id, r.line_id, r.status, "
        "  r.bank_account, r.method, r.reference, r.fee, r.net, r.interest, r.discount, r.sources, r.direction, "
        "  l.description, "
        "  l.document AS line_document, "
        "  l.status AS line_status, "
        "  l.posted_on, l.bank_account AS line_account "
        "FROM finance.receipt r LEFT JOIN finance.bank_statement_line l ON l.id = r.line_id "
        "WHERE r.id = ANY($1) AND r.status IN ('stopped', 'identified') ORDER BY r.occurred_at, r.id "
        "FOR UPDATE OF r SKIP LOCKED", sorted(set(ids)))
    if not rs:
        return {"identified": 0, "posted": 0, "stopped": {}, "receipts": []}
    tol = Decimal(banking.policy()["tolerance"])
    ctx = {d: _context([r for r in rs if r["direction"] == d], d) for d in sorted({r["direction"] for r in rs})}
    names = {}
    used, given_back = set(), set()
    out, updates = [], []
    for r in rs:
        day = r["posted_on"] or r["occurred_at"].date()
        c = ctx[r["direction"]]
        verdict = _refund(r, day, c, given_back) or _decide(r, day, c["charges"], c["by_doc"], c["blocked"], c["open_of"],
                                                            c["same_amount"], used, tol, c["by_ref"])
        if verdict["status"] == "identified":
            used.update(verdict.get("bill_ids") or [])
        if verdict.get("party_name"):
            names[verdict.get("party_id")] = verdict["party_name"]
        out.append({**verdict, "id": r["id"], "row": r})
    ready = [v for v in out if v["status"] == "identified" and v["row"]["line_id"] and v["row"]["line_status"] == "open"]
    posted = _post([v for v in ready if v["layer"] != "refund"], user) if post else {}
    if post:
        posted.update(_post_refunds([v for v in ready if v["layer"] == "refund"], user))
        # A return file's receipt has no statement line yet: settled against the transit account (T-080-08).
        posted.update(_post_transit([v for v in out if v["status"] == "identified" and not v["row"]["line_id"]
                                     and v["row"]["method"] in TRANSIT and "return_file" in (v["row"]["sources"] or [])],
                                    user))
    for v in out:
        status = "posted" if v["id"] in posted else v["status"]
        updates.append([v["id"], status, v.get("reason"), v.get("layer"), v["explanation"][:500], v.get("party_id"),
                        v.get("bill_ids") or None, posted.get(v["id"])])
        _log(v, status)
    ana.sql_exec(
        "UPDATE finance.receipt r SET status = x.status, reason = x.reason, layer = x.layer, explanation = x.explanation, "
        "  party_id = x.party_id, bill_ids = x.bill_ids, entry_id = COALESCE(x.entry_id, r.entry_id), recheck = false, "
        "  updated_at = now() "
        "FROM (SELECT * FROM unnest($1::bigint[], $2::text[], $3::text[], $4::text[], $5::text[], $6::int[], $7::text[], $8::bigint[]) "
        "      AS u(id, status, reason, layer, explanation, party_id, bills, entry_id)) AS y "
        "CROSS JOIN LATERAL (SELECT y.status, y.reason, y.layer, y.explanation, y.party_id, "
        "  CASE WHEN y.bills IS NULL THEN NULL ELSE string_to_array(y.bills, ',')::bigint[] END AS bill_ids, y.entry_id) AS x "
        "WHERE r.id = y.id AND r.id = ANY($1) AND (r.status, r.reason, r.layer, r.explanation, r.party_id, r.bill_ids, r.recheck, r.entry_id) "
        "  IS DISTINCT FROM (x.status, x.reason, x.layer, x.explanation, x.party_id, x.bill_ids, false, COALESCE(x.entry_id, r.entry_id))",
        [u[0] for u in updates], [u[1] for u in updates], [u[2] for u in updates], [u[3] for u in updates],
        [u[4] for u in updates], [u[5] for u in updates],
        [",".join(str(b) for b in u[6]) if u[6] else None for u in updates], [u[7] for u in updates])
    stopped = {}
    for u in updates:
        if u[1] == "stopped":
            stopped[u[2]] = stopped.get(u[2], 0) + 1
    return {"identified": sum(1 for u in updates if u[1] == "identified"), "posted": len(posted), "stopped": stopped,
            "receipts": [{"id": u[0], "status": u[1], "reason": u[2]} for u in updates]}


def _refund(r, day, c, given_back):
    """T-080-09: the money the company gives back — a receipt marked "returned" (D2) whose line is still open, with the
    same amount and the same person; without the payee's document, only when nothing else has this amount."""
    if r["direction"] != "out":
        return None
    doc = r["payer_document"]
    party = c["by_doc"].get(doc, (None,))[0] if doc else None
    free = [x for x in c["returned"].get(r["amount"], []) if x["id"] not in given_back and x["posted_on"] <= day]
    if doc:
        free = [x for x in free if x["payer_document"] == doc or (party and x["party_id"] == party)]
    elif len(free) != 1 or c["same_amount"].get(r["amount"]):
        return None
    if not free:
        return None
    given_back.add(free[0]["id"])
    return {"status": "identified", "layer": "refund", "party_id": free[0]["party_id"], "party_name": free[0]["name"],
            "refund_of": free[0]["id"],
            "explanation": f"devolução do recebimento de {free[0]['posted_on']:%d/%m/%Y} marcado como devolvido"
                           + (f" ({free[0]['name']})" if free[0]["name"] else "")}


def _decide(r, day, charges, by_doc, blocked, open_of, same_amount, used, tol, by_ref=None):
    amount = Decimal(r["amount"])
    out = r["direction"] == "out"
    # 1. The charge issued by the ERP: certain, even when another customer paid the same amount that day (CA-080-03).
    c = charges.get(("id", r["charge_id"])) or charges.get(("ref", r["charge_ref"]))
    if c:
        if c["bill_status"] != "open" or c["status"] == "paid":
            return {"status": "stopped", "reason": "already_paid", "layer": "charge", "party_id": c["party_id"],
                    "bill_ids": [c["bill_id"]], "explanation": f"a cobrança {c['external_id']} já foi paga e o título baixado"}
        if c["party_id"] in blocked:
            return _blocked(c["party_id"], "charge")
        return {"status": "identified", "layer": "charge", "party_id": c["party_id"], "bill_ids": [c["bill_id"]],
                "charge_id": c["id"], "explanation": f"pela cobrança {c['external_id']} emitida pelo ERP"}
    # 1b. The document the company gave the charge (the boleto's "seu número"), one open bill with it.
    ref = [b for b in (by_ref or {}).get(r.get("reference")) or [] if b["id"] not in used]
    if len(ref) == 1:
        b = ref[0]
        if b["party_id"] in blocked:
            return _blocked(b["party_id"], "document", b["name"])
        return {"status": "identified", "layer": "document", "party_id": b["party_id"], "party_name": b["name"],
                "bill_ids": [b["id"]], "explanation": f"pelo número do documento {b['document']} informado na cobrança"}
    # 2. The payer's document.
    doc = r["payer_document"]
    if doc and doc in by_doc:
        party, name, how = by_doc[doc]
        if party in blocked:
            return _blocked(party, "payer", name)
        bills = [b for b in open_of.get(party, []) if b["id"] not in used]
        # The exact amount first; within the settlement tolerance only when no bill has it (the difference then follows
        # the policy) — two bills R$ 1,00 apart are not "ambiguous" for a payment of one of them.
        exact = ([b for b in bills if Decimal(b["amount"]) == amount]
                 or [b for b in bills if abs(Decimal(b["amount"]) - amount) <= tol])
        why = f"pelo documento {masked(doc)} ({how} de {name})"
        if len(exact) == 1:
            return {"status": "identified", "layer": "payer", "party_id": party, "party_name": name,
                    "bill_ids": [exact[0]["id"]], "explanation": f"{why}: título {exact[0]['document']}"}
        if len(exact) > 1:
            exact.sort(key=lambda b: (abs((b["due_date"] - day).days), b["id"]))
            return {"status": "stopped", "reason": "ambiguous", "layer": "payer", "party_id": party, "party_name": name,
                    "bill_ids": [b["id"] for b in exact[:10]],
                    "explanation": f"{why}: {len(exact)} títulos com este valor — o de vencimento mais próximo primeiro"}
        if bills:
            return {"status": "stopped", "reason": "amount_differs", "layer": "payer", "party_id": party, "party_name": name,
                    "bill_ids": [b["id"] for b in sorted(bills, key=lambda b: (b["due_date"], b["id"]))[:10]],
                    "explanation": f"{why}: nenhum título {'a pagar ' if out else ''}em aberto com R$ {amount:.2f} ({len(bills)} em aberto com outros valores)"}
        return {"status": "stopped", "reason": "no_bill", "layer": "payer", "party_id": party, "party_name": name,
                "explanation": f"{why}: " + ("não há título a pagar em aberto" if out else "o cliente não tem título em aberto")}
    # 3. The bill's document in the statement text, with the same amount.
    cands = [b for b in same_amount.get(r["amount"], []) if b["id"] not in used]
    text = f"{r.get('description') or ''} {r.get('line_document') or ''}".lower()
    by_document = [b for b in cands if b["document"] and len(b["document"]) >= 4 and b["document"].lower() in text]
    if len(by_document) == 1:
        b = by_document[0]
        if b["party_id"] in blocked:
            return _blocked(b["party_id"], "document", b["name"])
        return {"status": "identified", "layer": "document", "party_id": b["party_id"], "party_name": b["name"],
                "bill_ids": [b["id"]], "explanation": f"pelo documento {b['document']} no histórico do extrato, com o mesmo valor"}
    # 4. Amount and date.
    near = [b for b in cands if abs((b["due_date"] - day).days) <= TOLERANCE_DAYS]
    whom = "favorecido" if out else "pagador"
    who = f"{whom} {masked(doc)} não cadastrado" if doc else f"{whom} sem documento"
    # What comes in without a bill is rare; what goes out without one is not (salaries, taxes, withdrawals): a payment
    # is never settled by amount and date alone — the bill is offered, the person confirms with one click.
    if len(near) == 1 and not doc and not out:
        b = near[0]
        if b["party_id"] in blocked:
            return _blocked(b["party_id"], "amount_date", b["name"])
        return {"status": "identified", "layer": "amount_date", "party_id": b["party_id"], "party_name": b["name"],
                "bill_ids": [b["id"]], "explanation": f"pelo valor e pela data: único título de R$ {amount:.2f} vencendo perto de {day:%d/%m/%Y}"}
    if near:
        near.sort(key=lambda b: (abs((b["due_date"] - day).days), b["id"]))
        return {"status": "stopped", "reason": "ambiguous" if not doc and len(near) > 1 else "payer_unknown",
                "layer": "amount_date",
                "bill_ids": [b["id"] for b in near[:10]],
                "explanation": f"{who}; {len(near)} título(s) com este valor e vencimento próximo — confira e escolha"}
    return {"status": "stopped", "reason": "payer_unknown",
            "explanation": f"{who}; nenhum título {'a pagar ' if out else ''}em aberto com R$ {amount:.2f} perto de {day:%d/%m/%Y}"}


def _blocked(party, layer, name=None):
    return {"status": "stopped", "reason": "customer_blocked", "layer": layer, "party_id": party, "party_name": name,
            "explanation": f"o cliente{(' ' + name) if name else ''} está bloqueado: peça a liberação a quem aprova crédito"}


def _post(verdicts, user):
    """Settles the identified receipts that have an open statement line, by the reconciliation's own settlement."""
    if not verdicts:
        return {}
    lines = {l["id"]: l for l in ana.sql(
        "SELECT id, bank_account, posted_on, amount, description FROM finance.bank_statement_line "
        "WHERE id = ANY($1) AND status = 'open' FOR UPDATE", [v["row"]["line_id"] for v in verdicts])}
    bills = {b["id"]: b for b in ana.sql(
        "SELECT id, kind, amount FROM finance.bill WHERE id = ANY($1) AND status = 'open' FOR UPDATE",
        sorted({b for v in verdicts for b in v["bill_ids"]}))}
    done = {}
    by_layer = {}
    for v in verdicts:
        line = lines.get(v["row"]["line_id"])
        if line and all(b in bills for b in v["bill_ids"]):
            by_layer.setdefault(v["layer"], []).append((v, {"line": line, "bills": [bills[b] for b in v["bill_ids"]]}))
    for layer, pairs in by_layer.items():
        rows = banking.settle_lines([p for _, p in pairs], "receipt_" + layer, user)
        entry_of = {lid: entry for lid, entry in rows}
        for v, p in pairs:
            done[v["id"]] = entry_of.get(p["line"]["id"])
    # A charge paid straight into the bank (its PIX txid on the line): paid, as the reconciliation marks it.
    charges = [v["charge_id"] for v in verdicts if v.get("charge_id") and v["id"] in done]
    if charges:
        ana.sql_exec("UPDATE finance.charge SET status = 'paid', paid_at = now() WHERE id = ANY($1) AND status = 'issued'", charges)
    return done


def _post_refunds(verdicts, user):
    """T-080-09: the payment gives back a receipt marked "returned": one entry — D the account the money came into /
    C the account it left — and both statement lines are reconciled with it (as an own transfer). Returns
    {receipt id: entry}; a pair another path took meanwhile stays for the next identification."""
    if not verdicts:
        return {}
    back = {x["id"]: x for x in ana.sql(
        "SELECT r.id, l.id AS line, l.amount, a.account FROM finance.receipt r JOIN finance.bank_statement_line l ON l.id = r.line_id "
        "JOIN finance.bank_account a ON a.code = l.bank_account "
        "WHERE r.id = ANY($1) AND r.status = 'returned' AND l.status = 'open' ORDER BY l.id FOR UPDATE OF l",
        [v["refund_of"] for v in verdicts])}
    paid = {x["id"]: x for x in ana.sql(
        "SELECT l.id, l.posted_on, a.account FROM finance.bank_statement_line l JOIN finance.bank_account a ON a.code = l.bank_account "
        "WHERE l.id = ANY($1) AND l.status = 'open' ORDER BY l.id FOR UPDATE OF l", [v["row"]["line_id"] for v in verdicts])}
    pairs = [(v, back[v["refund_of"]], paid[v["row"]["line_id"]]) for v in verdicts
             if v["refund_of"] in back and v["row"]["line_id"] in paid]
    if not pairs:
        return {}
    entries = {e["document"]: e["id"] for e in ana.sql(
        "INSERT INTO finance.journal_entry (entry_date, memo, document, created_by) "
        "SELECT d, m, doc, $4 FROM unnest($1::date[], $2::text[], $3::text[]) AS x(d, m, doc) RETURNING id, document",
        [o["posted_on"] for _, _, o in pairs], [f"Pagamento — {v['explanation']}"[:200] for v, _, _ in pairs],
        [f"DEVR-{i['line']}-{o['id']}" for _, i, o in pairs], user)}
    done, jl, lines = {}, [], []
    for v, i, o in pairs:
        entry = done[v["id"]] = entries[f"DEVR-{i['line']}-{o['id']}"]
        jl += [[entry, i["account"], i["amount"], 0], [entry, o["account"], 0, i["amount"]]]
        lines += [(i["line"], entry), (o["id"], entry)]
    ana.sql_batch("INSERT INTO finance.journal_line (entry_id, account, debit, credit) VALUES ($1, $2, $3, $4)", jl)
    ana.sql_exec("UPDATE finance.bank_statement_line l SET status = 'matched', entry_id = x.entry, matched_by = $3, "
                 "matched_at = now(), rule = 'refund' FROM unnest($1::bigint[], $2::bigint[]) AS x(id, entry) "
                 "WHERE l.id = x.id AND l.id = ANY($1)",
                 [x[0] for x in lines], [x[1] for x in lines], user)
    return done


def _post_transit(verdicts, user):
    """T-080-08: a receipt from a return file, identified, before the bank credits the money: one entry each —
    D transit account (net) + D the bank's or the acquirer's fee / C the bills (with interest, a fee within the tolerance,
    a residual or a customer credit, as any settlement). The bank's credit in the statement clears the transit account
    (finance.statement.collection_payouts). Returns {receipt id: entry}."""
    if not verdicts:
        return {}
    ana.extend("before_settle_bill", {"rule": "return_file", "lines": [
        {"line": None, "receipt": v["id"], "amount": v["row"]["amount"], "bills": v["bill_ids"]} for v in verdicts]})
    tol = Decimal(banking.policy()["tolerance"])
    full = banking.bills_by_id(sorted({b for v in verdicts for b in v["bill_ids"]}))
    entries = {e["document"]: e["id"] for e in ana.sql(
        "INSERT INTO finance.journal_entry (entry_date, memo, document, created_by) "
        "SELECT d, m, doc, $4 FROM unnest($1::date[], $2::text[], $3::text[]) AS x(d, m, doc) RETURNING id, document",
        [v["row"]["occurred_at"].date() for v in verdicts],
        [f"Recebimento por {METHODS.get(v['row']['method'], v['row']['method'])} — {v['explanation']}"[:200] for v in verdicts],
        [f"REC-{v['id']}" for v in verdicts], user)}
    done, settle, parties, jl, by_bill = {}, [], set(), [], []
    for v in verdicts:
        r = v["row"]
        entry = entries[f"REC-{v['id']}"]
        bills = [full[b] for b in v["bill_ids"] if b in full and full[b]["status"] == "open" and b not in settle]
        if len(bills) != len(v["bill_ids"]):
            raise ana.Error("BILL_NOT_OPEN", "algum título já foi baixado por outro caminho; importe o retorno de novo")
        paid = Decimal(r["amount"])
        fee = Decimal(r["fee"] or 0)
        net = Decimal(r["net"]) if r["net"] is not None else paid - fee
        transit = "@" + TRANSIT[r["method"]]
        # The interest and the discount the bank told: the bill settles by its own value, the rest has its account.
        interest, discount = Decimal(r["interest"] or 0), Decimal(r["discount"] or 0)
        applied, residuals, _, adjustment, excess = banking.allocate(bills, paid - interest + discount, tol)
        lines = banking.journal_lines(transit, paid, applied, adjustment, excess, "receivable")[1:]
        head = [(transit, net, Decimal(0))] + ([("@" + FEE_ACCOUNT[r["method"]], paid - net, Decimal(0))] if paid > net else []) \
            + ([("@interest_received", Decimal(0), interest)] if interest else []) \
            + ([("@sales_discounts", discount, Decimal(0))] if discount else [])
        jl += [[entry, a, d, c] for a, d, c in head + lines]
        settle += [b["id"] for b, _ in applied]
        by_bill += [[v["id"], b["id"], amount] for b, amount in applied if amount > 0]
        for b, rest in residuals:
            banking.residual(b["id"], rest)
        if excess > 0:
            banking.credit_bill("receivable", bills[0]["party_id"], f"CRED-REC-{r['id']}", excess, entry)
        parties.add(bills[0]["party_id"])
        done[v["id"]] = entry
    ana.sql_batch("INSERT INTO finance.journal_line (entry_id, account, debit, credit) "
                  "VALUES ($1, CASE WHEN left($2, 1) = '@' THEN finance.account_for(substr($2, 2)) ELSE $2 END, $3, $4)", jl)
    n = ana.sql_exec("UPDATE finance.bill SET status = 'settled' WHERE id = ANY($1) AND status = 'open'", settle)
    if n != len(set(settle)):
        raise ana.Error("BILL_NOT_OPEN", "algum título já foi baixado por outro caminho; importe o retorno de novo")
    # How much of each bill the receipt settled: the settlement on record (spec 042, M-01) without a statement line.
    if by_bill:
        ana.sql_exec("INSERT INTO finance.receipt_bill (receipt_id, bill_id, amount) "
                     "SELECT * FROM unnest($1::bigint[], $2::bigint[], $3::numeric[])",
                     [x[0] for x in by_bill], [x[1] for x in by_bill], [x[2] for x in by_bill])
    # The net the bank will credit, kept on the receipt: the statement's credit finds it there.
    ana.sql_exec("UPDATE finance.receipt SET net = amount - COALESCE(fee, 0) WHERE id = ANY($1) AND net IS NULL", list(done))
    if banking.policy()["auto_offset"]:
        for p in sorted(parties):
            banking.offset(p, user)
    ana.extend("after_settle_bill", {"rule": "return_file", "lines": [], "bills": settle, "details": []})
    return done


def _log(v, status):
    """D7: every identification and stop in the execution's log (spec 079), about the receipt."""
    r = v["row"]
    noun = "Pagamento" if r["direction"] == "out" else "Recebimento"
    what = f"R$ {Decimal(r['amount']):.2f} de {r['occurred_at']:%d/%m/%Y %H:%M} ({METHODS.get(r['method'], r['method'])})"
    if status == "posted":
        ana.log(f"{noun} {what} lançado — {v['explanation']}", "success", object="receipt", key=str(v["id"]))
    elif status == "identified":
        ana.log(f"{noun} {what} identificado — {v['explanation']}", "info", object="receipt", key=str(v["id"]))
    else:
        ana.log(f"{noun} {what} parado: {reason_text(r['direction'], v['reason'])} — {v['explanation']}", "warning",
                object="receipt", key=str(v["id"]))


MOVEMENT_RULES = ("gateway", "transfer", "collection", "card")


def from_lines(line_ids, extra, user, post=True, direction="in"):
    """The money that came in (or, with direction 'out', that the company paid) on these statement lines becomes receipts (RF-080-01), after the reconciliation took what
    is a movement (gateway payout, own transfer, posting rule): the payer and the transaction's identifiers come from
    `extra` {line_id: {payer_document, payer_name, payer_bank, end_to_end_id, method, time}} — of a payment, who received
    it: {payee_document, payee_name, payee_bank} (the payer there is the company itself). Lines already settled by a
    bill become posted receipts; the open ones are identified now."""
    if not line_ids:
        return {"receipts": 0}
    lines = ana.sql("SELECT id, bank_account, posted_on, amount, description, document, dedup_key, status, rule, entry_id "
                    "FROM finance.bank_statement_line WHERE id = ANY($1) AND (amount > 0) = $2", sorted(set(line_ids)), direction == "in")
    who = "payer" if direction == "in" else "payee"
    # A movement line (gateway payout, own transfer, posting rule) is not a receipt — except the money of a PIX whose
    # receipt the gateway already created (same end-to-end id): the line completes that receipt (one per transaction).
    movement = {l["id"] for l in lines if l["status"] == "matched"
                and (l["rule"] in MOVEMENT_RULES or (l["rule"] or "").startswith("rule:"))}
    e2e = sorted({f"pix:{str((extra.get(i) or {}).get('end_to_end_id')).strip()}" for i in movement
                  if (extra.get(i) or {}).get("end_to_end_id")}) if direction == "in" else []
    known = {r["txn_key"] for r in ana.sql("SELECT txn_key FROM finance.receipt WHERE txn_key = ANY($1)", e2e)} if e2e else set()
    items = []
    for l in lines:
        x = extra.get(l["id"]) or {}
        if l["status"] == "ignored" or (l["id"] in movement and not (
                x.get("end_to_end_id") and f"pix:{str(x['end_to_end_id']).strip()}" in known)):
            continue
        when = x.get("time")
        occurred = (datetime.datetime.fromisoformat(str(when)) if when
                    else datetime.datetime.combine(l["posted_on"], datetime.time(0, 0)))
        items.append({"method": x.get("method") or ("pix" if x.get("end_to_end_id") else "other"),
                      "txn_key": txn_key(None, end_to_end_id=x.get("end_to_end_id"), bank_account=l["bank_account"],
                                         line_key=l["dedup_key"], direction=direction),
                      "occurred_at": occurred, "amount": abs(l["amount"]), "bank_account": l["bank_account"], "direction": direction,
                      "payer_document": x.get(who + "_document"), "payer_name": x.get(who + "_name"),
                      "payer_bank": x.get(who + "_bank"), "end_to_end_id": x.get("end_to_end_id"),
                      "charge_ref": x.get("charge_ref"), "source": "statement", "line_id": l["id"], "_line": l})
    # Bounded work inside the import (robustness): a statement of 100 thousand lines is recorded at once and identified
    # by the core's worker in batches, never in the request that brought it.
    background = sum(1 for i in items if i["_line"]["status"] == "open") > SYNC_LIMIT
    ids = record(items, recheck=background)
    settled = [(ids[i["txn_key"]], i["_line"]) for i in items
               if i["_line"]["status"] == "matched" and i["_line"]["id"] not in movement]
    if settled:
        # Settled by the reconciliation before the receipt existed: posted, with the layer the rule tells.
        ana.sql_exec(
            "UPDATE finance.receipt r SET status = 'posted', reason = NULL, entry_id = x.entry, recheck = false, "
            "  layer = CASE WHEN x.rule IN ('charge', 'document', 'amount_date') THEN x.rule ELSE 'manual' END, "
            "  explanation = 'baixado pela conciliação (' || COALESCE(x.rule, 'manual') || ')', updated_at = now() "
            "FROM unnest($1::bigint[], $2::bigint[], $3::text[]) AS x(id, entry, rule) "
            "WHERE r.id = x.id AND r.id = ANY($1) AND r.status IN ('stopped', 'identified')",
            [s[0] for s in settled], [s[1]["entry_id"] for s in settled], [s[1]["rule"] for s in settled])
    # The same PIX the gateway already settled (same end-to-end id): the line is its money arriving — it clears the
    # gateway receivable, as the payout of a paid charge does (spec 038); never a second settlement.
    open_keys = {ids[i["txn_key"]]: i["_line"] for i in items if i["_line"]["status"] == "open"}
    via_gateway = ana.sql("SELECT r.id, r.charge_id FROM finance.receipt r JOIN finance.charge c ON c.id = r.charge_id "
                          "WHERE r.id = ANY($1) AND r.status = 'posted' AND c.net IS NOT NULL AND c.payout_line_id IS NULL "
                          "FOR UPDATE OF c", sorted(open_keys)) if open_keys and direction == "in" else []
    if via_gateway:
        from ana_lib.finance import statement
        gateway = ana.sql_value("SELECT finance.account_for('gateway_receivable')")
        for g in via_gateway:
            line = open_keys.pop(g["id"])
            statement.post_line(line, gateway, None, f"PIX recebido pelo gateway — {line['description'] or ''}", "gateway", user)
            ana.sql_exec("UPDATE finance.charge SET payout_line_id = $2 WHERE id = $1", g["charge_id"], line["id"])
    open_ids = list(open_keys)
    if background:
        ana.sql_exec("UPDATE finance.receipt SET recheck = true WHERE id = ANY($1) AND status = 'stopped' AND NOT recheck", open_ids)
        ana.sql_value("SELECT pg_notify('ana_wake', 'receipts')")          # delivered after the COMMIT
        ana.log(f"{len(open_ids)} {'recebimento' if direction == 'in' else 'pagamento'}(s) registrado(s); a identificação continua em segundo plano", "info")
        return {"receipts": len(items), "already_posted": len(settled), "identified": 0, "posted": 0, "stopped": {},
                "queued": len(open_ids)}
    result = identify(open_ids, user, post=post) if open_ids else {"identified": 0, "posted": 0, "stopped": {}}
    return {"receipts": len(items), "already_posted": len(settled), "queued": 0,
            **{k: result[k] for k in ("identified", "posted", "stopped")}}


def pending_recheck(limit=500):
    """The receipts a fact marked for reprocessing (D4), oldest first."""
    # A mark on a receipt already posted or returned has nothing left to do: cleared here, so the worker never loops
    # on it (whoever settled it without clearing the mark).
    ana.sql_exec("UPDATE finance.receipt SET recheck = false WHERE recheck AND status NOT IN ('stopped', 'identified')")
    return [r["id"] for r in ana.sql("SELECT id FROM finance.receipt WHERE recheck ORDER BY id LIMIT $1", limit)]

