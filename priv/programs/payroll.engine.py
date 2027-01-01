# ana:description Motor da folha: calcula em ordem as rubricas vigentes do vínculo, cada valor com a sua explicação
# ana:kind library
"""Spec 073, etapa 2a (T-073-02, part of T-073-04; RF-073-03, RF-073-04, D3, D4, RNF-073-03).

A rubric (payroll.item) is a rule of the tax engine's kind: closed formulas in the language of tax.formula, opened
with the payroll's roots and functions, valid from a date, for the categories in its criteria. `compute()` is pure:
the facts of one person in one competence come in; the rubrics that apply come out in their order, each with the
values of its formulas and the table rows it read (name, key and validity). The same facts give the same result (D4).

Roots of a formula:
  employee.*  — the person and the bond (category, admission…), as the caller gives them
  contract.*  — the terms valid in the competence (salary, salary_unit, weekly_hours, cbo, union_code…)
  period.*    — the competence (date = its first day; days, workdays, rest_days, hours… as the caller gives them)
  variable.*  — what was entered for the month (variable.HE50 = 10 hours); absent when nothing was entered
Functions, besides the generic ones (round, floor, ceil, min, max, abs, has, table, has_row, bracket):
  item('CODE'[, 'field'])  — a rubric already calculated: amount by default, or quantity, base or rate; 0 if it did
                             not apply
  base_of('inss')          — the earnings minus the deductions calculated so far that enter that base (inss, irrf,
                             fgts or union)
  dependents('irrf')       — how many dependents count for the IRRF ('irrf') or the salário-família ('family')
Nothing is rounded out of sight (RNF-073-03): an amount with more than two decimals is refused, and the formula says
how it rounds (round, floor or ceil). No rubric, table or rate is named here: all of it is data (P21).
"""

from decimal import Decimal

from ana_lib.tax import engine as tax_engine, formula as fx

ROOTS = ("employee", "contract", "period", "variable")
OUTPUTS = ("quantity", "base", "rate", "amount")
REQUIRED = ("amount",)
FUNCTIONS = {**{k: fx.FUNCTIONS[k] for k in fx.GENERIC}, "item": (1, 2), "base_of": (1, 1), "dependents": (1, 1)}
LITERAL = {
    "has": "has recebe o caminho entre aspas, ex.: has('variable.HE50')",
    "item": "item recebe o código da rubrica entre aspas, ex.: item('SALARIO')",
    "base_of": "base_of recebe a incidência entre aspas: base_of('inss'), base_of('irrf'), base_of('fgts') ou base_of('union')",
    "dependents": "dependents recebe o tipo entre aspas: dependents('irrf') ou dependents('family')",
}
KINDS = {"earning": "provento", "deduction": "desconto", "base": "base", "informative": "informativa"}
INCIDENCES = {"inss": "INSS", "irrf": "IRRF", "fgts": "FGTS", "union": "contribuição sindical"}
DEPENDENT_KINDS = {"irrf": "income_tax", "family": "family_allowance"}
CRITERIA = {"category": "categorias do vínculo", "union": "sindicato"}
CENT = Decimal("0.01")


def validate(formulas):
    """The rubric's formulas in the payroll's language: [(name, compiled)]; raises fx.FormulaError."""
    return fx.validate([list(f) for f in formulas], None, ROOTS, OUTPUTS, REQUIRED, FUNCTIONS, (), LITERAL)


def check(item):
    """What a rubric must be before it is saved or activated; raises ana.Error saying what to fix."""
    code = str(item.get("code") or "")
    if item.get("kind") not in KINDS:
        raise ana.ParamError(f"rubrica {code}: tipo {item.get('kind')}: use " + ", ".join(KINDS), "kind")
    wrong = [i for i in item.get("incidences") or () if i not in INCIDENCES]
    if wrong:
        raise ana.ParamError(f"rubrica {code}: incidência desconhecida {', '.join(wrong)}: use " + ", ".join(INCIDENCES),
                             "incidences")
    if item.get("incidences") and item["kind"] not in ("earning", "deduction"):
        raise ana.ParamError(f"rubrica {code}: só provento ou desconto entra numa base (incidências)", "incidences")
    crit = item.get("criteria") or {}
    if not isinstance(crit, dict) or set(crit) - set(CRITERIA):
        raise ana.ParamError(f"rubrica {code}: critérios aceitos: " + ", ".join(CRITERIA), "criteria")
    try:
        return validate(item["formulas"])
    except fx.FormulaError as e:
        raise ana.Error("PAYROLL_FORMULA", f"rubrica {code}: {e.text()}", {"item": code, "formula": e.formula}) from None


def applies(item, facts, day):
    """Active, valid on the competence's date and, when the criteria say so, for this category and union."""
    if item.get("status", "active") != "active" or not tax_engine.valid_on(item, day):
        return False
    crit = item.get("criteria") or {}
    category = str((facts.get("employee") or {}).get("category") or "")
    if "category" in crit:
        allowed = crit["category"] if isinstance(crit["category"], list) else [crit["category"]]
        if category not in [str(c) for c in allowed]:
            return False
    if "union" in crit and (facts.get("contract") or {}).get("union_code") != crit["union"]:
        return False
    return True


class Data:
    """The rubrics and the payroll's tables, as plain data (the caller loads them; the tests build them by hand)."""

    def __init__(self, items=(), tables=()):
        self.items = sorted(items, key=lambda i: (int(i.get("sequence", 100)), i["code"]))
        self.tables = tax_engine.Data(tables=tables)
        self._compiled = {}

    def compiled(self, item):
        key = (item.get("id"), item["code"], item.get("version"))
        c = self._compiled.get(key)
        if c is None:
            c = self._compiled[key] = check(item)
        return c


def _env(facts, period):
    env = {}
    for root, values in (("employee", facts.get("employee")), ("contract", facts.get("contract")), ("period", period),
                         ("variable", facts.get("variables"))):
        for k, v in (values or {}).items():
            env[f"{root}.{k}"] = fx.dec(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else v
    return env


def _plain(v):
    return str(v) if isinstance(v, Decimal) else v


def compute(facts, period, data):
    """facts: {employee, contract, dependents, variables} of one person; period: {date, ...} of the competence.
    Returns {lines, earnings, deductions, net, bases}; each line says what it calculated and from where (D4)."""
    day = tax_engine.as_date(period["date"])
    env = _env(facts, period)
    lines, done = [], {}

    def base_of(name):
        if name not in INCIDENCES:
            raise fx.FormulaError(f"incidência desconhecida: {name} (use {', '.join(INCIDENCES)})")
        total = Decimal(0)
        for ln in lines:
            if name in ln["incidences"]:
                total += ln["amount"] if ln["kind"] == "earning" else -ln["amount"]
        return total

    def item_value(code, field="amount"):
        if field not in OUTPUTS:
            raise fx.FormulaError(f"campo de rubrica desconhecido: {field} (use {', '.join(OUTPUTS)})")
        ln = done.get(code)
        v = None if ln is None else ln.get(field)
        return Decimal(0) if v is None else v

    def dependents(kind):
        flag = DEPENDENT_KINDS.get(kind)
        if flag is None:
            raise fx.FormulaError(f"tipo de dependente desconhecido: {kind} (use {', '.join(DEPENDENT_KINDS)})")
        return Decimal(sum(1 for d in facts.get("dependents") or () if d.get(flag) and tax_engine.valid_on(d, day)))

    for it in data.items:
        if not applies(it, facts, day):
            continue
        read = []

        def used(name, key, field=None, read=read):
            rows = [t for t in data.tables.tables if t["table_name"] == name and str(t["key"]) == str(key)
                    and tax_engine.valid_on(t, day)]
            if rows:
                read.append(_row(rows[0]))
            return data.tables.table(name, key, day, field)

        def bracket(name, group, value, field, read=read):
            out = data.tables.bracket(name, group, value, field, day)
            v = fx.dec(value)
            rows = sorted((t for t in data.tables.tables if t["table_name"] == name
                           and str(t["key"]).split("/")[0] == str(group) and tax_engine.valid_on(t, day)),
                          key=lambda t: fx.dec(t["value"]))
            read.append(_row(next(t for t in rows if v <= fx.dec(t["value"]))))
            return out

        funcs = {"table": used, "has_row": lambda name, key: data.tables.has_row(name, key, day), "bracket": bracket,
                 "item": item_value, "base_of": base_of, "dependents": dependents}
        try:
            values = fx.evaluate(data.compiled(it), env, funcs)
        except fx.FormulaError as e:
            raise ana.Error("PAYROLL_FORMULA", f"rubrica {it['code']} ({it['name']}): {e.text()}",
                            {"item": it["code"], "formula": e.formula}) from None
        if "applies" in values and not values["applies"]:
            continue
        amount = fx.dec(values["amount"])
        if amount != amount.quantize(CENT):
            raise ana.Error("PAYROLL_ROUNDING", f"rubrica {it['code']} ({it['name']}): o valor {amount} tem mais de dois "
                            "decimais; diga na fórmula como arredondar: round(…, 2), floor(…, 2) ou ceil(…, 2)",
                            {"item": it["code"]})
        ln = {"code": it["code"], "name": it["name"], "kind": it["kind"], "nature": it.get("nature"),
              "incidences": list(it.get("incidences") or ()), "item_id": it.get("id"), "version": it.get("version"),
              "valid_from": str(tax_engine.as_date(it["valid_from"])), "amount": amount.quantize(CENT)}
        for k in ("quantity", "base", "rate"):
            if values.get(k) is not None:
                ln[k] = fx.dec(values[k])
        ln["explanation"] = {"formulas": [[n, e] for n, e in it["formulas"]],
                             "values": {k: _plain(v) for k, v in values.items()}, "tables": read}
        lines.append(ln)
        done[it["code"]] = ln
    earnings = sum((ln["amount"] for ln in lines if ln["kind"] == "earning"), Decimal(0))
    deductions = sum((ln["amount"] for ln in lines if ln["kind"] == "deduction"), Decimal(0))
    return {"date": str(day), "lines": lines, "earnings": earnings, "deductions": deductions,
            "net": earnings - deductions, "bases": {k: base_of(k) for k in INCIDENCES}}


def _row(t):
    return {"table": t["table_name"], "key": str(t["key"]),
            "valid_from": None if t.get("valid_from") is None else str(tax_engine.as_date(t["valid_from"])),
            "valid_to": None if t.get("valid_to") is None else str(tax_engine.as_date(t["valid_to"]))}
