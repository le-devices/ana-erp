# ana:description Formação de preço: aplica o esquema da empresa linha a linha — preço de tabela, descontos, ajuste, frete, financeiro e impostos — com a explicação
# ana:kind library
"""Pricing engine (spec 078, D1–D4, RF-078-01, RNF-078-01, RNF-078-04; plan §3).

    from ana_lib.pricing import engine
    r = engine.calculate({"side": "sales", "date": "2026-03-10",
                          "party": {"id": 12, "group": "DISTRIBUIDOR", "region": "SP"},
                          "doc": {"channel": "balcao", "price_list": None},
                          "lines": [{"item": {"id": 7, "code": "X", "group": "SENSORES", "price": "10.00"},
                                     "quantity": 120, "price": None}],
                          "financial_pct": "2", "tax_rate": "0.06"})

`compute()` is pure (no database): the scheme, the components and the rules come in a Data; the runtime tests drive
it with data in memory. The engine knows no component by name except the external ones it is handed (the payment
term's percent, the tax engine's rate and the person's manual price): the list price is "the component of kind
price", discounts are "kind discount", and so on — a new component is data (RNF-078-04).

Each line: the starting price (the rule in force for the price component, else the item's price), then every line of
the scheme in order — the rule chosen by specificity (rules.choice, shared with the tax engine), the amount over the
base the line asks for, rounded — and the net unit price. Every amount says where it came from.
"""

import datetime
from decimal import Decimal, ROUND_HALF_UP

from ana_lib.rules import choice as rc
from ana_lib.tax import formula as fx

ROOTS = ("doc", "party", "item", "line")      # what a pricing formula may name (plan §2)
ZERO = Decimal(0)
CENT = Decimal("0.01")
HUNDRED = Decimal(100)
_CACHE = {"version": None, "data": None}


class PricingError(Exception):
    def __init__(self, code, message, detail=None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.detail = detail or {}


class Data:
    """Everything the engine reads, as plain data. `load()` fills it from the database; tests build it by hand."""

    def __init__(self, components=(), schemes=(), rules=(), version=0):
        self.components = {c["code"]: c for c in components}
        self.schemes = list(schemes)
        self.rules = {}
        for r in rules:
            self.rules.setdefault(r["component"], []).append(r)
        self.version = version


def dec(v):
    return ZERO if v is None else fx.dec(v)


def money(v, places=2):
    return dec(v).quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)


def env_of(doc, line):
    """The paths a rule's criteria may name (plan §2)."""
    party, d, item = doc.get("party") or {}, doc.get("doc") or {}, line.get("item") or {}
    return {"party.id": party.get("id"), "party.group": party.get("group"), "doc.region": party.get("region") or d.get("region"),
            "doc.channel": d.get("channel"), "doc.price_list": d.get("price_list"), "doc.side": doc.get("side", "sales"),
            "item.id": item.get("id"), "item.code": item.get("code"), "item.group": item.get("group"),
            "line.quantity": dec(line.get("quantity"))}


def scheme_for(doc, data, day):
    env = {"doc.side": doc.get("side", "sales"), "doc.channel": (doc.get("doc") or {}).get("channel"),
           "party.group": (doc.get("party") or {}).get("group"), "party.id": (doc.get("party") or {}).get("id")}
    rules = [{**s, "id": s.get("id") or s["code"], "criteria": {**(s.get("criteria") or {}), "doc.side": s["side"]}}
             for s in data.schemes]
    try:
        s = rc.choose(rules, env, day)
    except rc.Conflict as e:
        raise PricingError("PRICE_SCHEME_CONFLICT", f"esquemas igualmente específicos: {', '.join(r['code'] for r in e.rules)}",
                           {"schemes": [r["code"] for r in e.rules]}) from None
    if s is None:
        raise PricingError("PRICE_NO_SCHEME", "nenhum esquema de preço vale para este documento nesta data")
    return s


def rule_for(component, env, data, day):
    try:
        return rc.choose(data.rules.get(component, []), env, day)
    except rc.Conflict as e:
        raise PricingError("PRICE_RULE_CONFLICT",
                           "regras de preço igualmente específicas para o mesmo caso: " +
                           "; ".join(f"{r['id']} {r.get('name', '')}".strip() for r in e.rules),
                           {"rules": [{"id": r["id"], "name": r.get("name")} for r in e.rules]}) from None


def bracket_value(brackets, quantity):
    """The value of the last bracket whose `from` the quantity reaches (ascending, inclusive)."""
    out = None
    for b in sorted(brackets or [], key=lambda x: dec(x["from"])):
        if quantity >= dec(b["from"]):
            out = dec(b["value"])
    return out


def rule_amount(comp, rule, base, quantity, env):
    """The amount of a component's rule over its base (money of the line)."""
    calc = comp["calc"]
    if rule.get("formula"):
        scope = {**env, "line.base": base}
        try:
            compiled = fx.validate([["amount", rule["formula"]]], paths=set(scope), roots=ROOTS)
            vals = fx.evaluate(compiled, scope, {})
        except fx.FormulaError as e:
            raise PricingError("PRICE_FORMULA", f"regra {rule.get('id')}: {e.message}") from None
        return dec(vals.get("amount")), f"fórmula {rule['formula']}"
    if calc == "bracket":
        v = bracket_value(rule.get("brackets"), quantity)
        if v is None:
            return ZERO, "nenhuma faixa alcançada"
        return base * v / HUNDRED, f"{v.normalize():f}% da faixa"
    v = dec(rule.get("value"))
    if calc == "percent":
        return base * v / HUNDRED, f"{v.normalize():f}%"
    if calc == "per_unit":
        return v * quantity, f"{v} por unidade"
    return v, f"{v} na linha"


def compute(doc, data):
    """The price of each line and the totals, with the explanation (plan §3). Pure."""
    day = rc.as_date(doc.get("date"))
    scheme = scheme_for(doc, data, day)
    out_lines, totals = [], {}
    for n, line in enumerate(doc.get("lines") or [], 1):
        qty = dec(line.get("quantity"))
        if qty <= 0:
            raise PricingError("PRICE_QUANTITY", f"linha {n}: quantidade deve ser maior que zero")
        env = env_of(doc, line)
        gross = subtotal = ZERO
        list_price, steps, manual_pct = None, [], None
        for sl in sorted(scheme["lines"], key=lambda x: x["step"]):
            comp = data.components.get(sl["component"])
            if comp is None:
                raise PricingError("PRICE_COMPONENT", f"o esquema {scheme['code']} cita o componente {sl['component']}, que não existe")
            kind, sign = comp["kind"], sl.get("sign", "add")
            base = gross if sl.get("base", "price") == "price" else subtotal
            rule, amount, how = None, ZERO, ""
            if kind == "price":
                rule = rule_for(comp["code"], env, data, day)
                if rule is not None:
                    a, how = rule_amount(comp, rule, ZERO, qty, env)
                    unit = money(a / qty, 4) if comp["calc"] != "per_unit" else money(rule["value"], 4)
                else:
                    unit, how = money((line.get("item") or {}).get("price"), 4), "preço do cadastro do item"
                list_price = unit
                amount = money(unit * qty)
                gross = subtotal = amount
                steps.append(step(sl, comp, base, amount, rule, how))
                continue
            if comp["calc"] == "external":
                amount, how = external(comp, sl, line, doc, subtotal, qty)
                if comp["code"] == "manual" or kind == "discount" and sl.get("editable"):
                    manual_pct = (amount / subtotal * HUNDRED).quantize(CENT) if subtotal else ZERO
            else:
                rule = rule_for(comp["code"], env, data, day)
                if rule is not None:
                    amount, how = rule_amount(comp, rule, base, qty, env)
            amount = money(amount, comp.get("decimals", 2))
            if sign == "subtract":
                subtotal -= amount
            elif sign == "add":
                subtotal += amount
            if amount or rule is not None or comp["calc"] == "external":
                steps.append(step(sl, comp, base, amount, rule, how))
            if sign == "inform":
                totals[comp["code"]] = totals.get(comp["code"], ZERO) + amount
        if list_price is None:
            raise PricingError("PRICE_NO_LIST_PRICE", f"o esquema {scheme['code']} não tem a linha do preço de partida")
        net = money(subtotal)
        out_lines.append({"line": n, "item": (line.get("item") or {}).get("code"), "quantity": qty, "list_price": list_price,
                          "gross": gross, "net_total": net, "net_price": money(net / qty, 2), "manual_pct": manual_pct,
                          "steps": steps})
    subtotal = sum((l["net_total"] for l in out_lines), ZERO)
    return {"scheme": {"code": scheme["code"], "version": scheme.get("version", 1), "name": scheme.get("name")},
            "date": day.isoformat(), "lines": out_lines, "subtotal": subtotal,
            "informed": {k: money(v) for k, v in totals.items()}, "data_version": data.version}


def external(comp, sl, line, doc, subtotal, qty):
    """The values that come from elsewhere: the person's price (manual), the payment term, the tax engine."""
    code, kind = comp["code"], comp["kind"]
    if kind == "financial":
        pct = dec(doc.get("financial_pct"))
        return subtotal * pct / HUNDRED, f"condição de pagamento: {pct.normalize():f}%" if pct else "condição sem acréscimo"
    if kind == "tax":
        rate = dec(doc.get("tax_rate"))
        return subtotal * rate, (f"motor de impostos: {(rate * HUNDRED).quantize(CENT)}% da receita" if rate
                                 else "impostos não estimados")
    if code == "manual" or sl.get("editable"):
        wanted = line.get("price")
        if wanted in (None, ""):
            return ZERO, "sem ajuste"
        target = money(dec(wanted) * qty)
        diff = subtotal - target                     # > 0: a discount; < 0: a surcharge typed by the person
        return diff, f"preço digitado {money(wanted)} por unidade"
    return ZERO, ""


def step(sl, comp, base, amount, rule, how):
    return {"step": sl["step"], "component": comp["code"], "name": sl.get("label") or comp["name"], "kind": comp["kind"],
            "sign": sl.get("sign", "add"), "base": money(base), "amount": amount,
            "rule": None if rule is None else {"id": rule.get("id"), "name": rule.get("name"), "version": rule.get("version", 1)},
            "how": how}


# ------------------------------------------------------------------ data from the database (cached by version)
def load():
    """Schemes, components and rules, cached by the version in pricing.state (RNF-078-01)."""
    import ana
    v = ana.sql_value("SELECT version FROM pricing.state")
    if _CACHE["version"] == v and _CACHE["data"] is not None:
        return _CACHE["data"]
    data = Data(
        components=ana.sql("SELECT code, name, kind, calc, decimals, role FROM pricing.component"),
        schemes=ana.sql("SELECT id, code, version, name, side, criteria, lines, valid_from, valid_to, status "
                        "FROM pricing.scheme WHERE status = 'active'"),
        rules=ana.sql("SELECT id, component, name, criteria, value, brackets, formula, currency, valid_from, valid_to, "
                      "status, version FROM pricing.rule WHERE status = 'active'"),
        version=v)
    for s in data.schemes:
        s["criteria"] = _json(s["criteria"])
        s["lines"] = _json(s["lines"])
    for rs in data.rules.values():
        for r in rs:
            r["criteria"] = _json(r["criteria"])
            r["brackets"] = _json(r["brackets"]) if r["brackets"] is not None else None
    _CACHE.update(version=v, data=data)
    return data


def _json(v):
    import json
    return json.loads(v) if isinstance(v, str) else v


def calculate(doc, data=None):
    return compute(doc, data or load())


def sales_document(customer, items, date=None, payment_term=None, channel=None, price_list=None):
    """The document the engine prices, read from the ERP: the customer (group, state), each item (code, group, the
    registry's price), the payment term's percent and the tax engine's share of revenue. `items`: [{product (code),
    quantity, price?}]. One query per source, never one per line."""
    import ana
    from ana_lib.finance import terms
    party = ana.sql_one("SELECT id, kind, price_group, state FROM base.party WHERE id = $1", customer)
    if not party:
        raise PricingError("PRICE_PARTY", f"cliente {customer} não encontrado")
    codes = sorted({str(i["product"]).strip().upper() for i in items})
    products = {r["code"]: r for r in ana.sql(
        "SELECT id, code, item_group, price, kind FROM base.product WHERE code = ANY($1) AND active", codes)}
    missing = [c for c in codes if c not in products]
    if missing:
        raise PricingError("PRICE_ITEM", f"item inexistente ou inativo: {', '.join(missing)}")
    term = terms.term_for(customer, payment_term)
    from ana_lib.tax import engine as tax
    service = any(products[str(i["product"]).strip().upper()]["kind"] == "service" for i in items)
    try:
        tax_rate = tax.burden_rate({"operation": "service_sale" if service else "goods_sale", "recipient": customer,
                                    "date": date})
    except (tax.TaxError, ana.Error):     # no tax rules for this case: the line says the taxes were not estimated
        tax_rate = ZERO
    return {"side": "sales", "date": date,
            "party": {"id": party["id"], "group": party["price_group"], "region": party["state"]},
            "doc": {"channel": channel, "price_list": price_list, "payment_term": term and term["code"]},
            "financial_pct": term["adjust_pct"] if term else 0, "tax_rate": tax_rate,
            "lines": [{"item": {"id": products[c]["id"], "code": c, "group": products[c]["item_group"],
                                "price": products[c]["price"]},
                       "quantity": i["quantity"], "price": i.get("price")}
                      for i in items for c in [str(i["product"]).strip().upper()]]}


def today():
    return datetime.date.today()
