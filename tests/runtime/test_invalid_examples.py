# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
"""L-101: a document typed by hand as the wrong example ("12345678900" for a NIS) may happen to have the right check
digit — the routine accepted it and the test failed 35 minutes after the push. Every document literal that a test
offers as wrong (on a line that expects INVALID_NIS / INVALID_TAX_ID, or assigned to a name starting with `bad`) is
checked here against the check digits, in a second, with no core.

Run: python3 -m unittest tests/runtime/test_invalid_examples.py
"""

import glob
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SOURCES = sorted(glob.glob(os.path.join(ROOT, "tests", "integration", "*.py"))
                 + glob.glob(os.path.join(ROOT, "tests", "runtime", "*.py")))
LITERAL = re.compile(r"""["']([0-9A-Za-z./\-]{11,18})["']""")
WRONG_LINE = re.compile(r"INVALID_(NIS|TAX_ID)|^\s*bad\w*\s*=")


def nis_ok(d):
    if not re.fullmatch(r"\d{11}", d):
        return False
    r = 11 - sum(int(c) * w for c, w in zip(d, (3, 2, 9, 8, 7, 6, 5, 4, 3, 2))) % 11
    return int(d[10]) == (0 if r >= 10 else r)


def cpf_ok(d):
    if not re.fullmatch(r"\d{11}", d) or len(set(d)) == 1:
        return False
    for n in (9, 10):
        r = sum(int(d[i]) * (n + 1 - i) for i in range(n)) * 10 % 11
        if int(d[n]) != (0 if r == 10 else r):
            return False
    return True


def cnpj_ok(d):
    d = d.upper()
    if not re.fullmatch(r"[0-9A-Z]{12}\d{2}", d) or len(set(d)) == 1:
        return False
    w = [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
    for n in (12, 13):
        r = sum((ord(d[i]) - 48) * w[i + 13 - n] for i in range(n)) % 11
        if int(d[n]) != (0 if r < 2 else 11 - r):
            return False
    return True


def valid(literal, code):
    d = re.sub(r"[./\-]", "", literal)
    if code == "NIS":
        return nis_ok(d)
    return cpf_ok(d) if len(d) == 11 else cnpj_ok(d) if len(d) == 14 else False


def wrong_examples(text):
    """(line number, literal, kind) of every document a test offers as wrong."""
    out = []
    for n, line in enumerate(text.splitlines(), 1):
        m = WRONG_LINE.search(line)
        if not m:
            continue
        kind = "NIS" if "NIS" in line or "nis" in line else "TAX_ID"
        for lit in LITERAL.findall(line):
            if re.search(r"\d", lit) and len(re.sub(r"[./\-]", "", lit)) in (11, 14):
                out.append((n, lit, kind))
    return out


class InvalidExamplesTest(unittest.TestCase):

    def test_l_101_every_wrong_example_is_really_wrong(self):
        found = []
        for path in SOURCES:
            if os.path.basename(path) == os.path.basename(__file__):
                continue
            with open(path, encoding="utf-8") as f:
                for n, lit, kind in wrong_examples(f.read()):
                    if valid(lit, kind):
                        found.append(f"{os.path.relpath(path, ROOT)}:{n}: {lit} passa no dígito ({kind})")
        self.assertEqual(found, [], "exemplo 'errado' que é válido — derive do certo trocando o dígito")

    def test_l_101_the_guard_sees_the_case_that_failed(self):
        self.assertTrue(nis_ok("12345678900"))
        line = 'self.err("payroll.save_person", employee=emp, nis="12345678900")["code"], "INVALID_NIS")'
        self.assertEqual(wrong_examples(line), [(1, "12345678900", "NIS")])
        self.assertTrue(valid("12345678900", "NIS"))

    def test_the_validators_agree_with_known_examples(self):
        self.assertTrue(cnpj_ok("11222333000181"))
        self.assertFalse(cnpj_ok("11222333000182"))
        self.assertTrue(cnpj_ok("12ABC34501DE35"))
        self.assertFalse(cpf_ok("11111111111"))
        self.assertFalse(nis_ok("12345678901"))


if __name__ == "__main__":
    unittest.main()
