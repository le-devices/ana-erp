# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Pricing engine without a database (spec 078, T-078-02): the scheme line by line, the rule choice shared with the
tax engine (rules.choice), validity, conflicts, brackets, formulas and the person's price.

Run: python3 -m unittest tests/runtime/test_pricing.py
"""

import os
import sys
import unittest
from decimal import Decimal as D

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_tax import _load  # noqa: E402  (the same loader of priv/programs libraries)

choice = _load("rules.choice")
engine = _load("pricing.engine")

COMPONENTS = [
    {"code": "list_price", "name": "Preço de tabela", "kind": "price", "calc": "per_unit", "decimals": 2},
    {"code": "customer_discount", "name": "Desconto do cliente", "kind": "discount", "calc": "percent", "decimals": 2},
    {"code": "quantity_discount", "name": "Desconto por quantidade", "kind": "discount", "calc": "bracket", "decimals": 2},
    {"code": "manual", "name": "Ajuste no pedido", "kind": "discount", "calc": "external", "decimals": 2},
    {"code": "freight", "name": "Frete", "kind": "freight", "calc": "percent", "decimals": 2},
    {"code": "financial", "name": "Acréscimo financeiro", "kind": "financial", "calc": "external", "decimals": 2},
    {"code": "rush_fee", "name": "Taxa de urgência", "kind": "surcharge", "calc": "formula", "decimals": 2},
]
SCHEME = {"id": 1, "code": "venda_padrao", "version": 1, "name": "Venda", "side": "sales", "criteria": {},
          "valid_from": "2000-01-01", "valid_to": None, "status": "active",
          "lines": [{"step": 10, "component": "list_price", "base": "price", "sign": "add"},
                    {"step": 20, "component": "customer_discount", "base": "price", "sign": "subtract"},
                    {"step": 40, "component": "quantity_discount", "base": "price", "sign": "subtract"},
                    {"step": 50, "component": "manual", "base": "subtotal", "sign": "subtract", "editable": True},
                    {"step": 60, "component": "freight", "base": "subtotal", "sign": "inform"},
                    {"step": 70, "component": "financial", "base": "subtotal", "sign": "inform"}]}


def rule(i, component, criteria, valid_from="2026-01-01", valid_to=None, **v):
    return {"id": i, "component": component, "name": f"regra {i}", "criteria": criteria, "valid_from": valid_from,
            "valid_to": valid_to, "status": "active", "version": 1, "value": v.get("value"),
            "brackets": v.get("brackets"), "formula": v.get("formula")}


def doc(qty=120, price=None, date="2026-03-10", group="DISTRIBUIDOR", financial="0"):
    return {"side": "sales", "date": date, "party": {"id": 12, "group": group, "region": "SP"}, "doc": {},
            "financial_pct": financial,
            "lines": [{"item": {"id": 7, "code": "X", "group": "SENSORES", "price": "10.00"}, "quantity": qty, "price": price}]}


RULES = [rule(1, "list_price", {"item.code": "X"}, value="10.00"),
         rule(2, "customer_discount", {"party.group": "DISTRIBUIDOR"}, value="8"),
         rule(3, "quantity_discount", {}, brackets=[{"from": 100, "value": 5}, {"from": 500, "value": 8}]),
         rule(4, "freight", {}, value="2")]


class TestPricing(unittest.TestCase):
    def calc(self, d, rules=RULES, scheme=SCHEME):
        return engine.compute(d, engine.Data(COMPONENTS, [scheme], rules))

    def test_ca_078_01_list_price_group_and_quantity_discount_and_freight(self):
        r = self.calc(doc())
        line = r["lines"][0]
        # 120 × 10,00 = 1.200,00; group 8% = 96,00; quantity (100–499) 5% = 60,00 → 1.044,00; 8,70 each.
        self.assertEqual((line["gross"], line["net_total"], line["net_price"]), (D("1200.00"), D("1044.00"), D("8.70")))
        amounts = {s["component"]: (s["amount"], s["rule"]["id"] if s["rule"] else None) for s in line["steps"]}
        self.assertEqual(amounts["customer_discount"], (D("96.00"), 2))
        self.assertEqual(amounts["quantity_discount"], (D("60.00"), 3))
        self.assertEqual(r["informed"]["freight"], D("20.88"))          # 2% of the net, only informed
        self.assertEqual(r["subtotal"], D("1044.00"))

    def test_d10_with_no_rule_the_price_is_the_items(self):
        r = self.calc(doc(qty=3, group=None), rules=[])
        self.assertEqual((r["lines"][0]["list_price"], r["lines"][0]["net_total"]), (D("10.0000"), D("30.00")))
        self.assertEqual(r["lines"][0]["steps"][0]["how"], "preço do cadastro do item")

    def test_ca_078_02_a_rule_from_april_does_not_change_march(self):
        april = RULES + [rule(5, "customer_discount", {"party.group": "DISTRIBUIDOR", "party.id": 12}, valid_from="2026-04-01",
                              value="20")]
        self.assertEqual(self.calc(doc(), rules=april)["lines"][0]["net_total"], D("1044.00"))
        self.assertEqual(self.calc(doc(date="2026-04-02"), rules=april)["lines"][0]["net_total"], D("900.00"))

    def test_ca_078_03_equally_specific_rules_are_refused_with_both_named(self):
        tie = RULES + [rule(6, "customer_discount", {"party.group": "DISTRIBUIDOR"}, value="9")]
        with self.assertRaises(engine.PricingError) as ctx:
            self.calc(doc(), rules=tie)
        self.assertEqual(ctx.exception.code, "PRICE_RULE_CONFLICT")
        self.assertEqual([r["id"] for r in ctx.exception.detail["rules"]], [2, 6])

    def test_d6_the_persons_price_becomes_the_manual_line_with_its_percent(self):
        r = self.calc(doc(price="8.00"))
        line = r["lines"][0]
        self.assertEqual((line["net_total"], line["net_price"]), (D("960.00"), D("8.00")))
        self.assertEqual(line["manual_pct"], D("8.05"))                  # 84,00 of 1.044,00

    def test_ca_078_08_a_new_component_is_only_data(self):
        scheme = {**SCHEME, "lines": SCHEME["lines"] + [{"step": 55, "component": "rush_fee", "base": "subtotal", "sign": "add"}]}
        rules = RULES + [rule(7, "rush_fee", {}, formula="line.base * 0.03")]
        line = self.calc(doc(), rules=rules, scheme=scheme)["lines"][0]
        self.assertEqual(line["net_total"], D("1075.32"))                # 1.044,00 + 3% = 31,32
        bad = RULES + [rule(8, "rush_fee", {}, formula="emitter.regime * 2")]
        with self.assertRaises(engine.PricingError) as ctx:
            self.calc(doc(), rules=bad, scheme=scheme)
        self.assertEqual(ctx.exception.code, "PRICE_FORMULA")

    def test_d2_the_payment_terms_percent_is_informed_once(self):
        r = self.calc(doc(financial="2.5"))
        self.assertEqual(r["informed"]["financial"], D("26.10"))
        self.assertEqual(r["subtotal"], D("1044.00"))                    # not added to the price (the invoice applies it)

    def test_rf_078_06_which_price_holds_names_winner_losers_and_ties(self):
        rules = RULES + [rule(9, "customer_discount", {}, value="1"),
                         rule(10, "customer_discount", {"party.group": "DISTRIBUIDOR"}, valid_from="2027-01-01", value="9")]
        r = engine.explain(doc(), engine.Data(COMPONENTS, [SCHEME], rules))
        comp = next(c for c in r["lines"][0]["components"] if c["component"] == "customer_discount")
        result = {c["id"]: c["result"] for c in comp["candidates"]}
        self.assertEqual((comp["chosen"], result), (2, {2: "vencedora", 9: "menos específica", 10: "fora da vigência"}))
        tie = RULES + [rule(6, "customer_discount", {"party.group": "DISTRIBUIDOR"}, value="9")]
        comp = next(c for c in engine.explain(doc(), engine.Data(COMPONENTS, [SCHEME], tie))["lines"][0]["components"]
                    if c["component"] == "customer_discount")
        self.assertEqual((comp["chosen"], comp["conflict"]), (None, [2, 6]))
        # The steps from elsewhere (the person's price, the payment term) have no rule of their own, and say so.
        manual = next(c for c in engine.explain(doc(), engine.Data(COMPONENTS, [SCHEME], RULES))["lines"][0]["components"]
                      if c["component"] == "manual")
        self.assertEqual((manual["external"], manual["chosen"], manual["conflict"]), (True, None, []))

    def test_d5_test_cases_say_what_moved(self):
        data = engine.Data(COMPONENTS, [SCHEME], RULES)
        cases = [{"id": 1, "name": "distribuidor 120", "document": doc(), "expected": {"total": "1044.00", "lines": [{"net_price": "8.70"}]}},
                 {"id": 2, "name": "errado", "document": doc(), "expected": {"total": "1000.00"}}]
        res = engine.run_cases(cases, data)
        self.assertEqual([r["ok"] for r in res], [True, False])
        self.assertEqual(res[1]["diffs"], [{"what": "total", "expected": "1000.00", "got": "1044.00"}])

    def test_rules_choice_ranges_and_groups(self):
        self.assertTrue(choice.criteria_match({"line.quantity": {"min": 100, "max": 499}}, {"line.quantity": D(120)}))
        self.assertFalse(choice.criteria_match({"line.quantity": {"min": 100, "max": 499}}, {"line.quantity": D(500)}))
        a = {"id": 1, "component": "c", "criteria": {"line.quantity": {"min": 100, "max": 499}}, "status": "active"}
        b = {"id": 2, "component": "c", "criteria": {"line.quantity": {"min": 500}}, "status": "active"}
        self.assertEqual(choice.conflicts(a, [b], lambda r: r["component"]), [])
        c = {**b, "id": 3, "criteria": {"line.quantity": {"min": 400}}}
        self.assertEqual([x["id"] for x in choice.conflicts(a, [c], lambda r: r["component"])], [3])


if __name__ == "__main__":
    unittest.main()
