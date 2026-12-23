# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Spec 073 fase 1, etapa 1 (T-073-01, D1, D2) without a database: what a category asks for is data of the category,
and the same list tells the admission what to ask and the record what is still missing.

Run: python3 -m unittest tests/runtime/test_payroll_people.py
"""

import datetime
import os
import sys
import unittest
from decimal import Decimal

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_tax import _load  # noqa: E402  (loads the libraries straight from priv/programs)

_load("util.format")
people = _load("payroll.people")

CLT = {"person_fields": ["birth_date", "sex", "address"], "terms_fields": ["cbo", "weekly_hours"]}
OWNER = {"person_fields": ["birth_date"], "terms_fields": []}


class TestWhatTheCategoryAsksFor(unittest.TestCase):
    def test_t_073_01_missing_personal_data_in_business_terms(self):
        self.assertEqual(people.missing_person(None, CLT), ["data de nascimento", "sexo", "endereço"])
        full = {"birth_date": datetime.date(1990, 1, 1), "sex": "F",
                "address": {"street": "Rua A", "city": "3550308", "zip": "01001000"}}
        self.assertEqual(people.missing_person(full, CLT), [])
        # An address without the city or the CEP is not an address for the eSocial.
        self.assertEqual(people.missing_person({**full, "address": {"street": "Rua A"}}, CLT), ["endereço"])
        self.assertEqual(people.missing_person({"birth_date": datetime.date(1990, 1, 1)}, OWNER), [])

    def test_t_073_01_missing_terms_follow_the_category(self):
        self.assertEqual(people.missing_terms({"cbo": None, "weekly_hours": Decimal("40")}, CLT), ["CBO"])
        self.assertEqual(people.missing_terms({"cbo": None, "weekly_hours": None}, OWNER), [])

    def test_t_073_01_texts_of_the_record(self):
        self.assertEqual(people.period_text(datetime.date(2026, 1, 5), datetime.date(2026, 2, 28)), "05/01/2026 a 28/02/2026")
        self.assertEqual(people.period_text(datetime.date(2026, 3, 1), None), "desde 01/03/2026")
        self.assertEqual(people.salary_text({"salary": Decimal("6600"), "salary_unit": "month"}), "R$ 6.600,00 por mês")
        self.assertEqual(people.address_text({"street": "Rua A", "number": "10", "city_name": "São Paulo", "state": "SP",
                                              "zip": "01001000"}), "Rua A, 10; São Paulo — SP; CEP 01001-000")
        self.assertEqual(people.address_text({}), "—")


if __name__ == "__main__":
    unittest.main()
