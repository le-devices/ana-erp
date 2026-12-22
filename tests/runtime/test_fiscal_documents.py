# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Spec 059 (T-059-01), L-079: the paths of a fiscal document's situation live in the library (fiscal.documents,
TRANSITIONS — what the screens offer) and in the trigger fiscal.document_guard (what the database allows): the same."""
import ast
import glob
import os
import re
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..", "..")


class TestFiscalTransitionsInOnePlace(unittest.TestCase):
    def test_l_079_the_trigger_and_the_library_allow_the_same_paths(self):
        with open(os.path.join(ROOT, "priv", "programs", "fiscal.documents.py"), encoding="utf-8") as fh:
            body = ast.parse(fh.read()).body
        lib = next(ast.literal_eval(n.value) for n in body
                   if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", None) == "TRANSITIONS")
        status = next(ast.literal_eval(n.value) for n in body
                      if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", None) == "STATUS")
        last = None
        for f in sorted(glob.glob(os.path.join(ROOT, "priv", "migrations", "*.sql"))):
            with open(f, encoding="utf-8") as fh:
                text = fh.read()
            m = re.findall(r"CREATE (?:OR REPLACE )?FUNCTION fiscal\.document_guard\(\).*?END \$\$;", text, re.S)
            last = m[-1] if m else last
            table = re.findall(r"CREATE TABLE fiscal\.document \((.*?)\n\);", text, re.S)
            checks = re.findall(r"CHECK \(status IN \(([^)]*)\)\)", table[-1]) if table else []
            if checks:
                self.assertEqual(set(re.findall(r"'([^']+)'", checks[-1])), set(status), "situação nova: no CHECK e em STATUS")
        self.assertIsNotNone(last, "gatilho fiscal.document_guard não encontrado nas migrações")
        listed = re.search(r"\(OLD\.status, NEW\.status\) IN \((.*?)\) THEN", last, re.S).group(1)
        trigger = set(re.findall(r"\('([a-z]+)', '([a-z]+)'\)", listed))
        self.assertEqual(trigger, set(lib), "caminho novo da situação: no gatilho fiscal.document_guard (migração nova) "
                                            "e em TRANSITIONS de fiscal.documents")


if __name__ == "__main__":
    unittest.main()
