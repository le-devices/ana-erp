# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
"""L-106, L-109 (ana_lib.util.search) without a database: what a person types in a search box goes into LIKE as itself,
and the search knows when a trigram index can find it.

Run: python3 -m unittest tests/runtime/test_search.py
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_tax import _load  # noqa: E402  (loads the libraries straight from priv/programs)

search = _load("util.search")


class TestLike(unittest.TestCase):
    def test_percent_underscore_and_backslash_are_characters(self):
        self.assertEqual(search.like("10%"), "10\\%")
        self.assertEqual(search.like("ABC_1"), "ABC\\_1")
        self.assertEqual(search.like("C:\\x"), "C:\\\\x")
        self.assertEqual(search.like("  pedido 12  "), "pedido 12")

    def test_empty_is_no_filter(self):
        for t in (None, "", "   "):
            self.assertIsNone(search.like(t))


class TestIndexable(unittest.TestCase):
    def test_three_letters_or_digits_in_a_row(self):
        for t in ("ped", "nf 123", "ação", "a b 123"):
            self.assertTrue(search.indexable(t), t)

    def test_less_reads_the_whole_table(self):
        for t in (None, "", "ab", "a b c", "1-2-3", "__%", "L1"):
            self.assertFalse(search.indexable(t), t)


if __name__ == "__main__":
    unittest.main()
