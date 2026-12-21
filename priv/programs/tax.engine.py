# ana:description Motor de impostos: escolhe as regras vigentes e calcula tributos de qualquer documento, com explicação
# ana:kind library
"""Tax engine (spec 049, D1–D3, D11, RF-049-01, RF-049-11, RNF-049-01/02/05).

The engine knows only generic mechanisms (P21): fiscal attributes with validity, code lists, tables with
validity, progressive brackets, indicators summed from the accounts, closed formulas and accounting roles.
No tax, regime or rate is named here: all of it is data (`tax.*` tables), delivered in rule packages.

    from ana_lib.tax import engine
    r = engine.calculate({"operation": "service_sale", "date": "2026-11-19", "recipient": 12,
                          "contract": "P-001", "items": [{"description": "Horas", "quantity": 10,
                          "unit_price": "150.00"}]}, record=("project_invoice", "123"))

`compute()` is pure (no database): the runtime tests drive it with in-memory data.
"""

import datetime
import hashlib
import json
import re
import time
from decimal import Decimal, ROUND_HALF_UP

from ana_lib.rules import choice as rc
from ana_lib.tax import formula as fx

CENT = Decimal("0.01")
ACCESSORY = ("freight", "insurance", "other_costs")        # costs of the document, prorated by the items (D1)
MONEY = ("base", "amount", "withheld", "credit", "charged")   # charged: added to the price ("por fora")
ENTITIES = ("company", "party", "item", "contract")
REGISTRY_FIELDS = {          # registry columns every document carries (not tax law: identity and address)
    "company": ("id", "tax_id", "city", "state", "country", "person_kind"),
    "party": ("id", "name", "tax_id", "city", "state", "country", "person_kind", "kind"),
    "contract": ("code", "customer_id"),
    "item": ("code",),
}


class TaxError(Exception):
    def __init__(self, code, message, detail=None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.detail = detail or {}


# --------------------------------------------------------------------------- helpers

# Spec 078 (D4): the rule choice is shared with the pricing engine (rules.choice); these names stay here for the
# callers of the tax engine.
norm_text = rc.norm_text
as_date = rc.as_date
valid_on = rc.valid_on


def _json(v):
    return json.loads(v) if isinstance(v, str) else (v if v is not None else {})


def money(v):
    return fx.dec(v).quantize(CENT, rounding=ROUND_HALF_UP)


def canonical(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str)


# --------------------------------------------------------------------------- criteria and specificity
# One implementation for taxes and prices (rules.choice); a tie keeps the tax engine's error code and message.

criteria_match = rc.criteria_match
specificity = rc.specificity
compatible = rc.compatible
overlaps = rc.overlaps
_same = rc.same


def conflicts(rule, others):
    """Active rules of the same tax that tie with `rule` for some document (CA-049-03)."""
    return rc.conflicts(rule, others, lambda r: r["tax"])


def choose(rules, env, day):
    try:
        return rc.choose(rules, env, day)
    except rc.Conflict as e:
        raise TaxError("TAX_RULE_CONFLICT",
                       "regras igualmente específicas para o mesmo caso: " + "; ".join(f"{r['id']} {r['name']}" for r in e.rules),
                       {"rules": [{"id": r["id"], "name": r["name"]} for r in e.rules]}) from None


# --------------------------------------------------------------------------- data access (generic)

class Data:
    """Everything the engine reads, as plain data. `load()` fills it from the database; tests build it by hand."""

    def __init__(self, taxes=(), rules=(), tables=(), attributes=(), values=(), indicators=(), version=0):
        self.taxes = sorted(taxes, key=lambda t: (t.get("sequence", 100), t["code"]))
        self.rules = list(rules)
        self.tables = list(tables)
        self.attributes = list(attributes)
        self.values = list(values)
        self.indicators = {i["code"]: i for i in indicators}
        self.version = version
        self._compiled = {}
        self._by_tax = {}
        for r in self.rules:
            self._by_tax.setdefault(r["tax"], []).append(r)

    def rules_of(self, tax):
        return self._by_tax.get(tax, [])

    def compiled(self, rule):
        key = (rule["id"], rule.get("version"))
        c = self._compiled.get(key)
        if c is None:
            c = fx.validate([list(f) for f in rule["formulas"]])
            self._compiled[key] = c
        return c

    def table(self, name, key, day, field=None):
        rows = [t for t in self.tables if t["table_name"] == name and str(t["key"]) == str(key) and valid_on(t, day)]
        if not rows:
            raise fx.FormulaError(f"tabela {name} sem a chave {key} em {day:%d/%m/%Y}")
        return _field(rows[0], field)

    def has_row(self, name, key, day):
        return any(t["table_name"] == name and str(t["key"]) == str(key) and valid_on(t, day) for t in self.tables)

    def bracket(self, name, group, value, field, day):
        value = fx.dec(value)
        rows = sorted((t for t in self.tables if t["table_name"] == name and str(t["key"]).split("/")[0] == str(group)
                       and valid_on(t, day)), key=lambda t: fx.dec(t["value"]))
        for t in rows:
            if value <= fx.dec(t["value"]):
                return _field(t, field)
        raise fx.FormulaError(f"faixa de {name}/{group} não encontrada para {value} em {day:%d/%m/%Y}")


def _field(row, field):
    if field in (None, "value"):
        return fx.dec(row["value"]) if row.get("value") is not None else None
    data = _json(row.get("data"))
    if field not in data:
        raise fx.FormulaError(f"tabela {row['table_name']} sem o campo {field}")
    v = data[field]
    return fx.dec(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else (fx.dec(v) if _numeric_text(v) else v)


_NUMBER = re.compile(r"^-?(0|[1-9][0-9]*)(\.[0-9]+)?$")


def _numeric_text(v):
    """'0.6' and '12' are numbers; codes such as '000' or '01' stay text."""
    return isinstance(v, str) and bool(_NUMBER.match(v))


def attributes_of(data, entity, ident, registry_row, day, explicit=None):
    """Registry fields + attribute sources + attribute values valid on `day` + explicit values (document)."""
    out = {}
    row = registry_row or {}
    for f in REGISTRY_FIELDS.get(entity, ()):
        if f in row:
            out[f] = row[f]
    if "state" in out:
        out["uf"] = out["state"]
    for a in data.attributes:
        if a["entity"] == entity and a.get("source") and a["source"] in row:
            out[a["code"]] = row[a["source"]]
    for v in data.values:
        if v["entity"] == entity and str(v["entity_id"]) == str(ident) and valid_on(v, day):
            out[v["attribute"]] = _typed(data, entity, v["attribute"], v["value"])
    for k, v in (explicit or {}).items():          # typed like a stored value when the attribute is declared
        out[k] = _typed(data, entity, k, v)
    if out.get("city") is not None:
        out["city"] = norm_text(out["city"])
    if out.get("uf") is not None:
        out["uf"] = str(out["uf"]).upper()
    return out


def _typed(data, entity, code, value):
    kind = next((a.get("value_type") for a in data.attributes if a["entity"] == entity and a["code"] == code), "text")
    if value is None:
        return None
    if kind == "number":
        return fx.dec(value)
    if kind == "boolean":
        return str(value).lower() in ("true", "1", "yes", "sim")
    return value


# --------------------------------------------------------------------------- computation (pure)

def _env(prefix, attrs):
    return {f"{prefix}.{k}": v for k, v in attrs.items()}


def compute(doc, data, indicator=None, company_value=None):
    """doc: normalized document (see normalize()). Returns the result with explanation. Pure function: the indicators
    and the company values (spec 065, formula `company_value('nome')` on the date of the fact) come from the caller."""
    day = as_date(doc["date"])
    base_env = {}
    base_env.update(_env("doc", doc.get("doc", {})))
    base_env.update(_env("emitter", doc.get("emitter", {})))
    base_env.update(_env("recipient", doc.get("recipient", {})))
    base_env.update(_env("contract", doc.get("contract", {})))
    e, r = doc.get("emitter", {}), doc.get("recipient", {})
    base_env["doc.same_city"] = bool(e.get("city") and e.get("city") == r.get("city") and e.get("uf") == r.get("uf"))
    base_env["doc.same_uf"] = bool(e.get("uf") and e.get("uf") == r.get("uf"))
    items = doc.get("items", [])
    total = sum((fx.dec(i["amount"]) for i in items), Decimal(0))
    base_env["doc.total"] = total
    base_env["total"] = total
    accessory = {k: sum((fx.dec(i.get(k) or 0) for i in items), Decimal(0)) for k in ACCESSORY}
    for k, v in accessory.items():
        base_env[f"doc.{k}"] = v

    memo = {}

    def ind(code):
        if code not in memo:
            if indicator is None:
                raise fx.FormulaError(f"indicador indisponível: {code}")
            memo[code] = fx.dec(indicator(code))
        return memo[code]

    doc_results = {}                     # tax → accumulated document result
    item_results = [dict() for _ in items]
    explanation, used = [], {}

    def run_rule(rule, env, item_index):
        current = item_results[item_index] if item_index is not None else {}

        def tax_value(code, field):
            src = current.get(code) or doc_results.get(code)
            if src is None:
                return Decimal(0) if field in MONEY or field == "rate" else None
            v = src.get(field, (src.get("outputs") or {}).get(field))
            return Decimal(0) if v is None and field in MONEY else v
        def cvalue(name):
            if company_value is None:
                raise fx.FormulaError(f"valor da empresa indisponível aqui: {name}")
            v = company_value(name, day)
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                return fx.dec(v)
            return v
        funcs = {
            "company_value": cvalue,
            "table": lambda name, key, field=None: data.table(name, key, day, field),
            "has_row": lambda name, key: data.has_row(name, key, day),
            "bracket": lambda name, group, value, field: data.bracket(name, group, value, field, day),
            "indicator": ind,
            "tax": tax_value,
        }
        try:
            values = fx.evaluate(data.compiled(rule), env, funcs)
        except fx.FormulaError as err:
            raise TaxError("TAX_FORMULA", f"regra {rule['id']} ({rule['name']}): {err.text()}",
                           {"rule": rule["id"], "formula": err.formula}) from None
        used[rule["id"]] = rule.get("version")
        if "applies" in values and not values["applies"]:
            return None
        out = {"rule_id": rule["id"], "rule": rule["name"]}
        for k in MONEY:
            if values.get(k) is not None:
                out[k] = money(values[k])
        if values.get("rate") is not None:
            out["rate"] = fx.dec(values["rate"])
        extra = {k: v for k, v in values.items() if k not in MONEY and k not in ("rate", "applies")}
        explanation.append({"tax": rule["tax"], "item": item_index, "rule_id": rule["id"], "rule": rule["name"],
                            "criteria": rule.get("criteria") or {}, "values": {k: _plain(v) for k, v in values.items()}})
        out["outputs"] = {k: _plain(v) for k, v in extra.items()}
        return out

    for t in data.taxes:
        rules = data.rules_of(t["code"])
        if not rules:
            continue
        if t.get("scope", "item") == "document":
            env = dict(base_env)
            env.update({"amount": total, "quantity": Decimal(1), "unit_price": total, "discount": Decimal(0)})
            env.update({k: accessory[k] for k in ACCESSORY})
            rule = choose(rules, env, day)
            if rule:
                res = run_rule(rule, env, None)
                if res:
                    doc_results[t["code"]] = {**res, "tax": t["code"], "name": t["name"]}
            continue
        for i, it in enumerate(items):
            env = dict(base_env)
            env.update(_env("item", it.get("attributes", {})))
            for k in ("amount", "quantity", "unit_price", "discount") + ACCESSORY:
                v = fx.dec(it.get(k) or 0)
                env[k] = v
                env[f"item.{k}"] = v
            rule = choose(rules, env, day)
            if not rule:
                continue
            res = run_rule(rule, env, i)
            if not res:
                continue
            item_results[i][t["code"]] = res
            acc = doc_results.setdefault(t["code"], {"tax": t["code"], "name": t["name"], "rules": []})
            for k in MONEY:
                if k in res:
                    acc[k] = acc.get(k, Decimal(0)) + res[k]
            if "rate" in res:
                acc.setdefault("rate", res["rate"])
            if res["rule_id"] not in acc["rules"]:
                acc["rules"].append(res["rule_id"])

    taxes = [doc_results[t["code"]] for t in data.taxes if t["code"] in doc_results]
    tot = {k: sum((x.get(k, Decimal(0)) for x in taxes), Decimal(0)) for k in ("amount", "withheld", "credit", "charged")}
    return {
        "date": day.isoformat(), "total": money(total), "taxes": taxes,
        "items": [{"index": i, "taxes": [{"tax": k, **v} for k, v in res.items()]} for i, res in enumerate(item_results)],
        "totals": {k: money(v) for k, v in tot.items()},
        "net": money(total - tot["withheld"] + tot["charged"]),
        "explanation": explanation,
        "rules": [{"id": k, "version": v} for k, v in sorted(used.items())],
        "indicators": {k: v for k, v in memo.items()},
        "version": data.version,
    }


def _plain(v):
    return v


def merge(results):
    """One result from the calculations of the parts of a document (goods and services, for instance): taxes
    summed by code, totals and net summed, postings and explanations side by side."""
    if len(results) == 1:
        return results[0]
    taxes, order = {}, []
    for r in results:
        for t in r["taxes"]:
            if t["tax"] not in taxes:
                order.append(t["tax"])
                taxes[t["tax"]] = {"tax": t["tax"], "name": t["name"], "rules": []}
            acc = taxes[t["tax"]]
            for k in MONEY:
                if k in t:
                    acc[k] = acc.get(k, Decimal(0)) + t[k]
            if "rate" in t:
                acc.setdefault("rate", t["rate"])
            for rid in t.get("rules") or ([t["rule_id"]] if t.get("rule_id") else []):
                if rid not in acc["rules"]:
                    acc["rules"].append(rid)
    out = {"date": results[0]["date"], "taxes": [taxes[c] for c in order],
           "total": money(sum((r["total"] for r in results), Decimal(0))),
           "totals": {k: money(sum((r["totals"][k] for r in results), Decimal(0))) for k in ("amount", "withheld", "credit", "charged")},
           "net": money(sum((r["net"] for r in results), Decimal(0))),
           "explanation": [e for r in results for e in r["explanation"]],
           "parts": results}
    if all("postings" in r for r in results):
        out["postings"] = [p for r in results for p in r["postings"]]
    return out


def postings(result, data):
    """Journal lines by accounting role (generic): [(role_target, debit, credit, tax)]. The caller posts the
    receivable for the net (total − withheld + charged) and the revenue for the total."""
    roles = {t["code"]: _json(t.get("roles")) for t in data.taxes}
    lines = []
    for t in result["taxes"]:
        r = roles.get(t["tax"], {})

        def need(role):
            if not r.get(role):
                raise TaxError("TAX_ROLE_MISSING", f"o tributo {t['tax']} não tem conta para o papel {role}",
                               {"tax": t["tax"], "role": role})
            return r[role]
        if t.get("amount"):
            lines.append((need("expense"), t["amount"], Decimal(0), t["tax"]))
            lines.append((need("payable"), Decimal(0), t["amount"], t["tax"]))
        if t.get("withheld"):
            lines.append((need("withheld"), t["withheld"], Decimal(0), t["tax"]))
        if t.get("charged"):                         # collected from the customer on top of the price
            lines.append((need("payable"), Decimal(0), t["charged"], t["tax"]))
        if t.get("credit"):
            lines.append((need("credit"), t["credit"], Decimal(0), t["tax"]))
            lines.append((need("credit_offset"), Decimal(0), t["credit"], t["tax"]))
    return lines


def explain_text(result):
    """'Por que este imposto?' in plain language."""
    out = []
    for e in result["explanation"]:
        crit = ", ".join(f"{k} = {v}" for k, v in e["criteria"].items()) or "regra geral"
        v = e["values"]
        parts = [f"{k} {v[k]}" for k in ("base", "rate", "amount", "withheld", "credit", "charged") if v.get(k) is not None]
        where = f"item {e['item'] + 1}" if e["item"] is not None else "documento"
        out.append(f"{e['tax']} ({where}): regra {e['rule_id']} \"{e['rule']}\" porque {crit}; " + ", ".join(parts))
    return out


# --------------------------------------------------------------------------- database (runtime only)

_CACHE = {"version": None, "data": None}


def load():
    """Rules, tables and attributes, cached by the version in tax.state (RNF-049-01)."""
    v = ana.sql_value("SELECT version FROM tax.state")
    if _CACHE["version"] == v and _CACHE["data"] is not None:
        return _CACHE["data"]
    data = Data(
        taxes=ana.sql("SELECT code, name, sequence, scope, roles FROM tax.tax WHERE active"),
        rules=ana.sql("SELECT id, tax, name, valid_from, valid_to, criteria, formulas, status, version "
                      "FROM tax.rule WHERE status = 'active'"),
        tables=ana.sql("SELECT table_name, key, valid_from, valid_to, value, data FROM tax.table_row"),
        attributes=ana.sql("SELECT entity, code, value_type, source FROM tax.attribute"),
        values=ana.sql("SELECT entity, entity_id, attribute, value, valid_from, valid_to FROM tax.attribute_value"),
        indicators=ana.sql("SELECT code, kind, definition FROM tax.indicator"),
        version=v)
    for r in data.rules:
        r["criteria"] = _json(r["criteria"])
        r["formulas"] = _json(r["formulas"]) if not isinstance(r["formulas"], list) else r["formulas"]
    _CACHE.update(version=v, data=data)
    return data


def _registry(entity, ident):
    if ident is None:
        return None
    if entity == "company":
        return ana.sql_one("SELECT row_to_json(c)::text AS j FROM base.company c ORDER BY id LIMIT 1")
    q = {"party": "SELECT row_to_json(p)::text AS j FROM base.party p WHERE id = $1::int",
         "item": "SELECT row_to_json(p)::text AS j FROM base.product p WHERE code = $1",
         "contract": "SELECT row_to_json(p)::text AS j FROM projects.project p WHERE code = $1"}[entity]
    return ana.sql_one(q, str(ident) if entity != "party" else int(ident))


def _row(entity, ident, cache=None):
    """The registry row; `cache` (a dict) keeps the rows a batch already read (burden_rates, L-071)."""
    key = ("row", entity, None if entity == "company" else str(ident))
    if cache is not None and key in cache:
        return cache[key]
    r = _registry(entity, ident)
    row = json.loads(r["j"]) if r and r.get("j") else None
    if cache is not None:
        cache[key] = row
    return row


def _prefetch(documents, cache):
    """One read each for the company, the contracts and the parties of many documents (L-071)."""
    cache.setdefault(("row", "company", None), _row("company", 1))
    codes = sorted({str(d["contract"]) for d in documents if d.get("contract")})
    for r in (ana.sql("SELECT code, row_to_json(p)::text AS j FROM projects.project p WHERE code = ANY($1)", codes)
              if codes else []):
        cache[("row", "contract", r["code"])] = json.loads(r["j"])
    for c in codes:
        cache.setdefault(("row", "contract", c), None)
    ids = {int(d["recipient"]) for d in documents
           if isinstance(d.get("recipient"), (int, str)) and str(d["recipient"]).isdigit()}
    ids |= {int(cache[("row", "contract", c)]["customer_id"]) for c in codes
            if cache[("row", "contract", c)] and cache[("row", "contract", c)].get("customer_id")}
    for r in (ana.sql("SELECT id, row_to_json(p)::text AS j FROM base.party p WHERE id = ANY($1::int[])", sorted(ids))
              if ids else []):
        cache[("row", "party", str(r["id"]))] = json.loads(r["j"])
    for i in ids:
        cache.setdefault(("row", "party", str(i)), None)


def normalize(document, data, cache=None):
    """Caller's document → normalized document with every attribute valid on the date of the fact."""
    if not isinstance(document, dict):
        raise TaxError("TAX_DOCUMENT", "documento inválido")
    day = as_date(document.get("date"))
    company = _row("company", 1, cache) or {}
    recipient = document.get("recipient")
    rec_row = _row("party", recipient, cache) if isinstance(recipient, (int, str)) and str(recipient).isdigit() else None
    rec_explicit = recipient if isinstance(recipient, dict) else {}
    contract_code = document.get("contract")
    con_row = _row("contract", contract_code, cache) if contract_code else None
    if rec_row is None and con_row and con_row.get("customer_id"):
        rec_row = _row("party", con_row["customer_id"], cache)
    items = []
    codes = sorted({str(it.get("code") or it.get("product")) for it in document.get("items") or []
                    if it.get("code") or it.get("product")})
    products = {r["code"]: json.loads(r["j"]) for r in ana.sql(
        "SELECT code, row_to_json(p)::text AS j FROM base.product p WHERE code = ANY($1)", codes)} if codes else {}
    for it in document.get("items") or []:
        q = fx.dec(it.get("quantity", 1))
        price = fx.dec(it.get("unit_price", 0))
        disc = fx.dec(it.get("discount", 0))
        amount = fx.dec(it["amount"]) if it.get("amount") is not None else money(q * price - disc)
        code = it.get("code") or it.get("product")
        prow = products.get(str(code)) if code else None              # one read for all the items
        items.append({"amount": amount, "quantity": q, "unit_price": price, "discount": disc,
                      **{k: fx.dec(it[k]) for k in ACCESSORY if it.get(k) is not None},
                      "attributes": attributes_of(data, "item", code, prow, day, it.get("attributes"))})
    if not items:
        raise TaxError("TAX_DOCUMENT", "documento sem itens")
    for k in ACCESSORY:
        if document.get(k):
            prorate(items, k, document[k])
    return {
        "date": day.isoformat(),
        "doc": {"operation": document.get("operation"), **(document.get("attributes") or {})},
        "emitter": attributes_of(data, "company", company.get("id"), company, day, document.get("emitter")),
        "recipient": attributes_of(data, "party", (rec_row or {}).get("id"), rec_row, day, rec_explicit),
        "contract": attributes_of(data, "contract", contract_code, con_row, day, None) if contract_code else {},
        "items": items,
    }


def prorate(items, key, value):
    """Spreads a cost of the document (freight, insurance, other costs) over the items in proportion to their
    amounts; the last item takes the rounding remainder, so the parts always add up to the value."""
    value = money(value)
    total = sum((fx.dec(i["amount"]) for i in items), Decimal(0))
    left = value
    for n, it in enumerate(items):
        if n == len(items) - 1:
            part = left
        else:
            part = money(value * fx.dec(it["amount"]) / total) if total else money(value / len(items))
        it[key] = fx.dec(it.get(key) or 0) + part
        left -= part
    return items


def _first_of_month(d):
    return d.replace(day=1)


def _add_months(d, n):
    y, m = divmod(d.month - 1 + n, 12)
    return d.replace(year=d.year + y, month=m + 1, day=1)


def indicator_value(data, code, day, doc_total=Decimal(0), depth=0):
    """Generic indicators: account sums over a window of months, or formulas over other indicators."""
    if depth > 10:
        raise fx.FormulaError("indicadores em ciclo")
    ind = data.indicators.get(code)
    if ind is None:
        raise fx.FormulaError(f"indicador desconhecido: {code}")
    d = _json(ind["definition"])
    if ind["kind"] == "formula":
        c = fx.validate([["amount", d["expression"]]])
        return fx.evaluate(c, {}, {"indicator": lambda c2: indicator_value(data, c2, day, doc_total, depth + 1)})["amount"]
    months = int(d.get("months", 12))
    start = _first_of_month(day)
    window_from = _add_months(start, -months)
    sign = 1 if d.get("side", "credit") == "credit" else -1        # credit - debit, or debit - credit
    prefixes = [str(p) + "%" for p in d.get("account_prefixes", [])]
    exclude = [str(p) + "%" for p in d.get("exclude_prefixes", [])] or ["~none~"]

    def total(f, t):
        return fx.dec(ana.sql_value(
            "SELECT COALESCE(sum((l.credit - l.debit) * $5::int), 0) FROM finance.journal_line l "
            "JOIN finance.journal_entry e ON e.id = l.entry_id "
            "WHERE l.account LIKE ANY($1::text[]) AND NOT l.account LIKE ANY($2::text[]) "
            "  AND e.entry_date >= $3 AND e.entry_date < $4", prefixes, exclude, f, t, sign))
    value = total(window_from, start)
    if d.get("start_rule") == "annualize":
        act = ana.sql_value("SELECT activity_start FROM base.company ORDER BY id LIMIT 1")
        if act is not None and as_date(act) > window_from:
            first = _first_of_month(as_date(act))
            active = (start.year - first.year) * 12 + (start.month - first.month)
            if active <= 0:       # first month of activity: the month itself (plus this document), annualized
                current = total(start, _add_months(start, 1)) + (fx.dec(doc_total) if d.get("include_document") else 0)
                return current * months
            value = total(first, start) / active * months
    return value


def calculate(document, record=None, data=None, cache=None):
    """Calculates a document. record = (doc_kind, doc_ref) stores the calculation (RF-049-11). `data`: the rules of a
    scenario (spec 069, `with_drafts`) instead of the ones in force. `cache`: a dict shared by the documents of one
    batch (burden_rates): registry rows and indicator values are read once for all of them (L-071)."""
    started = time.perf_counter()
    data = data or load()
    doc = normalize(document, data, cache)
    total = sum((i["amount"] for i in doc["items"]), Decimal(0))
    day = as_date(doc["date"])
    fixed = {k: fx.dec(v) for k, v in (document.get("indicators") or {}).items()}   # simulations and test cases

    def indicator(code):
        if code in fixed:
            return fixed[code]
        if cache is None:
            return indicator_value(data, code, day, total)
        key = ("indicator", code, day, total)
        if key not in cache:
            cache[key] = indicator_value(data, code, day, total)
        return cache[key]
    result = compute(doc, data, indicator, company_value=lambda name, at: ana.value(name, at=at))
    result["postings"] = [{"account": a, "debit": d, "credit": c, "tax": t} for a, d, c, t in postings(result, data)]
    result["input"] = doc
    result["elapsed_ms"] = round((time.perf_counter() - started) * 1000, 1)
    if record:
        save(result, *record)
    return result


def save(result, kind, ref):
    """Stores the calculation with its document (RF-049-11); returns its id."""
    doc = result["input"]
    body = {k: v for k, v in result.items() if k not in ("input", "elapsed_ms")}
    payload = canonical({"input": doc, "result": body})
    result["calculation"] = ana.sql_value(
        "INSERT INTO tax.calculation (doc_kind, doc_ref, fact_date, input, rules, result, hash, created_by) "
        "VALUES ($1, $2, $3, $4::text::jsonb, $5::text::jsonb, $6::text::jsonb, $7, $8) RETURNING id",
        kind, str(ref), as_date(doc["date"]), canonical(doc), canonical(result["rules"]), canonical(body),
        hashlib.sha256(payload.encode()).hexdigest(), ana.context.user)
    return result["calculation"]


def burden_rate(document, sample=Decimal("10000.00"), data=None, cache=None):
    """Share of the revenue that the emitter pays in taxes for a document like this one (projections and margins):
    calculated by the rules on a sample amount, never by a rate typed in a program."""
    doc = dict(document)
    doc["items"] = [{"description": "amostra", "quantity": 1, "unit_price": sample}]
    r = calculate(doc, data=data, cache=cache)
    return (r["totals"]["amount"] / sample).quantize(Decimal("0.000001"))


def burden_rates(documents, sample=Decimal("10000.00"), data=None):
    """burden_rate of many documents (a portfolio of projects): the rules, the company, the contracts, the parties
    and the indicators are read once for all (L-071). Returns, in order, the rate or the TaxError of each one."""
    documents = list(documents)
    if not documents:
        return []
    data, cache = data or load(), {}
    _prefetch(documents, cache)
    out = []
    for d in documents:
        try:
            out.append(burden_rate(d, sample, data, cache))
        except TaxError as e:
            out.append(e)
    return out


def with_drafts(drafts, tables=()):
    """The rules in force plus draft rules as if active from a date — only in memory, for a scenario (spec 069, D2).
    `drafts`: [(rule id, from date)]. A draft takes the place of the active rules of the same tax and the same
    criteria from that date on; with other criteria it sits beside them (the most specific wins, as always).
    `tables`: proposed table rows (spec 070) — each closes the row of the same table and key on the eve of its date."""
    base = load()
    if not drafts and not tables:
        return base
    if not drafts:
        return Data(taxes=base.taxes, rules=base.rules, tables=table_rows_with(base.tables, tables), attributes=base.attributes,
                    values=base.values, indicators=list(base.indicators.values()),
                    version=("scenario", base.version, (), canonical(list(tables))))
    ids = [int(i) for i, _ in drafts]
    rows = {r["id"]: r for r in ana.sql("SELECT id, tax, name, valid_from, valid_to, criteria, formulas, status, version "
                                        "FROM tax.rule WHERE id = ANY($1) AND status = 'draft'", ids)}
    missing = [i for i in ids if i not in rows]
    if missing:
        raise TaxError("TAX_DRAFT_NOT_FOUND", f"regra em rascunho não encontrada: {', '.join(map(str, missing))}")
    rules = [dict(r) for r in base.rules]
    for rid, start in drafts:
        d = dict(rows[int(rid)])
        d["criteria"] = _json(d["criteria"])
        d["formulas"] = _json(d["formulas"]) if not isinstance(d["formulas"], list) else d["formulas"]
        start = as_date(start) if start else as_date(d["valid_from"])
        d["valid_from"] = max(as_date(d["valid_from"]), start)
        d["status"] = "active"
        until = d["valid_from"] - datetime.timedelta(days=1)
        for r in rules:
            if r["tax"] == d["tax"] and canonical(r["criteria"]) == canonical(d["criteria"]) \
                    and (r.get("valid_to") is None or as_date(r["valid_to"]) > until):
                r["valid_to"] = until
        rules.append(d)
    return Data(taxes=base.taxes, rules=rules, tables=table_rows_with(base.tables, tables), attributes=base.attributes,
                values=base.values, indicators=list(base.indicators.values()),
                version=("scenario", base.version, tuple(sorted(drafts, key=str)), canonical(list(tables))))


def table_rows_with(current, proposed):
    """Table rows with proposed ones (spec 070): a proposed row starts at its date and the row of the same table and
    key that would still be valid then ends on the eve — the same thing the approval writes."""
    if not proposed:
        return current
    rows = [dict(t) for t in current]
    for p in proposed:
        start = as_date(p["valid_from"])
        for r in rows:
            if r["table_name"] == p["table_name"] and str(r["key"]) == str(p["key"]) \
                    and (r.get("valid_from") is None or as_date(r["valid_from"]) < start) \
                    and (r.get("valid_to") is None or as_date(r["valid_to"]) >= start):
                r["valid_to"] = start - datetime.timedelta(days=1)
        rows.append({"table_name": p["table_name"], "key": str(p["key"]), "valid_from": start,
                     "valid_to": as_date(p["valid_to"]) if p.get("valid_to") else None,
                     "value": None if p.get("value") is None else Decimal(str(p["value"])), "data": dict(p.get("data") or {})})
    return rows


def account(role_target):
    """A role target is a finance.default_account key or an account code."""
    return ana.sql_value("SELECT CASE WHEN $1 ~ '^[0-9]+(\\.[0-9]+)*$' THEN $1 ELSE finance.account_for($1) END",
                         str(role_target))
