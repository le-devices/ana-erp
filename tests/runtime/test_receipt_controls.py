# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
"""L-080: a new way to settle a bill or to wait for the bank's credit must enter the controls that already exist —
the automatic reconciliation of each subledger against the ledger (spec 038) and the undoing of a statement line's
reconciliation (RF-017-07). Checked on the code, with no core."""
import ast
import glob
import os
import re
import unittest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


def migrations():
    return [read(os.path.relpath(f, ROOT)) for f in sorted(glob.glob(os.path.join(ROOT, "priv", "migrations", "*.sql")))]


def last_definition(name):
    found = None
    for text in migrations():
        m = re.findall(r"CREATE (?:OR REPLACE )?FUNCTION " + re.escape(name) + r"\(\).*?\n\$\$;", text, re.S)
        found = m[-1] if m else found
    return found


class TestReceiptControls(unittest.TestCase):
    def test_l_080_every_transit_account_is_reconciled_against_its_subledger(self):
        src = read("priv", "programs", "finance.receipt_rules.py")
        transit = next(ast.literal_eval(n.value) for n in ast.parse(src).body
                       if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", None) == "TRANSIT")
        fn = last_definition("finance.reconciliation")
        self.assertIsNotNone(fn)
        for key in sorted(set(transit.values()) | {"gateway_receivable"}):
            self.assertIn(f"SELECT '{key}'", fn, f"conta de trânsito {key} fora de finance.reconciliation(): ponha a linha "
                                                 "dela (razão auxiliar × contabilidade) numa migração nova")

    def test_l_080_every_payout_link_is_released_when_the_reconciliation_is_undone(self):
        tables = set()
        for text in migrations():
            tables |= set(re.findall(r"ALTER TABLE (finance\.\w+)\s[^;]*?ADD COLUMN payout_line_id", text, re.S))
            tables |= set(re.findall(r"CREATE TABLE (finance\.\w+) \((?:[^;]*?)\bpayout_line_id\b", text, re.S))
        self.assertTrue({"finance.charge", "finance.receipt", "finance.receipt_credit"} <= tables, tables)
        undo = read("priv", "programs", "finance.unmatch_statement_line.py")
        for t in sorted(tables):
            self.assertRegex(undo, re.escape(f"UPDATE {t} SET payout_line_id = NULL"),
                             f"{t}.payout_line_id não é solto ao desfazer a conciliação da linha")

    def test_l_080_a_settlement_without_a_statement_line_is_on_record(self):
        # M-01 (spec 042): "settled without a settlement on record" reads every way a bill is settled.
        src = read("priv", "programs", "finance.reconciliations.py")
        for source in ("finance.bank_match", "finance.offset", "finance.charge", "finance.receipt_bill"):
            self.assertIn(f"FROM {source}", src)
        self.assertIn("INSERT INTO finance.receipt_bill", read("priv", "programs", "finance.receipt_rules.py"))


if __name__ == "__main__":
    unittest.main()
