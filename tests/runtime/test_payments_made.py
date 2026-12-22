# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Spec 080 fase 2, etapa 3 (T-080-09): the payments the company makes, in the same record of the receipts — checked on
the code, with no core."""
import ast
import glob
import os
import re
import sys
import types
import unittest
from decimal import Decimal

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..", "..")
PROGRAMS = os.path.join(ROOT, "priv", "programs")


def _load(name):
    """A library of the product with a stub `ana` (only what the pure functions touch)."""
    ana = types.ModuleType("ana")
    ana.Error = type("Error", (Exception,), {})
    lib, fin = types.ModuleType("ana_lib"), types.ModuleType("ana_lib.finance")
    lib.finance = fin
    fin.banking = types.ModuleType("ana_lib.finance.banking")
    stubs = {"ana": ana, "ana_lib": lib, "ana_lib.finance": fin, "ana_lib.finance.banking": fin.banking}
    saved = {k: sys.modules.get(k) for k in stubs}
    sys.modules.update(stubs)
    try:
        m = types.ModuleType(name)
        with open(os.path.join(PROGRAMS, f"finance.{name}.py"), encoding="utf-8") as f:
            exec(compile(f.read(), f"finance.{name}", "exec"), m.__dict__)
        return m
    finally:
        for k, v in saved.items():
            if v is None:
                del sys.modules[k]
            else:
                sys.modules[k] = v


def migrations():
    out = []
    for f in sorted(glob.glob(os.path.join(ROOT, "priv", "migrations", "*.sql"))):
        with open(f, encoding="utf-8") as fh:
            out.append(fh.read())
    return out


def last_definition(name, args=""):
    found = None
    for text in migrations():
        m = re.findall(r"CREATE (?:OR REPLACE )?FUNCTION " + re.escape(name) + r"\(" + re.escape(args) + r"\).*?END \$\$;",
                       text, re.S)
        found = m[-1] if m else found
    return found


class TestSettlementBalances(unittest.TestCase):
    """L-083: a payment to a supplier with a difference within the tolerance made an unbalanced entry (the difference
    was booked as if money had come in) — every settlement, in both directions, balances."""

    def test_l_083_every_settlement_balances_in_both_directions(self):
        banking = _load("banking")
        tol = Decimal("1.00")
        for kind, sign in (("receivable", 1), ("payable", -1)):
            for due, paid in (("100.00", "100.00"), ("100.00", "100.50"), ("100.00", "99.40"), ("100.00", "130.00"),
                              ("100.00", "60.00")):
                bills = [{"id": 1, "kind": kind, "amount": Decimal(due), "account": "X", "due_date": None}]
                applied, residuals, _, adjustment, excess = banking.allocate(bills, Decimal(paid), tol)
                lines = banking.journal_lines("BANK", sign * Decimal(paid), applied, adjustment, excess, kind)
                debit = sum(d for _, d, _ in lines)
                credit = sum(c for _, _, c in lines)
                self.assertEqual(debit, credit, f"{kind}: título {due}, pago {paid} → {lines}")
                if adjustment and kind == "payable":
                    keys = {a for a, _, _ in lines if a.startswith("@")}
                    self.assertTrue(keys <= {"@interest_paid", "@discounts_obtained"}, keys)

    def test_l_083_the_accounts_of_the_difference_exist(self):
        src = "\n".join(migrations())
        for key in ("interest_paid", "discounts_obtained"):
            self.assertRegex(src, r"\('" + key + r"', '[0-9.]+'", f"conta padrão {key} sem migração")


class TestOneRecordBothDirections(unittest.TestCase):
    def test_the_same_pix_id_is_two_transactions_when_the_money_goes_between_own_accounts(self):
        rr = _load("receipt_rules")
        self.assertEqual(rr.txn_key(None, end_to_end_id="E1"), "pix:E1")
        self.assertEqual(rr.txn_key(None, end_to_end_id="E1", direction="out"), "out:pix:E1")
        self.assertEqual(rr.txn_key(None, bank_account="B", line_key="h:1", direction="out"), "line:B:h:1")

    def test_every_reason_has_its_words_for_a_payment(self):
        rr = _load("receipt_rules")
        self.assertEqual(set(rr.REASONS_OUT), set(rr.REASONS))
        self.assertEqual(rr.reason_text("out", "payer_unknown"), "favorecido não encontrado")

    def test_the_reprocessing_triggers_look_at_the_direction(self):
        # A bill to pay must not wake receipts, nor a payer link payments (and the reverse).
        # L-091: the rule of a bill lives in finance.receipt_recheck_for (the new bill and the released one call it).
        self.assertIn("finance.receipt_recheck_for(", last_definition("finance.receipt_recheck_bill"))
        bill = last_definition("finance.receipt_recheck_for", "p_kind text[], p_party integer[], p_amount numeric[]")
        self.assertIn("r.direction = CASE b.kind WHEN 'receivable' THEN 'in' ELSE 'out' END", bill)
        self.assertIn("r.direction = 'in'", last_definition("finance.receipt_recheck_link"))
        self.assertIn("r.direction = 'out'", last_definition("finance.receipt_recheck_payee"))

    def test_an_ignored_line_takes_its_stopped_record_with_it(self):
        self.assertIn("NEW.status = 'ignored'", last_definition("finance.receipt_follow_line"))

    def test_the_list_reads_one_direction(self):
        with open(os.path.join(PROGRAMS, "finance.receipts.py"), encoding="utf-8") as f:
            src = f.read()
        self.assertNotIn("direction = 'in'", src)
        tree = ast.parse(src)
        params = next(ast.literal_eval(n.value) for n in tree.body
                      if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", None) == "PARAMS")
        self.assertEqual([c[0] for c in params["direction"]["choices"]], ["in", "out"])

    def test_undoing_a_pair_reopens_both_lines(self):
        with open(os.path.join(PROGRAMS, "finance.unmatch_statement_line.py"), encoding="utf-8") as f:
            src = f.read()
        self.assertIn('startswith(("TRF-", "DEVR-"))', src)
        self.assertIn("WHERE id = ANY($1)\", pair)", src)


if __name__ == "__main__":
    unittest.main()
