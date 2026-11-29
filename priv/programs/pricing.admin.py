# ana:description Preço: manter regras e tabelas — validar, encerrar a regra anterior, conferir conflitos e casos de teste antes de valer, quatro olhos acima do limite
# ana:kind library
"""Spec 078 (T-078-03, D4, D5, RF-078-04, RF-078-05, CA-078-05; plan §5). The one way pricing rules change: a single
rule, a reajuste or an import all go through `publish()`:

1. every new rule is validated (component, exactly one of value / brackets / formula, the formula in the closed
   language, the validity);
2. a new rule for the same component and the same criteria replaces the one in force: the old one is never edited, its
   validity ends the day before (like the tax rules' "copy with a new validity");
3. conflicts with the rules in force (equally specific, overlapping) are refused, named;
4. the company's test cases run against the candidate rules; a difference refuses the change unless the person says
   they expect it (`accept_changes`), and the answer shows what moves;
5. above the company's limit (comercial.reajuste_quatro_olhos), the rules wait as a draft batch for a second person who
   keeps prices; below, they are in force at once.
"""

import datetime
import json
import uuid
from decimal import Decimal

import ana

from ana_lib.pricing import engine
from ana_lib.rules import choice as rc
from ana_lib.tax import formula as fx

ZERO = Decimal(0)


def require_keeper():
    if not ana.sql_value("SELECT pricing.can_change($1)", ana.context.user):
        raise ana.Error("FORBIDDEN", "só quem cuida dos preços (grupo pricing) ou um administrador")


def criteria_of(item=None, item_group=None, customer=None, customer_group=None, region=None, channel=None, price_list=None,
                min_qty=None, max_qty=None):
    """The criteria of a rule from the screen's fields (the paths of plan §2)."""
    c = {}
    if item:
        c["item.code"] = str(item).strip().upper()
    if item_group:
        c["item.group"] = str(item_group).strip().upper()
    if customer is not None:
        c["party.id"] = int(customer)
    if customer_group:
        c["party.group"] = str(customer_group).strip().upper()
    if region:
        c["doc.region"] = str(region).strip().upper()
    if channel:
        c["doc.channel"] = str(channel).strip()
    if price_list:
        c["doc.price_list"] = str(price_list).strip()
    if min_qty is not None or max_qty is not None:
        c["line.quantity"] = {**({"min": str(min_qty)} if min_qty is not None else {}),
                              **({"max": str(max_qty)} if max_qty is not None else {})}
    return c


def validate(rule, data):
    comp = data.components.get(rule["component"])
    if comp is None:
        raise ana.Error("PRICE_COMPONENT", f"componente inexistente: {rule['component']}")
    if comp["calc"] == "external":
        raise ana.Error("PRICE_COMPONENT", f"{comp['name']} vem de outro lugar (condição de pagamento, motor de impostos "
                                           f"ou o ajuste no pedido): não tem regra própria")
    kinds = [k for k in ("value", "brackets", "formula") if rule.get(k) not in (None, "", [])]
    if len(kinds) != 1:
        raise ana.Error("INVALID_PARAMETER", "informe um só: valor, faixas ou fórmula")
    if rule.get("formula"):
        try:
            fx.validate([["amount", rule["formula"]]], paths=None, roots=engine.ROOTS)
        except fx.FormulaError as e:
            raise ana.Error("PRICE_FORMULA", e.message) from None
    if rule.get("brackets"):
        for b in rule["brackets"]:
            if not isinstance(b, dict) or "from" not in b or "value" not in b:
                raise ana.Error("INVALID_PARAMETER", "cada faixa é {from, value}")
    if rule.get("valid_to") and rc.as_date(rule["valid_to"]) < rc.as_date(rule["valid_from"]):
        raise ana.Error("INVALID_PARAMETER", "o fim da vigência vem antes do início")
    return comp


def replaced(rule, data):
    """The rule in force for the same component and the same criteria that this one replaces, if any."""
    canon = json.dumps(rule["criteria"], sort_keys=True)
    for r in data.rules.get(rule["component"], []):
        if json.dumps(r.get("criteria") or {}, sort_keys=True) == canon and r.get("status") == "active" \
                and (r.get("valid_to") is None or rc.as_date(r["valid_to"]) >= rc.as_date(rule["valid_from"])):
            if rc.as_date(r["valid_from"]) >= rc.as_date(rule["valid_from"]):
                raise ana.Error("PRICE_RULE_VALIDITY",
                                f"a regra {r['id']} ({r.get('name')}) já vale a partir de {r['valid_from']}: "
                                f"a nova precisa começar depois dela")
            return r
    return None


def candidate(data, new_rules):
    """The rules as they would be: the replaced ones ending the day before, the new ones in force."""
    ends = {}
    for nr in new_rules:
        if nr.get("ends_rule"):
            ends[nr["ends_rule"]] = rc.as_date(nr["valid_from"]) - datetime.timedelta(days=1)
    rules = []
    for rs in data.rules.values():
        for r in rs:
            rules.append({**r, "valid_to": ends[r["id"]]} if r["id"] in ends else r)
    rules += [{**nr, "id": f"nova {i + 1}", "status": "active", "version": 1} for i, nr in enumerate(new_rules)]
    return engine.Data(list(data.components.values()), data.schemes, rules, data.version)


def conflicts(new_rules, cand):
    out = []
    for i, nr in enumerate(new_rules):
        me = {**nr, "id": f"nova {i + 1}", "status": "active"}
        others = [r for r in cand.rules.get(nr["component"], []) if r["id"] != me["id"]]
        for o in rc.conflicts(me, others, lambda r: r["component"]):
            out.append(f"{nr.get('name')} empata com a regra {o['id']} ({o.get('name')})")
    return out


def four_eyes(new_rules, data):
    """A change above the company's limit (% of a list price, or a discount above it) waits for a second person."""
    try:
        limit = Decimal(str(ana.value("comercial.reajuste_quatro_olhos") or 10))
    except ana.Error:
        limit = Decimal(10)
    for nr in new_rules:
        comp = data.components[nr["component"]]
        if nr.get("value") in (None, ""):
            continue
        v = Decimal(str(nr["value"]))
        if comp["kind"] == "price":
            old = nr.get("_old_price")
            if old and old > 0 and abs(v - old) / old * 100 > limit:
                return True
        elif comp["calc"] == "percent" and v > limit:
            return True
    return False


def publish(new_rules, reason, accept_changes=False):
    """Validates, checks conflicts and test cases, and saves (in force, or a draft batch for four eyes)."""
    require_keeper()
    if not reason or len(reason.strip()) < 3:
        raise ana.Error("INVALID_PARAMETER", "diga o motivo da mudança de preço")
    data = engine.load()
    for nr in new_rules:
        validate(nr, data)
        old = replaced(nr, data)
        nr["ends_rule"] = old["id"] if old else None
        if "_old_price" not in nr and old and data.components[nr["component"]]["kind"] == "price" \
                and old.get("value") is not None:
            nr["_old_price"] = Decimal(str(old["value"]))
    cand = candidate(data, new_rules)
    clash = conflicts(new_rules, cand)
    if clash:
        raise ana.Error("PRICE_RULE_CONFLICT", "; ".join(clash[:10]), {"conflicts": clash})
    cases = engine.run_cases(engine.load_cases(), cand)
    moved = [c for c in cases if not c["ok"]]
    if moved and not accept_changes:
        raise ana.Error("PRICE_CASES_CHANGED",
                        f"{len(moved)} caso(s) de teste mudariam: confira e confirme se a mudança é a esperada",
                        {"cases": moved})
    second = four_eyes(new_rules, data)
    batch = str(uuid.uuid4())
    status = "draft" if second else "active"
    ids = []
    for nr in new_rules:
        # ana:lint-ok sql_in_loop — the rules of one change (a reajuste of a group: one per item), in one transaction
        rid = ana.sql_value(
            "INSERT INTO pricing.rule (component, name, criteria, value, brackets, formula, currency, valid_from, valid_to, "
            "  status, reason, batch, ends_rule, created_by) "
            "VALUES ($1, $2, $3::jsonb, $4, $5::jsonb, $6, $7, $8, $9, $10, $11, $12::uuid, $13, $14) RETURNING id",
            nr["component"], nr["name"], json.dumps(nr["criteria"]), None if nr.get("value") in (None, "") else str(nr["value"]),
            json.dumps(nr["brackets"]) if nr.get("brackets") else None, nr.get("formula"), nr.get("currency", "BRL"),
            rc.as_date(nr["valid_from"]), rc.as_date(nr["valid_to"]) if nr.get("valid_to") else None, status,
            reason.strip(), batch, nr["ends_rule"], ana.context.user)
        ids.append(rid)
    if not second:
        end_replaced(batch)
    ana.log(f"{len(ids)} regra(s) de preço {'aguardando a segunda pessoa' if second else 'em vigor'}: {reason.strip()}")
    return {"batch": batch, "rules": ids, "status": status, "four_eyes": second,
            "cases": {"total": len(cases), "moved": moved}}


def end_replaced(batch):
    """The replaced rules end the day before the new ones start."""
    ana.sql_exec("UPDATE pricing.rule o SET valid_to = n.valid_from - 1 FROM pricing.rule n "
                 "WHERE n.batch = $1::uuid AND n.ends_rule = o.id AND n.status = 'active'", batch)


def approve(batch, approve_it, reason):
    """The second person decides a draft batch (never who made it: also checked by the database)."""
    require_keeper()
    rows = ana.sql("SELECT id, created_by FROM pricing.rule WHERE batch = $1::uuid AND status = 'draft'", batch)
    if not rows:
        raise ana.Error("NOT_FOUND", "nenhum lote de preços aguardando com esse identificador")
    if any(r["created_by"] == ana.context.user for r in rows):
        raise ana.Error("FOUR_EYES", "quem fez a mudança de preço não aprova a própria mudança (quatro olhos)")
    if approve_it:
        ana.sql_exec("UPDATE pricing.rule SET status = 'active', approved_by = $2 WHERE batch = $1::uuid AND status = 'draft'",
                     batch, ana.context.user)
        end_replaced(batch)
    else:
        ana.sql_exec("UPDATE pricing.rule SET status = 'retired', approved_by = $2, reason = reason || ' — recusado: ' || $3 "
                     "WHERE batch = $1::uuid AND status = 'draft'", batch, ana.context.user, reason or "")
    return {"batch": batch, "rules": len(rows), "status": "active" if approve_it else "retired"}


def list_price_now(item_ids, price_list=None, day=None):
    """The list price in force today for each item (the rule for the item — or for the price list —, else the
    registry's): the base of a reajuste."""
    data = engine.load()
    day = day or datetime.date.today()
    out = {}
    for r in ana.sql("SELECT id, code, item_group, price FROM base.product WHERE id = ANY($1)", sorted(item_ids)):
        env = {"item.id": r["id"], "item.code": r["code"], "item.group": r["item_group"], "doc.price_list": price_list}
        rule = engine.rule_for("list_price", env, data, day)
        out[r["id"]] = {"code": r["code"], "group": r["item_group"],
                        "price": Decimal(str(rule["value"])) if rule and rule.get("value") is not None else Decimal(str(r["price"]))}
    return out
