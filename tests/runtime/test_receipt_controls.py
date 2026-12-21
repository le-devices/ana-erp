# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
"""L-080: a new way to settle a bill or to wait for the bank's credit must enter the controls that already exist —
the automatic reconciliation of each subledger against the ledger (spec 038) and the undoing of a statement line's
reconciliation (RF-017-07). Checked on the code, with no core."""
import ast
import glob
import json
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


class TestForeignKeyIndexes(unittest.TestCase):
    """L-082 (repeat of L-026): a partial index on a foreign key's column cannot serve the key's check — found by the
    integration battery 35 minutes later; here on the migrations' text, in a second."""

    def test_l_082_a_foreign_key_column_with_only_a_partial_index(self):
        fks, indexes, dropped = set(), {}, set()
        for text in migrations():
            dropped |= set(re.findall(r"ALTER TABLE ([\w.]+) DROP CONSTRAINT (?:IF EXISTS )?(\w+_fkey)\b", text))
            for table, body in re.findall(r"CREATE TABLE (?:IF NOT EXISTS )?([\w.]+) \((.*?)\n\);", text, re.S):
                for col in re.findall(r"^\s+(\w+)\s+[^\n]*?\bREFERENCES\b", body, re.M):
                    fks.add((table, col))
                # Primary keys and unique constraints are indexes too (their first column).
                for col in re.findall(r"^\s+(\w+)\s+[^\n]*?\b(?:PRIMARY KEY|UNIQUE)\b", body, re.M):
                    indexes.setdefault((table, col), set()).add(True)
                for cols in re.findall(r"(?:PRIMARY KEY|UNIQUE)\s*\(([^)]*)\)", body):
                    indexes.setdefault((table, cols.split(",")[0].strip()), set()).add(True)
            for table, cols in re.findall(r"ALTER TABLE ([\w.]+)[^;]*?ADD (?:CONSTRAINT \w+ )?(?:PRIMARY KEY|UNIQUE)\s*\(([^)]*)\)", text, re.S):
                indexes.setdefault((table, cols.split(",")[0].strip()), set()).add(True)
            for table, col in re.findall(r"ALTER TABLE ([\w.]+)[^;]*?ADD COLUMN (\w+) [^,;]*?\bREFERENCES\b", text, re.S):
                fks.add((table, col))
            for table, cols, rest in re.findall(r"CREATE (?:UNIQUE )?INDEX (?:IF NOT EXISTS )?\w+ ON ([\w.]+)"
                                                r"(?: USING \w+)? \(([^)]*)\)([^;]*);", text):
                first = cols.split(",")[0].strip().split(" ")[0]
                where = re.search(r"WHERE (.*)", rest, re.S)
                usable = not where or where.group(1).strip() == f"{first} IS NOT NULL"
                indexes.setdefault((table, first), set()).add(usable)
        with open(os.path.join(ROOT, "tests", "fixtures", "fk_without_index.json"), encoding="utf-8") as f:
            listed = {k.split(" -> ")[0] for k in json.load(f)["references"]}
        fks = {(t, c) for t, c in fks if (t, f"{t.split('.')[-1]}_{c}_fkey") not in dropped}   # the default name
        partial_only = sorted(f"{t}.{c}" for (t, c) in fks if indexes.get((t, c)) == {False} and f"{t}.{c}" not in listed)
        self.assertEqual(partial_only, [], "coluna de chave estrangeira só com índice parcial: a conferência da chave não o "
                                           "usa — crie o índice inteiro (L-026)")


if __name__ == "__main__":
    unittest.main()
