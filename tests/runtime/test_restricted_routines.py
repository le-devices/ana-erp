# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
"""L-097: a group's patterns (`payroll.*`) restrict only routines marked restricted, and a routine of the product is
marked only by its header (`# ana:restricted yes`, read by ana_seeds and by the product updates). Without it, any user
ran the payroll's record and saw the salary. Every routine that reads a confidential table, or uses a library that
does, declares it — here, in a second, with no core.

Run: python3 -m unittest tests/runtime/test_restricted_routines.py
"""

import os
import re
import unittest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
PROGRAMS = os.path.join(ROOT, "priv", "programs")
# Tables whose rows only a group may read (spec 073, D9): salary, personal data, dependents.
CONFIDENTIAL = re.compile(r"\bpayroll\.(person|dependent|bond|contract)\b|from ana_lib\.payroll import|import ana_lib\.payroll")


def header(src, key):
    m = re.search(rf"^#\s*ana:{key}\s+(\S+)", src, re.M)
    return m.group(1) if m else None


class TestConfidentialRoutinesAreRestricted(unittest.TestCase):
    def test_l_097_a_routine_reading_confidential_data_is_restricted(self):
        open_ = []
        for f in sorted(os.listdir(PROGRAMS)):
            if not f.endswith(".py"):
                continue
            with open(os.path.join(PROGRAMS, f), encoding="utf-8") as fh:
                src = fh.read()
            if header(src, "kind") == "library" or not CONFIDENTIAL.search(src):
                continue
            if header(src, "restricted") != "yes":
                open_.append(f[:-3])
        self.assertEqual(open_, [], "rotina que lê dados sigilosos (folha) sem '# ana:restricted yes': qualquer usuário a roda")

    def test_l_097_the_guard_sees_an_open_routine(self):
        src = "# ana:description x\nfrom ana_lib.payroll import people\n"
        self.assertTrue(CONFIDENTIAL.search(src) and header(src, "restricted") != "yes")


if __name__ == "__main__":
    unittest.main()
