# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
"""L-089, L-090: what the battery creates belongs to its own test.

L-089: the documents (CNPJ, CPF) the battery registers come from one allocator per run (fresh_cnpj, fresh_cpf in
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


def _suffix_literal(node):
    """The text of an f-string made only of constants and {SUFFIX} ("NS{SUFFIX}"), else None."""
    out = []
    for v in node.values:
        if isinstance(v, ast.Constant):
            out.append(v.value)
        elif isinstance(v, ast.FormattedValue) and isinstance(v.value, ast.Name) and v.value.id == "SUFFIX" \
                and v.format_spec is None and v.conversion == -1:
            out.append("{SUFFIX}")
        else:
            return None
    text = "".join(out)
    return text if "{SUFFIX}" in text else None


class TestRunNamesBelongToOneClass(unittest.TestCase):
    def test_l_090_a_name_made_from_the_run_suffix_is_used_by_one_test_class(self):
        """L-090: TestRuntime and TestFiscalDocuments both created the product f"NS{SUFFIX}"; the one that ran second
        failed (a unique key), and only when the first had got that far. A literal with {SUFFIX} belongs to one class."""
        owners = {}
        for path in sorted(glob.glob(os.path.join(ROOT, "tests", "**", "*.py"), recursive=True)):
            with open(path, encoding="utf-8") as fh:
                tree = ast.parse(fh.read())
            for cls in (n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)):
                for node in ast.walk(cls):
                    text = isinstance(node, ast.JoinedStr) and _suffix_literal(node)
                    if text:
                        owners.setdefault(text, set()).add(f"{os.path.relpath(path, ROOT)}:{cls.name}")
        shared = {k: sorted(v) for k, v in owners.items() if len(v) > 1}
        self.assertEqual(shared, {}, "o mesmo nome derivado do SUFFIX em duas classes de teste: dê um prefixo próprio")


if __name__ == "__main__":
    unittest.main()
