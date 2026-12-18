# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Spec 085, phase 1 (T-085-01..04): the contract read from the code, its snapshot in contract/ and the guard — in the
static suite, without a stack. The database part of the snapshot is taken by scripts/check-local.sh and compared with
the running database in the integration suite."""
import copy
import importlib.util
import json
import os
import shutil
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_spec = importlib.util.spec_from_file_location("contract", os.path.join(ROOT, "scripts", "contract.py"))
contract = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(contract)

CODE = contract.code_surfaces()


def kinds(diffs):
    return {(k, item) for k, item, _ in diffs}


class TestSnapshot(unittest.TestCase):
    def test_rf_085_01_02_the_snapshot_matches_the_code(self):
        # A stale snapshot fails always: the 1.0 must start from a faithful one (plan, phase 1).
        lines, failed = contract.check(CODE)
        self.assertFalse(failed, "\n".join(lines) + "\n\nRode: python3 scripts/contract.py write")

    def test_the_database_snapshot_follows_the_newest_migration(self):
        schema = contract.load("schema")
        self.assertIsNotNone(schema, "falta contract/schema.json: rode scripts/check-local.sh")
        self.assertEqual(schema["migration"], contract.last_migration(),
                         "migração nova: rode scripts/check-local.sh, que refaz contract/schema.json no banco descartável")
        self.assertTrue(schema["columns"] and schema["values"] and schema["watchable"])

    def test_t_085_04_every_routine_has_its_result_inventoried(self):
        self.assertEqual(contract.pending(CODE["routines"]), [],
                         "rotina com resultado que o leitor não entende: declare RESULT = {\"keys\": […]}, {\"rows\": […]} "
                         "ou {\"value\": \"…\"} no programa")

    def test_the_inventory_covers_every_surface(self):
        self.assertGreater(len(CODE["routes"]), 250)
        self.assertGreater(len(CODE["routines"]), 250)
        self.assertGreater(len(CODE["libraries"]), 40)
        for name in ("sql", "sql_one", "call", "files", "Error", "context", "table", "send_email"):
            self.assertIn(name, CODE["programming"]["ana"])
        self.assertIn("user", CODE["programming"]["ana"]["context"]["fields"])
        order = CODE["routines"]["sales.create_order"]
        self.assertEqual(order["params"]["customer"]["type"], "int")
        self.assertTrue(order["params"]["customer"]["required"])
        self.assertIn("CUSTOMER_BLOCKED", CODE["libraries"]["finance.terms"]["errors"])
        self.assertIn("ORDER_NOT_OPEN", CODE["routines"]["sales.invoice_order"]["errors"])
        self.assertIn("number", CODE["routines"]["sales.invoice_order"]["result"]["keys"])
        self.assertEqual(CODE["routes"]["POST /api/session"], "public")
        self.assertIn("RESULT", CODE["programming"]["declarations"])


class TestBreaks(unittest.TestCase):
    """D3: what may change (acréscimo, compatível) and what is a break, with the rule it breaks."""

    def routine(self):
        return copy.deepcopy(CODE["routines"]["sales.invoice_order"])

    def diff(self, change, surface="routines", name="sales.invoice_order"):
        old = {name: self.routine()} if surface == "routines" else copy.deepcopy(CODE[surface])
        new = copy.deepcopy(old)
        change(new[name] if surface == "routines" else new)
        return contract.compare(old, new, surface)

    def test_ca_085_01_removing_a_parameter_renaming_a_result_key_or_changing_an_error_code_breaks(self):
        removed = self.diff(lambda r: r["params"].pop("number"))
        self.assertEqual([(k, rule) for k, _, rule in removed], [("quebra", "remover ou renomear item do contrato")])

        def rename(r):
            r["result"]["keys"] = [k if k != "number" else "order_number" for k in r["result"]["keys"]]
        self.assertIn(("quebra", "rotina sales.invoice_order: chave number do resultado"), kinds(self.diff(rename)))

        def recode(r):
            r["errors"] = [c if c != "ORDER_NOT_OPEN" else "ORDER_CLOSED" for c in r["errors"]]
        found = self.diff(recode)
        self.assertIn(("quebra", "rotina sales.invoice_order: código de erro ORDER_NOT_OPEN"), kinds(found))
        self.assertIn("trocar o código de um erro existente", [rule for _, _, rule in found])

    def test_ca_085_02_adding_an_optional_parameter_a_result_key_or_a_routine_passes(self):
        def add(r):
            r["params"]["note"] = {"type": "str", "required": False}
            r["result"]["keys"] = sorted(r["result"]["keys"] + ["note"])
            r["errors"] = sorted(r["errors"] + ["NEW_SITUATION"])
        self.assertEqual({k for k, _, _ in self.diff(add)}, {"acréscimo"})
        self.assertEqual(contract.compare({}, {"x.y": self.routine()}, "routines"), [("acréscimo", "rotina x.y", "")])

    def test_d3_what_a_parameter_promises(self):
        def required(r):
            r["params"]["payment_days"]["required"] = True
        self.assertIn("tornar obrigatório o que era opcional", [x[2] for x in self.diff(required)])

        def default(r):
            r["params"]["payment_days"]["default"] = 15
        self.assertIn("mudar o padrão de um parâmetro", [x[2] for x in self.diff(default)])

        def new_required(r):
            r["params"]["approver"] = {"type": "str", "required": True}
        self.assertIn("tornar obrigatório o que era opcional", [x[2] for x in self.diff(new_required)])

        def typed(r):
            r["params"]["number"]["type"] = "str"
        self.assertIn("mudar tipo ou formato", [x[2] for x in self.diff(typed)])

    def test_d3_values_and_limits_accepted(self):
        old = {"r": {"headers": {}, "errors": [], "result": None,
                     "params": {"m": {"type": "str", "required": False, "choices": ["a", "b"]},
                                "q": {"type": "int", "required": False, "min": 1, "max": 10}}}}

        def changed(**p):
            new = copy.deepcopy(old)
            for k, v in p.items():
                new["r"]["params"][k[0]][k[2:]] = v
            return {k for k, _, _ in contract.compare(old, new, "routines")}
        self.assertEqual(changed(m_choices=["a"]), {"quebra"})                  # a value no longer accepted
        self.assertEqual(changed(m_choices=["a", "b", "c"]), {"acréscimo"})
        self.assertEqual(changed(q_max=5), {"quebra"})
        self.assertEqual(changed(q_max=20), {"compatível"})
        self.assertEqual(changed(q_min=5), {"quebra"})
        self.assertEqual(changed(q_min=0), {"compatível"})

    def test_d3_who_may_call(self):
        def tighter(r):
            r["headers"]["role"] = "admin"
        self.assertEqual({k for k, _, _ in self.diff(tighter)}, {"quebra"})

        def hidden(r):
            r["headers"]["exposed"] = "no"
        self.assertEqual({k for k, _, _ in self.diff(hidden)}, {"quebra"})
        routes = {"GET /api/x": "user"}
        self.assertEqual(contract.compare(routes, {"GET /api/x": "admin"}, "routes")[0][0], "quebra")
        self.assertEqual(contract.compare(routes, {"GET /api/x": "session"}, "routes")[0][0], "compatível")
        self.assertEqual(contract.compare(routes, {}, "routes")[0][0], "quebra")

    def test_d1_3_the_programming_api(self):
        def drop_arg(p):
            p["ana"]["sql"]["signature"]["varargs"] = False
        self.assertIn("quebra", {k for k, _, _ in self.diff(drop_arg, "programming")})

        def optional(p):
            p["ana"]["table"]["signature"]["optional"] = sorted(p["ana"]["table"]["signature"]["optional"] + ["footer"])
        self.assertEqual({k for k, _, _ in self.diff(optional, "programming")}, {"acréscimo"})

        def gone(p):
            p["ana"].pop("send_email")
        self.assertIn(("quebra", "ana.send_email"), kinds(self.diff(gone, "programming")))

        def field(p):
            p["ana"]["context"]["fields"].remove("party")
        self.assertIn(("quebra", "ana.context.party"), kinds(self.diff(field, "programming")))

    def test_d1_5_d1_6_the_database(self):
        old = {"columns": {"sales.sales_order": {"number": "bigint not null", "note": "text"}},
               "values": {"automation.rule.trigger_kind": ["created", "status"]}, "watchable": {"order": ["status"]}}
        new = copy.deepcopy(old)
        new["columns"]["sales.sales_order"].pop("note")
        new["columns"]["sales.sales_order"]["channel"] = "text"
        new["values"]["automation.rule.trigger_kind"] = ["created"]
        new["watchable"]["order"] = ["status", "total"]
        self.assertEqual(kinds(contract.compare(old, new, "schema")), {
            ("quebra", "coluna sales.sales_order.note"), ("acréscimo", "coluna sales.sales_order.channel"),
            ("quebra", "valores de automation.rule.trigger_kind: sai status"),
            ("acréscimo", "mudança vigiável order.total")})
        typed = copy.deepcopy(old)
        typed["columns"]["sales.sales_order"]["number"] = "text not null"
        self.assertEqual(contract.compare(old, typed, "schema")[0][0], "quebra")


class TestGuard(unittest.TestCase):
    """D2, D4, RF-085-03: before the stable version a break warns; after it, a break needs its approved entry, and an
    approved entry needs its break."""

    def setUp(self):
        self.root = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.root, "contract"))
        self.routines = {"sales.invoice_order": copy.deepcopy(CODE["routines"]["sales.invoice_order"])}
        open(os.path.join(self.root, "contract", "routines.json"), "w").write(contract.dump(self.routines))
        self.breaks = os.path.join(self.root, "breaks.md")

    def tearDown(self):
        shutil.rmtree(self.root)

    def stable(self, version):
        json.dump({"stable": version}, open(os.path.join(self.root, "contract", "meta.json"), "w"))

    def entry(self, item, approved):
        open(self.breaks, "w").write("# Quebras\n\n### " + item + "\n- **Motivo (D4):** segurança\n- **Aprovação:** "
                                     + ("dono do produto, 18/12/2026" if approved else "(dono do produto, data)") + "\n")

    def run_check(self, new):
        return contract.check({"routines": new}, self.root, self.breaks)

    def without_number(self):
        new = copy.deepcopy(self.routines)
        new["sales.invoice_order"]["params"].pop("number")
        return new

    def test_d2_before_the_stable_version_a_break_warns_and_the_stale_snapshot_fails(self):
        lines, failed = self.run_check(self.without_number())
        self.assertTrue(failed)
        self.assertTrue(any(l.startswith("  aviso:") and "parâmetro number" in l for l in lines), lines)
        self.assertEqual(self.run_check(copy.deepcopy(self.routines)), ([], False))

    def test_ca_085_01_after_the_stable_version_the_break_needs_its_approved_entry(self):
        self.stable("1.0.0")
        item = "rotina sales.invoice_order: parâmetro number"
        lines, _ = self.run_check(self.without_number())
        self.assertTrue(any(l.startswith("  QUEBRA:") and item in l for l in lines), lines)
        self.entry(item, approved=False)                                       # the model's line does not count
        self.assertTrue(any(l.startswith("  QUEBRA:") for l in self.run_check(self.without_number())[0]))
        self.entry(item, approved=True)
        self.assertTrue(any("registrada e aprovada" in l for l in self.run_check(self.without_number())[0]))

    def test_rf_085_03_an_approved_entry_without_its_break_fails(self):
        self.stable("1.0.0")
        self.entry("rotina sales.invoice_order: parâmetro number", approved=True)
        lines, failed = self.run_check(copy.deepcopy(self.routines))
        self.assertTrue(failed)
        self.assertTrue(any("registro sem quebra correspondente" in l for l in lines), lines)

    def test_the_register_of_the_product_has_no_entry_yet(self):
        self.assertEqual(contract.read_breaks(), set())
        self.assertIsNone(contract.meta()["stable"])


class TestReader(unittest.TestCase):
    def test_a_header_nobody_classified_fails_the_inventory(self):
        root = tempfile.mkdtemp()
        try:
            os.makedirs(os.path.join(root, "priv", "programs"))
            open(os.path.join(root, "priv", "programs", "x.y.py"), "w").write("# ana:shiny yes\ndef main():\n    return {'a': 1}\n")
            with self.assertRaises(contract.ContractError):
                contract.read_programs(root)
            open(os.path.join(root, "priv", "programs", "x.y.py"), "w").write("RESULT = ['a']\ndef main():\n    return 1\n")
            with self.assertRaises(contract.ContractError):
                contract.read_programs(root)
        finally:
            shutil.rmtree(root)

    def test_results_are_followed_where_it_is_certain(self):
        import ast
        src = ('FIELDS = ["a", "b"]\n'
               'def helper():\n    return {"x": 1, "y": 2}\n'
               'def main(k=None):\n'
               '    r = helper()\n'
               '    if k:\n        return {**r, "z": 3}\n'
               '    return {"x": 0, "y": 0, "z": 0}\n'
               'def other():\n    return [{"value": 1, "label": "a"} for _ in []]\n'
               'def rows():\n    return ana.sql("SELECT p.code, p.name AS label, count(*) AS n FROM base.product p")\n'
               'def comp(pol):\n    return {k: pol[k] for k in FIELDS}\n'
               'def unknown():\n    return compute()\n')
        sh = contract.Shapes({"p": ast.parse(src)})
        fn = lambda n: sh.function("p", n)                                    # noqa: E731
        self.assertEqual(sh.returns("p", fn("main")), {"keys": ["x", "y", "z"]})
        self.assertEqual(sh.returns("p", fn("other")), {"rows": ["label", "value"]})
        self.assertEqual(sh.returns("p", fn("rows")), {"rows": ["code", "label", "n"]})
        self.assertEqual(sh.returns("p", fn("comp")), {"keys": ["a", "b"]})
        self.assertIsNone(sh.returns("p", fn("unknown")))


if __name__ == "__main__":
    unittest.main()
