# ana:description Opções para campos de escolha do financeiro
# ana:kind program
# ana:menu no
"""Lookup for forms: [{"value", "label"}]. kind: cost_centers | accounts | rules | bank_accounts | payment_terms | card_acquirers."""

from ana_lib.master import core  # spec 040: the single lookup of master records

PARAMS = {
    "kind": {"type": "str", "required": True, "label": "tipo", "choices": ["cost_centers", "accounts", "rules", "bank_accounts", "payment_terms", "card_acquirers"]},
}


def main(kind):
    if kind == "cost_centers":
        rows = ana.sql("WITH RECURSIVE t AS (SELECT code, name, parent_code, 0 AS depth, code::text AS path "
                       "  FROM finance.cost_center WHERE parent_code IS NULL AND active "
                       "  UNION ALL SELECT c.code, c.name, c.parent_code, t.depth + 1, t.path || '/' || c.code "
                       "  FROM finance.cost_center c JOIN t ON c.parent_code = t.code WHERE c.active) "
                       "SELECT code, name, depth FROM t ORDER BY path")
        return [{"value": r["code"], "label": "  " * r["depth"] + f"{r['code']} — {r['name']}"} for r in rows]
    if kind == "accounts":
        rows = ana.sql("SELECT code, description FROM finance.account WHERE postable ORDER BY code")
        return [{"value": r["code"], "label": f"{r['code']} {r['description']}"} for r in rows]
    if kind == "payment_terms":
        return core.options("payment_term")
    if kind == "bank_accounts":
        return core.options("bank_account")
    if kind == "card_acquirers":
        rows = ana.sql("SELECT code, name, bank_account FROM finance.card_acquirer WHERE active ORDER BY code")
        return [{"value": r["code"], "label": f"{r['code']} — {r['name']} (credita em {r['bank_account']})"} for r in rows]
    rows = ana.sql("SELECT code, name FROM finance.allocation_rule WHERE active ORDER BY code")
    return [{"value": r["code"], "label": f"{r['code']} — {r['name']}"} for r in rows]
