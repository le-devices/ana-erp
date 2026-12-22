# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
"""L-089: the documents (CNPJ, CPF) the battery registers come from one allocator per run (fresh_cnpj, fresh_cpf in
tests/integration/test_integration.py). Two tests that each derived their own from SUFFIX ("{SUFFIX}0002") made the same
CNPJ, and the second one failed with DUPLICATE_TAX_ID — depending only on which ran first.

Run: python3 -m unittest tests/runtime/test_test_data.py
"""
import ast
import glob
import os
import unittest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
BUILDERS = {"cnpj", "cpf", "cnpj_alnum"}


class TestDocumentsComeFromTheAllocator(unittest.TestCase):
    def test_l_089_no_test_derives_a_cnpj_or_cpf_from_the_run_suffix(self):
        found = []
        for path in sorted(glob.glob(os.path.join(ROOT, "tests", "**", "*.py"), recursive=True)):
            with open(path, encoding="utf-8") as fh:
                tree = ast.parse(fh.read())
            for fn in ast.walk(tree):
                if not isinstance(fn, (ast.FunctionDef, ast.Module)) or getattr(fn, "name", "").startswith("fresh_"):
                    continue
                for node in ast.walk(fn):
                    if isinstance(node, ast.Call) and getattr(node.func, "id", None) in BUILDERS and any(
                            isinstance(n, ast.Name) and n.id == "SUFFIX" for a in node.args for n in ast.walk(a)):
                        found.append(f"{os.path.relpath(path, ROOT)}:{node.lineno}")
        self.assertEqual(sorted(set(found)), [], "documento derivado do SUFFIX: use fresh_cnpj() ou fresh_cpf()")


if __name__ == "__main__":
    unittest.main()
