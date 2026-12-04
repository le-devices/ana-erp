# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Emissões without a database (spec 071, phase 2): the key of a factor as people type it (NCM with dots, item codes in
lower case, a catalog entry chosen from the list) and the kg CO2e shown to people.

The library is loaded straight from priv/programs. Run: python3 -m unittest tests/runtime/test_carbon.py
"""

import os
import sys
import types
import unittest
from decimal import Decimal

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


common = _load("carbon.common")


class TestFactorKey(unittest.TestCase):
    """D1, RF-071-01: the same factor whatever the way it is typed."""

    def test_ncm_keeps_only_digits(self):
        self.assertEqual(common.normalize_key("ncm", "8537.10.90"), "85371090")

    def test_item_and_group_in_upper_case(self):
        self.assertEqual(common.normalize_key("product", " aco-1 "), "ACO-1")
        self.assertEqual(common.normalize_key("item_group", "madeira"), "MADEIRA")

    def test_catalog_entry_chosen_from_the_list(self):
        self.assertEqual(common.normalize_key("fuel", "fuel:diesel"), "diesel")
        self.assertEqual(common.normalize_key("energy", "GRID"), "grid")

    def test_every_basis_has_its_units(self):
        self.assertEqual(common.PER_OF_BASIS["transport_mode"], ("t_km",))
        self.assertEqual(set(common.PER_OF_BASIS["product"]), {"kg", "unit", "brl"})


class TestKgForPeople(unittest.TestCase):
    """D10: kg below a tonne, tonnes above, Brazilian separators; nothing shown as zero when unknown."""

    def test_formats(self):
        self.assertEqual(common.kg(Decimal("2.5")), "2,500 kg")
        self.assertEqual(common.kg(Decimal("200")), "200,0 kg")
        self.assertEqual(common.kg(Decimal("12345.6")), "12,35 t")
        self.assertEqual(common.kg(None), "—")


class TestScopes(unittest.TestCase):
    """D4: each category in its scope."""

    def test_scope_of_each_category(self):
        self.assertEqual(common.SCOPE_OF, {"goods": 3, "energy": 2, "fuel": 1, "transport": 3})


if __name__ == "__main__":
    unittest.main()
