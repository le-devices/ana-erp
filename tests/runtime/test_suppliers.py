# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fornecedores certificados without a database (spec 071, phase 1): the comparison of a public list with the
suppliers' CNPJs — formatted or not, alphanumeric CNPJ included, never inside a longer number — and the renewal steps
(each step once; a step skipped while the routine was off is folded into the next one).

The library is loaded straight from priv/programs. Run: python3 -m unittest tests/runtime/test_suppliers.py
"""

import datetime
import os
import sys
import types
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PROGRAMS = os.path.join(ROOT, "priv", "programs")


def _load(name):
    mod_name = "ana_lib." + name
    if mod_name in sys.modules:
        return sys.modules[mod_name]
    package = "ana_lib." + name.split(".")[0]
    for pkg in ("ana_lib", package):
        if pkg not in sys.modules:
            p = types.ModuleType(pkg)
            p.__path__ = []
            sys.modules[pkg] = p
    m = types.ModuleType(mod_name)
    with open(os.path.join(PROGRAMS, name + ".py"), encoding="utf-8") as f:
        src = f.read()
    sys.modules[mod_name] = m
    exec(compile(src, name, "exec"), m.__dict__)
    setattr(sys.modules[package], name.split(".")[1], m)
    return m


policy = _load("supplier.policy")


class TestListComparison(unittest.TestCase):
    """D9, CA-071-06, RNF-071-03: the whole list is compared here; nothing about the suppliers is sent."""

    SUPPLIERS = {1: "12.345.678/0001-95", 2: "11.222.333/0001-81", 3: "12.ABC.345/01DE-35", 4: "999"}

    def test_ca_071_06_formatted_plain_and_alphanumeric_cnpj_are_found(self):
        text = "EMPREGADOR;CNPJ\nFazenda A;12.345.678/0001-95\nOficina B;12ABC34501DE35\n"
        self.assertEqual(policy.found_in_text(text, self.SUPPLIERS), {1: "12345678000195", 3: "12ABC34501DE35"})

    def test_a_cnpj_inside_a_longer_number_is_not_a_match(self):
        self.assertEqual(policy.found_in_text("processo 9911222333000181 de 2026", self.SUPPLIERS), {})

    def test_root_match_finds_another_branch_only_when_asked(self):
        text = "Autuação: 11.222.333/0005-15 área embargada"
        self.assertEqual(policy.found_in_text(text, self.SUPPLIERS), {})
        self.assertEqual(policy.found_in_text(text, self.SUPPLIERS, match="root"), {2: "11222333000181"})

    def test_a_supplier_without_a_cnpj_is_never_matched(self):
        self.assertEqual(policy.found_in_text("999 999 999", self.SUPPLIERS), {})


class TestRenewalSteps(unittest.TestCase):
    """D8, CA-071-05: 60, 30 and 7 days before; each step once."""

    TODAY = datetime.date(2026, 12, 3)

    def step(self, days_left, warned=()):
        return policy.step_due(self.TODAY + datetime.timedelta(days=days_left), [60, 30, 7], list(warned), self.TODAY)

    def test_ca_071_05_each_step_once(self):
        self.assertIsNone(self.step(61))
        self.assertEqual(self.step(60), 60)
        self.assertIsNone(self.step(45, [60]))
        self.assertEqual(self.step(30, [60]), 30)
        self.assertEqual(self.step(7, [60, 30]), 7)
        self.assertIsNone(self.step(3, [60, 30, 7]))

    def test_a_skipped_step_is_folded_into_the_next(self):
        # The routine was off from 60 to 25 days: one warning (30), and the 60 step is marked together by the routine.
        self.assertEqual(self.step(25), 30)

    def test_expired_is_not_a_warning(self):
        self.assertIsNone(self.step(-1))


if __name__ == "__main__":
    unittest.main()
