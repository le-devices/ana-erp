# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Spec 073, etapa 2a (T-073-02, RF-073-03, RF-073-04, D3, D4, RNF-073-03) without a database: the formula language
opened for the payroll without changing the tax engine's (P23), and the pure calculation of the rubrics.

The tables here are made up to test the mechanism (progressive bands, dependents, bases, validity); the official ones
come with the labor package (etapa 2b). Run: python3 -m unittest tests/runtime/test_payroll_engine.py
"""

import copy
import datetime
import os
import sys
import unittest
from decimal import Decimal as D

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_tax import _load, fx  # noqa: E402  (loads the libraries straight from priv/programs)
from runtime_errors import ana_for, Error  # noqa: E402  (the runtime's own error classes, only in payroll.engine)

pe = _load("payroll.engine")
ana_for(pe)


def band(table, group, n, limit, rate, deduction, valid_from="2020-01-01", valid_to=None):
    return {"table_name": table, "key": f"{group}/{n}", "value": limit, "valid_from": valid_from, "valid_to": valid_to,
            "data": {"rate": rate, "deduction": deduction}}


def limit(key, value):
    return {"table_name": "payroll_limits", "key": key, "value": value, "valid_from": "2020-01-01", "data": {}}


INSS = [band("payroll_inss", "employee", 1, "1500.00", "0.075", "0"),
        band("payroll_inss", "employee", 2, "3000.00", "0.09", "22.50"),
        band("payroll_inss", "employee", 3, "4500.00", "0.12", "112.50"),
        band("payroll_inss", "employee", 4, "8000.00", "0.14", "202.50")]
TABLES = INSS + [
    band("payroll_irrf", "monthly", 1, "2000.00", "0", "0"),
    band("payroll_irrf", "monthly", 2, "3000.00", "0.075", "150.00"),
    band("payroll_irrf", "monthly", 3, "999999999", "0.15", "375.00"),
    limit("inss_ceiling", "8000.00"), limit("irrf_dependent", "189.59"), limit("fgts_rate", "0.08"),
    limit("ci_rate", "0.11")]


def item(code, kind, formulas, incidences=(), category=None, sequence=100):
    return {"id": len(code), "code": code, "name": code.title(), "kind": kind, "formulas": formulas, "sequence": sequence,
            "incidences": list(incidences), "criteria": {"category": category} if category else {},
            "valid_from": "2020-01-01", "status": "active", "version": 1}


ITEMS = [
    item("SALARIO", "earning", [["quantity", "period.days"], ["amount", "round(contract.salary * quantity / 30, 2)"]],
         ("inss", "irrf", "fgts"), ["101", "103"], 10),
    item("PRO_LABORE", "earning", [["amount", "round(contract.salary, 2)"]], ("inss", "irrf"), ["723"], 10),
    item("HE50", "earning", [["applies", "has('variable.HE50')"], ["quantity", "variable.HE50"], ["rate", "1.5"],
                             ["amount", "round(contract.salary / contract.monthly_hours * rate * quantity, 2)"]],
         ("inss", "irrf", "fgts"), ["101"], 20),
    item("INSS", "deduction", [["base", "min(base_of('inss'), table('payroll_limits', 'inss_ceiling'))"],
                               ["rate", "bracket('payroll_inss', 'employee', base, 'rate')"],
                               ["amount", "round(base * rate - bracket('payroll_inss', 'employee', base, 'deduction'), 2)"]],
         ("irrf",), ["101", "103"], 50),
    item("INSS_CI", "deduction", [["base", "min(base_of('inss'), table('payroll_limits', 'inss_ceiling'))"],
                                  ["rate", "table('payroll_limits', 'ci_rate')"], ["amount", "round(base * rate, 2)"]],
         ("irrf",), ["723"], 50),
    item("IRRF", "deduction", [["base", "base_of('irrf') - dependents('irrf') * table('payroll_limits', 'irrf_dependent')"],
                               ["rate", "bracket('payroll_irrf', 'monthly', max(base, 0), 'rate')"],
                               ["amount", "max(round(base * rate - bracket('payroll_irrf', 'monthly', max(base, 0), "
                                          "'deduction'), 2), 0)"]], (), None, 60),
    item("FGTS", "informative", [["base", "base_of('fgts')"], ["rate", "table('payroll_limits', 'fgts_rate')"],
                                 ["amount", "round(base * rate, 2)"]], (), ["101"], 90),
]

DEPENDENTS = [{"name": "A", "income_tax": True, "family_allowance": True, "valid_from": "2020-01-01"},
              {"name": "B", "income_tax": True, "family_allowance": False, "valid_from": "2020-01-01"},
              {"name": "C", "income_tax": True, "valid_from": "2030-01-01"}]            # not yet a dependent


def clt(variables=None):
    return {"employee": {"category": "101"}, "dependents": DEPENDENTS, "variables": variables or {},
            "contract": {"salary": "3000.00", "monthly_hours": 220}}


def period(day="2026-12-01"):
    return {"date": day, "days": 30}


def amounts(result):
    return {ln["code"]: ln["amount"] for ln in result["lines"]}


class Language(unittest.TestCase):
    """The formula language opened by parameter: the payroll's roots and functions, the tax engine's unchanged (P23)."""

    def test_t_073_02_the_payroll_reads_its_roots_and_functions(self):
        names = [n for n, _ in pe.validate(ITEMS[3]["formulas"])]
        self.assertEqual(names, ["base", "rate", "amount"])
        pe.validate([["amount", "round(item('SALARIO', 'quantity') * dependents('family'), 2)"]])
        for bad, says in ((["amount", "tax('iss', 'amount')"], "função desconhecida: tax"),
                          (["amount", "emitter.regime"], "nome desconhecido: emitter.regime"),
                          (["amount", "item(code)"], "item recebe o código da rubrica entre aspas"),
                          (["amount", "base_of(x)"], "base_of recebe a incidência entre aspas"),
                          (["base", "contract.salary"], "a regra precisa de amount"),
                          (["item", "1"], "nome de fórmula inválido: item")):
            with self.assertRaises(fx.FormulaError, msg=bad) as e:
                pe.validate([bad])
            self.assertIn(says, e.exception.text())

    def test_t_073_02_the_tax_engine_reads_as_before(self):
        self.assertEqual([n for n, _ in fx.validate([["base", "amount"], ["amount", "round(base * 0.05, 2)"]])],
                         ["base", "amount"])
        for bad, says in ((["amount", "base_of('inss')"], "função desconhecida: base_of"),
                          (["amount", "employee.salary"], "nome desconhecido: employee.salary"),
                          (["base", "amount"], "a regra precisa de amount, withheld, credit ou charged"),
                          (["amount", "has(item.ncm)"], "has recebe o caminho entre aspas, ex.: has('item.ncm')")):
            with self.assertRaises(fx.FormulaError) as e:
                fx.validate([bad])
            self.assertIn(says, e.exception.text())

    def test_t_073_02_a_rubric_is_checked_before_it_is_saved(self):
        good = copy.deepcopy(ITEMS[3])
        self.assertEqual(len(pe.check(good)), 3)
        for change, field in (({"kind": "bonus"}, "kind"), ({"incidences": ["inss", "ir"]}, "incidences"),
                              ({"kind": "informative"}, "incidences"), ({"criteria": {"city": "x"}}, "criteria")):
            with self.assertRaises(Error, msg=change) as e:
                pe.check({**good, **change})
            self.assertEqual((e.exception.code, e.exception.data), ("INVALID_PARAMETER", {"field": field}))
        with self.assertRaises(Error) as e:
            pe.check({**good, "formulas": [["base", "1"], ["amount", "base *"]]})
        self.assertEqual((e.exception.code, e.exception.data["formula"]), ("PAYROLL_FORMULA", "amount"))


class Compute(unittest.TestCase):
    """The rubrics that apply, in order, each value explained; the same facts give the same result (D4)."""

    def test_t_073_02_an_employee_month_by_hand(self):
        r = pe.compute(clt({"HE50": 10}), period(), pe.Data(ITEMS, TABLES))
        # 3000 / 220 × 1.5 × 10 = 204.5454… → 204.55; INSS on 3204.55, band 3: 384.546 − 112.50 = 272.046 → 272.05;
        # IRRF on 3204.55 − 272.05 − 2 × 189.59 = 2553.32, band 2: 191.499 − 150 = 41.499 → 41.50 (C is not yet
        # a dependent); FGTS 8 % of 3204.55 = 256.364 → 256.36, informative: not in the net.
        self.assertEqual(amounts(r), {"SALARIO": D("3000.00"), "HE50": D("204.55"), "INSS": D("272.05"),
                                      "IRRF": D("41.50"), "FGTS": D("256.36")})
        self.assertEqual((r["earnings"], r["deductions"], r["net"]), (D("3204.55"), D("313.55"), D("2891.00")))
        self.assertEqual(r["bases"], {"inss": D("3204.55"), "irrf": D("2932.50"), "fgts": D("3204.55"), "union": D(0)})
        inss = next(ln for ln in r["lines"] if ln["code"] == "INSS")
        self.assertEqual((inss["base"], inss["rate"]), (D("3204.55"), D("0.12")))
        self.assertIn({"table": "payroll_inss", "key": "employee/3", "valid_from": "2020-01-01", "valid_to": None},
                      inss["explanation"]["tables"])
        self.assertIn({"table": "payroll_limits", "key": "inss_ceiling", "valid_from": "2020-01-01", "valid_to": None},
                      inss["explanation"]["tables"])
        self.assertEqual(inss["explanation"]["values"]["amount"], "272.05")
        self.assertEqual(inss["explanation"]["formulas"][0], ["base", "min(base_of('inss'), table('payroll_limits', 'inss_ceiling'))"])

    def test_t_073_02_the_same_facts_give_the_same_result(self):
        a = pe.compute(clt({"HE50": 10}), period(), pe.Data(ITEMS, TABLES))
        b = pe.compute(clt({"HE50": 10}), period(), pe.Data(list(reversed(ITEMS)), list(reversed(TABLES))))
        self.assertEqual(a, b)

    def test_t_073_02_the_category_decides_the_rubrics(self):
        r = pe.compute({"employee": {"category": "723"}, "contract": {"salary": "5000.00"}}, period(),
                       pe.Data(ITEMS, TABLES))
        # Pró-labore: 11 % of 5000 = 550.00; IRRF on 4450.00, band 3: 667.50 − 375 = 292.50; no FGTS, no overtime.
        self.assertEqual(amounts(r), {"PRO_LABORE": D("5000.00"), "INSS_CI": D("550.00"), "IRRF": D("292.50")})
        self.assertNotIn("HE50", amounts(pe.compute(clt(), period(), pe.Data(ITEMS, TABLES))))

    def test_t_073_02_nothing_is_rounded_out_of_sight(self):
        loose = [item("SALARIO", "earning", [["amount", "contract.salary / 7"]], ("inss",))]
        with self.assertRaises(Error) as e:
            pe.compute(clt(), period(), pe.Data(loose, TABLES))
        self.assertEqual((e.exception.code, e.exception.data), ("PAYROLL_ROUNDING", {"item": "SALARIO"}))
        self.assertIn("round(…, 2)", e.exception.message)

    def test_ca_073_02_a_table_of_the_next_year_changes_january_not_december(self):
        """CA-073-02, the engine's part: the new INSS bands valid from 1 January leave December as it was."""
        tables = [dict(t, valid_to="2026-12-31") if t in INSS else t for t in TABLES] + [
            band("payroll_inss", "employee", 1, "1500.00", "0.075", "0", "2027-01-01"),
            band("payroll_inss", "employee", 2, "3000.00", "0.09", "22.50", "2027-01-01"),
            band("payroll_inss", "employee", 3, "4500.00", "0.13", "142.50", "2027-01-01"),
            band("payroll_inss", "employee", 4, "8000.00", "0.14", "187.50", "2027-01-01")]
        data = pe.Data(ITEMS, tables)
        december = pe.compute(clt({"HE50": 10}), period("2026-12-01"), data)
        january = pe.compute(clt({"HE50": 10}), period("2027-01-01"), data)
        self.assertEqual(amounts(december)["INSS"], D("272.05"))
        self.assertEqual(amounts(january)["INSS"], D("274.09"))         # 3204.55 × 0.13 − 142.50 = 274.0915
        rows = next(ln for ln in january["lines"] if ln["code"] == "INSS")["explanation"]["tables"]
        self.assertIn({"table": "payroll_inss", "key": "employee/3", "valid_from": "2027-01-01", "valid_to": None}, rows)

    def test_t_073_02_a_rubric_reads_another_and_a_missing_one_is_zero(self):
        extra = ITEMS + [item("DSR", "earning", [["amount", "round(item('HE50') / 6, 2)"], ["quantity", "item('HE50', 'quantity')"]],
                              ("inss",), ["101"], 30)]
        self.assertEqual(amounts(pe.compute(clt({"HE50": 12}), period(), pe.Data(extra, TABLES)))["DSR"],
                         D("40.91"))                             # 3000 / 220 × 1.5 × 12 = 245.45; / 6 = 40.908…
        self.assertEqual(amounts(pe.compute(clt(), period(), pe.Data(extra, TABLES)))["DSR"], D("0.00"))

    def test_t_073_02_a_formula_error_names_the_rubric_and_the_formula(self):
        broken = [item("SALARIO", "earning", [["amount", "round(contract.bonus * 2, 2)"]], ("inss",))]
        with self.assertRaises(Error) as e:
            pe.compute(clt(), period(), pe.Data(broken, TABLES))
        self.assertEqual((e.exception.code, e.exception.data), ("PAYROLL_FORMULA", {"item": "SALARIO", "formula": "amount"}))
        self.assertIn("valor ausente: contract.bonus", e.exception.message)

    def test_t_073_02_a_rubric_out_of_its_validity_does_not_apply(self):
        later = [dict(ITEMS[0], valid_from="2027-01-01")]
        self.assertEqual(pe.compute(clt(), period(), pe.Data(later, TABLES))["lines"], [])
        self.assertEqual(len(pe.compute(clt(), period("2027-01-01"), pe.Data(later, TABLES))["lines"]), 1)
        self.assertEqual(pe.compute(clt(), period(), pe.Data([dict(ITEMS[0], status="draft")], TABLES))["lines"], [])


if __name__ == "__main__":
    unittest.main()
