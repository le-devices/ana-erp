# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Spec 081 (telas declarativas): the parameters' own rules, decided by the runtime before main (D1) — fields that
depend on others (D2, D3), declared limits (D4) — and the restricted rule answering the same as every other
evaluator (CA-081-05)."""

import datetime
import importlib.util
import json
import os
import sys
import types
import unittest
from decimal import Decimal

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CASES = os.path.join(ROOT, "tests", "fixtures", "conditions_cases.json")

_spec = importlib.util.spec_from_file_location("ana_runtime_under_test", os.path.join(ROOT, "priv", "python", "ana_runtime.py"))
rt = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rt)


def _library(name):
    """A library program (util.conditions) with a minimal `ana` (only ana.Error is used)."""
    fake = types.ModuleType("ana")
    fake.Error = rt.Error
    saved = sys.modules.get("ana")
    sys.modules["ana"] = fake
    try:
        m = types.ModuleType(name)
        with open(os.path.join(ROOT, "priv", "programs", name + ".py"), encoding="utf-8") as f:
            exec(compile(f.read(), name, "exec"), m.__dict__)
        return m
    finally:
        if saved is None:
            sys.modules.pop("ana", None)
        else:
            sys.modules["ana"] = saved


def cases():
    with open(CASES, encoding="utf-8") as f:
        return json.load(f)["cases"]


class TestSameRuleEverywhere(unittest.TestCase):
    """CA-081-05: runtime and library give the answers of the common cases (core: ana_flows_tests; Studio: Node)."""

    def test_runtime_answers_the_common_cases(self):
        for c in cases():
            with self.subTest(c["name"]):
                self.assertIs(rt.condition_holds(c["cond"], c["facts"]), c["expect"])

    def test_library_answers_the_common_cases(self):
        lib = _library("util.conditions")
        for c in cases():
            with self.subTest(c["name"]):
                self.assertIs(bool(lib.holds(c["cond"], c["facts"])), c["expect"])


DELIVERY = {
    "delivery": {"type": "str", "label": "entrega", "choices": [["pickup", "retirada"], ["transport", "transporte"]],
                 "default": "pickup"},
    "carrier": {"type": "str", "label": "transportadora",
                "show_when": [{"field": "delivery", "op": "=", "value": "transport"}],
                "required_when": [{"field": "delivery", "op": "=", "value": "transport"}]},
    "tracking": {"type": "str", "label": "rastreio",
                 "show_when": [{"field": "carrier", "op": "not_empty"}]},
}

PERIOD = {
    "start": {"type": "date", "label": "início", "required": True},
    "end": {"type": "date", "label": "fim", "required": True, "min": {"field": "start"}},
    "amount": {"type": "decimal", "label": "valor", "min": "0.01", "max": "1000"},
    "code": {"type": "str", "label": "código", "pattern": "[A-Z]{3}-[0-9]{2}", "max_length": 6},
    "note": {"type": "str", "label": "observação", "min_length": 3, "message": "escreva o motivo com 3 letras ou mais"},
}


class TestFieldsThatDepend(unittest.TestCase):
    """CA-081-01: show_when, required_when and the hidden field's value dropped (D2, D3)."""

    def test_hidden_field_value_never_reaches_the_program(self):
        out = rt.validate_params(DELIVERY, {"delivery": "pickup", "carrier": "Transportes X", "tracking": "BR1"})
        self.assertNotIn("carrier", out)
        self.assertNotIn("tracking", out)            # hidden because carrier counts as empty when hidden

    def test_required_when_holds(self):
        with self.assertRaises(rt.ParamError) as ctx:
            rt.validate_params(DELIVERY, {"delivery": "transport"})
        self.assertEqual(ctx.exception.message, "informe transportadora")
        self.assertEqual(ctx.exception.data, {"field": "carrier"})

    def test_shown_and_filled(self):
        out = rt.validate_params(DELIVERY, {"delivery": "transport", "carrier": "Transportes X", "tracking": "BR1"})
        self.assertEqual((out["carrier"], out["tracking"]), ("Transportes X", "BR1"))

    def test_default_counts_for_the_condition(self):
        self.assertEqual(rt.validate_params(DELIVERY, {"carrier": "X"}), {"delivery": "pickup"})

    def test_without_rules_nothing_changes(self):
        decl = {"a": {"type": "int", "required": True}, "b": {"type": "str", "default": "x"}}
        self.assertEqual(rt.validate_params(decl, {"a": "2"}), {"a": 2, "b": "x"})
        with self.assertRaises(rt.ParamError) as ctx:
            rt.validate_params(decl, {})
        self.assertEqual(ctx.exception.message, "parâmetro obrigatório ausente: a")


class TestDeclaredLimits(unittest.TestCase):
    """CA-081-02: limits, also against another field, said with the labels (D4)."""

    def ok(self, **over):
        p = {"start": "2026-12-01", "end": "2026-12-05", "amount": "10", "code": "ABC-12", "note": "ok!"}
        p.update(over)
        return rt.validate_params(PERIOD, p)

    def refused(self, field, message, **over):
        with self.assertRaises(rt.ParamError) as ctx:
            self.ok(**over)
        self.assertEqual((ctx.exception.data, ctx.exception.message), ({"field": field}, message))

    def test_valid(self):
        out = self.ok()
        self.assertEqual((out["end"], out["amount"]), (datetime.date(2026, 12, 5), Decimal("10")))

    def test_end_before_start(self):
        self.refused("end", "fim não pode ser antes de início", end="2026-11-30")

    def test_same_day_is_fine(self):
        self.assertEqual(self.ok(end="2026-12-01")["end"], datetime.date(2026, 12, 1))

    def test_number_limits_in_the_persons_notation(self):
        self.refused("amount", "valor deve ser no mínimo 0,01", amount="0")
        self.refused("amount", "valor deve ser no máximo 1.000", amount="1.000,50")

    def test_pattern_and_length(self):
        self.refused("code", "código não está no formato esperado", code="AB-12")
        self.refused("code", "código aceita no máximo 6 caracteres", code="ABCD-123")

    def test_own_message(self):
        self.refused("note", "escreva o motivo com 3 letras ou mais", note="no")

    def test_invalid_pattern_in_the_declaration_is_said(self):
        with self.assertRaises(rt.ParamError) as ctx:
            rt.validate_params({"x": {"type": "str", "pattern": "(["}}, {"x": "a"})
        self.assertIn("padrão inválido", ctx.exception.message)

    def test_limits_of_a_hidden_field_do_not_apply(self):
        decl = {"kind": {"type": "str"}, "n": {"type": "int", "min": 5, "show_when": [{"field": "kind", "op": "=", "value": "x"}]}}
        self.assertEqual(rt.validate_params(decl, {"kind": "y", "n": 1}), {"kind": "y"})


class TestCost(unittest.TestCase):
    """RNF-081-01: the rules cost far less than 1 ms per execution."""

    def test_validate_with_rules_is_cheap(self):
        import time
        p = {"delivery": "transport", "carrier": "X", "tracking": "BR1"}
        rt.validate_params(DELIVERY, p)
        n = 2000
        t0 = time.perf_counter()
        for _ in range(n):
            rt.validate_params(DELIVERY, p)
            rt.validate_params(PERIOD, {"start": "2026-12-01", "end": "2026-12-05", "amount": "10", "code": "ABC-12", "note": "ok!"})
        per = (time.perf_counter() - t0) / n * 1000
        self.assertLess(per, 1.0, f"{per:.3f} ms")


if __name__ == "__main__":
    unittest.main()


class TestRange(unittest.TestCase):
    """CA-081-04 (the SQL itself is checked against real rows in the integration battery)."""

    def test_list_of_values_and_intervals(self):
        r = rt.validate_params({"c": {"type": "range", "of": "int"}},
                               {"c": {"include": ["5", {"from": "10", "to": "20"}, {"from": 900}], "exclude": [15]}})["c"]
        self.assertEqual(r, {"include": [5, {"from": 10, "to": 20}, {"from": 900}], "exclude": [15]})

    def test_sql_with_parameters_only(self):
        p = ["first"]
        sql = rt.range_sql("c.code", {"include": ["A", {"from": "B", "to": "M"}], "exclude": ["C'; DROP TABLE x;--"]}, p)
        self.assertEqual(sql, "((c.code = ANY($2) OR c.code BETWEEN $3 AND $4) AND NOT COALESCE((c.code = ANY($5)), false))")
        self.assertEqual(p, ["first", ["A"], "B", "M", ["C'; DROP TABLE x;--"]])

    def test_empty_range_is_every_row(self):
        p = []
        self.assertEqual((rt.range_sql("code", {"include": [], "exclude": []}, p), p), ("(TRUE)", []))

    def test_column_must_be_an_identifier(self):
        with self.assertRaises(rt.Error):
            rt.range_sql("code; DROP", [], [])

    def test_malformed_range_is_refused(self):
        for bad in ({"include": [{"from": None}]}, {"other": []}, {"include": [None]}, "{", "[1"):
            with self.subTest(bad):
                with self.assertRaises(rt.ParamError):
                    rt.validate_params({"c": {"type": "range"}}, {"c": bad})


class TestCheckedWhenSaved(unittest.TestCase):
    """CA-081-06: the rules that cannot work are pointed out when the program is saved, with the line."""

    def lint(self, source):
        import ast
        return [f for f in rt.lint_program(ast.parse(source), source) if f["rule"] in ("param_rule", "check_writes")]

    def test_unknown_field_cycle_pattern_and_limits(self):
        src = ('PARAMS = {\n'
               '    "a": {"type": "str", "label": "a", "show_when": [{"field": "b", "op": "=", "value": 1}]},\n'
               '    "b": {"type": "str", "label": "b", "show_when": [{"field": "a", "op": "=", "value": 1}]},\n'
               '    "c": {"type": "str", "label": "c", "required_when": [{"field": "zz", "op": "empty"}]},\n'
               '    "d": {"type": "str", "label": "d", "pattern": "(["},\n'
               '    "e": {"type": "int", "label": "e", "min": 10, "max": 5},\n'
               '    "f": {"type": "date", "label": "f", "min": {"field": "nope"}},\n'
               '    "g": {"type": "str", "label": "g", "required": True, "required_when": [{"field": "a", "op": "empty"}]},\n'
               '}\n'
               'def main(**p):\n    return p\n')
        msgs = [f["message"] for f in self.lint(src)]
        for expected in ("'zz', que não existe", "pattern inválido", "min maior que max", "'nope', que não existe",
                         "já é obrigatório", "show_when circular"):
            self.assertTrue(any(expected in m for m in msgs), (expected, msgs))
        self.assertTrue(all(f["line"] > 1 for f in self.lint(src) if "circular" not in f["message"]))

    def test_a_check_that_writes(self):
        src = ('PARAMS = {"a": {"type": "int", "label": "a"}}\n'
               'def check(a=None):\n'
               '    ana.sql_exec("UPDATE base.party SET name = name WHERE id = $1", a)\n'
               'def main(a=None):\n    return a\n')
        self.assertEqual([f["rule"] for f in self.lint(src)], ["check_writes"])

    def test_l_066_a_helper_named_check_is_pointed_out(self):
        src = ('PARAMS = {"state": {"type": "dict", "label": "estado"}}\n'
               'def check(title, ok, detail):\n    return {"title": title}\n'
               'def main(state):\n    return check("x", True, None)\n')
        found = [f for f in rt.lint_program(__import__("ast").parse(src), src) if f["rule"] == "check_signature"]
        self.assertEqual([(f["severity"], f["line"]) for f in found], [("critical", 2)])
        self.assertIn("title, ok, detail", found[0]["message"])

    def test_l_066_no_program_of_the_product_has_a_check_that_cannot_run(self):
        import ast
        import glob
        bad = []
        for path in glob.glob(os.path.join(ROOT, "priv", "programs", "*.py")):
            src = open(path, encoding="utf-8").read()
            bad += [os.path.basename(path) for f in rt.lint_program(ast.parse(src), src) if f["rule"] == "check_signature"]
        self.assertEqual(bad, [])

    def test_good_rules_say_nothing(self):
        src = ('PARAMS = {"kind": {"type": "str", "label": "tipo"},\n'
               '          "carrier": {"type": "str", "label": "transportadora", "show_when": [{"field": "kind", "op": "=", "value": "t"}]},\n'
               '          "start": {"type": "date", "label": "início"}, "end": {"type": "date", "label": "fim", "min": {"field": "start"}}}\n'
               'def check(**p):\n    return {"warnings": []}\n'
               'def main(**p):\n    return p\n')
        self.assertEqual(self.lint(src), [])


class TestRangeIsCompatible(unittest.TestCase):
    def test_one_value_still_works(self):
        decl = {"s": {"type": "range", "of": "int"}}
        self.assertEqual(rt.validate_params(decl, {"s": 7})["s"], {"include": [7], "exclude": []})
        self.assertEqual(rt.validate_params(decl, {"s": "7"})["s"], {"include": [7], "exclude": []})
        self.assertEqual(rt.validate_params(decl, {"s": "[7, 8]"})["s"], {"include": [7, 8], "exclude": []})


class TestRangeSqlIsNotDynamicSql(unittest.TestCase):
    """The linter knows ana.range_sql gives only placeholders; anything else joined into SQL is still pointed out."""

    def rules(self, body):
        import ast
        src = "def main(c=None, x=None):\n" + body
        return [f["rule"] for f in rt.lint_program(ast.parse(src), src) if f["rule"] == "dynamic_sql"]

    def test_range_sql_in_a_variable_or_inline(self):
        self.assertEqual(self.rules('    p = []\n    w = ana.range_sql("code", c, p)\n'
                                    '    return ana.sql(f"SELECT 1 FROM base.party WHERE {w}", *p)\n'), [])
        self.assertEqual(self.rules('    p = []\n    return ana.sql("SELECT 1 FROM base.party WHERE " + ana.range_sql("code", c, p), *p)\n'), [])

    def test_other_values_still_flagged(self):
        self.assertEqual(self.rules('    return ana.sql(f"SELECT 1 FROM base.party WHERE code = {x}")\n'), ["dynamic_sql"])
        self.assertEqual(self.rules('    p = []\n    w = ana.range_sql("code", c, p)\n    w = x\n'
                                    '    return ana.sql(f"SELECT 1 FROM base.party WHERE {w}", *p)\n'), ["dynamic_sql"])
