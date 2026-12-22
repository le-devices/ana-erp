# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
"""L-089, L-090, L-094, L-095: what a test creates belongs to its own test.

L-089: the documents (CNPJ, CPF) the battery registers come from one allocator per run (fresh_cnpj, fresh_cpf in
tests/integration/test_integration.py). Two tests that each derived their own from SUFFIX ("{SUFFIX}0002") made the same
CNPJ, and the second one failed with DUPLICATE_TAX_ID — depending only on which ran first.

L-094: a runtime test that puts a stub module (without a spec) into sys.modules when it is imported leaks it into every
test of the same run; one that stubbed `ana` broke the sandbox test, which asks the import system about `ana`.

L-095: a timeline that a background worker also writes (the delivery robot adds its notes to a fiscal document's
timeline) cannot be read whole by a test: the count depends on who comes first. Tests read it by the kind of step.

Run: python3 -m unittest tests/runtime/test_test_data.py
"""
import ast
import glob
import os
import subprocess
import sys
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



class TestNoStubLeaksAtImport(unittest.TestCase):
    def test_l_094_importing_the_runtime_tests_leaves_no_stub_module_behind(self):
        """Every runtime test module imported in one process (as the suite does): no top-level module without a spec
        stays in sys.modules — besides ana_lib, the package of the product's libraries the tests load on purpose."""
        here = os.path.dirname(os.path.abspath(__file__))
        names = sorted(os.path.basename(p)[:-3] for p in glob.glob(os.path.join(here, "test_*.py")))
        code = ("import importlib, sys\n"
                f"sys.path.insert(0, {here!r})\n"
                f"for n in {names!r}:\n"
                "    importlib.import_module(n)\n"
                "bad = sorted(k for k, m in list(sys.modules.items()) if '.' not in k and k not in ('__main__', 'ana_lib') "
                "and getattr(m, '__spec__', None) is None)\n"
                "print(','.join(bad))\n")
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=300, cwd=here)
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        self.assertEqual(r.stdout.strip(), "", "módulo falso deixado em sys.modules ao importar um teste: "
                                               "ponha o falso só no módulo que o usa, ou restaure no fim")



# Tables a background worker also writes, and the column a test must filter by when it reads them (L-095).
SHARED_TIMELINES = {"fiscal.document_event": "kind"}


class TestTimelinesReadByKind(unittest.TestCase):
    @staticmethod
    def texts(tree):
        """(line, SQL text) of every string literal; an f-string counts by its literal parts (adjacent pieces are one)."""
        inside = {id(v) for n in ast.walk(tree) if isinstance(n, ast.JoinedStr) for v in n.values}
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in inside:
                yield node.lineno, node.value
            elif isinstance(node, ast.JoinedStr):
                yield node.lineno, "".join(v.value if isinstance(v, ast.Constant) else "{}" for v in node.values)

    def test_l_095_a_timeline_written_in_the_background_is_read_by_kind(self):
        bad = []
        for path in sorted(glob.glob(os.path.join(ROOT, "tests", "**", "test_*.py"), recursive=True)):
            with open(path, encoding="utf-8") as fh:
                source = fh.read()
            if not any(t in source for t in SHARED_TIMELINES):
                continue
            for line, text in self.texts(ast.parse(source)):
                for table, column in SHARED_TIMELINES.items():
                    if f"FROM {table}" not in text or text.lstrip().upper().startswith(("UPDATE", "DELETE")):
                        continue
                    if not any(f"{column} {op}" in text for op in ("=", "<>", "IN", "NOT IN")):
                        bad.append(f"{os.path.relpath(path, ROOT)}:{line}")
        self.assertEqual(bad, [], "linha do tempo que um robô também escreve lida inteira: filtre pelo tipo do passo")

if __name__ == "__main__":
    unittest.main()
