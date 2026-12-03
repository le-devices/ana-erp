# ana:description Impostos dos documentos: calcula as partes (mercadorias e serviços) pelo motor, lança pelos papéis e registra
# ana:kind library
"""What every document that carries taxes does the same way (spec 049, D7, T-049-08; P17): sales, service orders,
purchases and returns call the engine through here, so none of them knows a tax (RNF-049-04/05).

    from ana_lib.tax import documents
    calc = documents.calculate([{"operation": "sale", "items": goods, "freight": 50}], recipient=12, day=today,
                               other_costs=surcharge)
    documents.post(entry, calc)                  # tax lines by the roles of each tax
    documents.save(calc, "sales_invoice", "ORD-7")

A return uses the operation of its origin with the suffix `_return` and posts with `reverse=True`.
"""

from decimal import Decimal

from ana_lib.tax import engine

CENT = Decimal("0.01")


def item(code, quantity, amount, description=None, **attributes):
    """An item of a document from a product of the registry (its fiscal attributes come from the registry)."""
    out = {"code": code, "quantity": quantity, "amount": amount, "description": description or code}
    if attributes:
        out["attributes"] = attributes
    return out


def calculate(parts, recipient, day, other_costs=None, label="documento"):
    """parts: [{"operation", "items", "freight"?, "insurance"?}]; empty parts are skipped. `other_costs` (a surcharge
    or discount of the whole document) is spread over the parts by their totals. Returns the merged result, with the
    result of each part in `parts` (to be recorded)."""
    parts = [dict(p) for p in parts if p.get("items")]
    if not parts or not engine.load().rules:          # no rule in force: nothing to calculate (one cached read)
        return {"taxes": [], "totals": {k: Decimal(0) for k in ("amount", "withheld", "credit", "charged")},
                "net": Decimal(0), "postings": [], "parts": [], "explanation": []}
    if other_costs:
        shares = [{"amount": sum((Decimal(str(i["amount"])) for i in p["items"]), Decimal(0))} for p in parts]
        engine.prorate(shares, "other_costs", other_costs)
        for p, sh in zip(parts, shares):
            p["other_costs"] = sh["other_costs"]
    results = []
    for p in parts:
        try:
            results.append(engine.calculate({**p, "date": day, "recipient": recipient}))
        except engine.TaxError as e:
            raise ana.Error(e.code, f"impostos do {label}: {e.message}", e.detail) from None
    merged = dict(engine.merge(results))     # a copy: the parts stay as they were calculated (to be recorded)
    merged["parts"] = results
    return merged


def purchase_parts(lines, total=None, returning=False):
    """Parts of a purchase from its lines [{code, kind, quantity, amount, stock}]: goods as `purchase` with their
    destination (`stock` or `consumption`), services as `service_purchase`. With `total` (the supplier's invoice),
    the amounts are scaled to it — the last line takes the rounding remainder."""
    lines = [dict(l) for l in lines]
    if total is not None and lines:
        base = sum((Decimal(str(l["amount"])) for l in lines), Decimal(0))
        left = Decimal(str(total)).quantize(CENT)
        for n, l in enumerate(lines):
            part = left if n == len(lines) - 1 else (
                (Decimal(str(l["amount"])) * Decimal(str(total)) / base).quantize(CENT) if base else (left / (len(lines) - n)).quantize(CENT))
            l["amount"] = part
            left -= part
    suffix = "_return" if returning else ""
    goods = [item(l["code"], l["quantity"], l["amount"], destination="stock" if l.get("stock") else "consumption")
             for l in lines if l["kind"] != "service"]
    services = [item(l["code"], l["quantity"], l["amount"]) for l in lines if l["kind"] == "service"]
    return [{"operation": "purchase" + suffix, "items": goods}, {"operation": "service_purchase" + suffix, "items": services}]


def post(entry, calc, reverse=False):
    """Journal lines of the taxes in the entry, by the roles of each tax; `reverse` swaps debit and credit. The cost
    center comes from the document being posted (ana.cost_center), where the account takes one."""
    rows = []
    for x in calc.get("postings") or []:
        d, c = (x["credit"], x["debit"]) if reverse else (x["debit"], x["credit"])
        rows.append([entry, engine.account(x["account"]), d, c])
    if rows:
        ana.sql_batch("INSERT INTO finance.journal_line (entry_id, account, debit, credit) VALUES ($1, $2, $3, $4)", rows)
    return len(rows)


def save(calc, kind, ref):
    """Records each part's calculation with the document (RF-049-11); nothing when no tax applied (P15)."""
    return [engine.save(r, kind, ref) for r in calc.get("parts") or [] if r["taxes"]]


def receivable(total, calc):
    """What the other party owes for a total: plus what is charged on top of the price, minus what it withholds."""
    v = Decimal(str(total)) + calc["totals"]["charged"] - calc["totals"]["withheld"]
    return v.quantize(CENT)


def summary(calc):
    """Taxes of a document for screens and results."""
    return [{"tax": t["tax"], "name": t["name"], **{k: t[k] for k in ("amount", "withheld", "charged", "credit") if t.get(k)}}
            for t in calc["taxes"]]
