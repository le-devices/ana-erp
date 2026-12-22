# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Spec 059 fase 1, etapa 4 (T-059-03, D3, RNF-059-02), without a database: the bills of an invoice whose note is on its
way are held — the automatic paths that pick open bills to settle, offset or show in the portal leave them out (the
database refuses the settlement anyway; this keeps those paths from failing on them) — and which stopped receipts a
bill may explain is one rule in one function (L-091)."""
import ast
import os
import re
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..", "..")
sys.path.insert(0, HERE)
from test_bulk_writing_functions import final_functions  # noqa: E402

# The programs that pick open bills by themselves (identification of receipts, automatic bank matching, offsets of
# credits) and the portal's list: a held bill is not theirs yet.
AUTOMATIC = ("finance.receipt_rules.py", "finance.reconcile_rules.py", "finance.banking.py", "files.my_invoices.py")
BY_ID = re.compile(r"(?<![\w.])id = ANY\(\$1\)")       # the bill's own id — not party_id


def queries(path):
    """Each SQL text of a program (adjacent literals are one constant)."""
    with open(path, encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    for n in ast.walk(tree):
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and ("FROM finance.bill " in n.value
                                                                         or "JOIN finance.bill " in n.value):
            yield n.lineno, " ".join(n.value.split())


class TestHeldBills(unittest.TestCase):
    def test_t_059_03_automatic_paths_leave_the_held_bills_out(self):
        missing = []
        for name in AUTOMATIC:
            for line, sql in queries(os.path.join(ROOT, "priv", "programs", name)):
                if sql.upper().startswith(("UPDATE", "INSERT", "DELETE")):
                    continue
                picks_open = "status = 'open'" in sql or name == "files.my_invoices.py"
                # Bills already chosen (by id) are locked again; they came from a query that has the filter.
                if picks_open and not BY_ID.search(sql) and "fiscal_hold" not in sql:
                    missing.append(f"{name}:{line}")
        self.assertEqual(missing, [], "consulta automática de títulos abertos sem 'NOT fiscal_hold': o título retido "
                                      "aguarda a nota fiscal (spec 059, D3)")

    def test_rnf_059_02_the_database_holds_settlement_charge_and_release(self):
        f = final_functions()
        guard = f["finance.bill_fiscal_guard"]
        self.assertIn("NEW.status = 'settled'", guard)
        self.assertIn("v_status IS DISTINCT FROM 'authorized'", guard)
        self.assertIn("v_status IN ('queued', 'authorized')", guard)
        self.assertIn("fiscal_hold", f["finance.charge_fiscal_guard"])
        self.assertIn("SET fiscal_hold = false WHERE fiscal_document_id = NEW.id", f["fiscal.release_bills"])


class TestOneRuleForRecheck(unittest.TestCase):
    def test_l_091_which_receipts_a_bill_explains_lives_in_one_function(self):
        f = final_functions()
        rule = "r.reason IN ('no_bill', 'amount_differs', 'ambiguous')"
        holders = sorted(n for n, body in f.items() if rule in " ".join(body.split()))
        self.assertEqual(holders, ["finance.receipt_recheck_for"], "a regra de quais recebimentos parados um título explica "
                                                                    "mora em finance.receipt_recheck_for; chame-a")
        for caller in ("finance.receipt_recheck_bill", "fiscal.release_bills"):
            self.assertIn("finance.receipt_recheck_for(", f[caller], caller)


if __name__ == "__main__":
    unittest.main()
