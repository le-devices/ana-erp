# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Spec 039 (the process simulator, ana_lib.bpm.sim) without a database: what is wrong in the simulation's parameters
comes back with a business code and the way out (L-108), never as a generic error.

Run: python3 -m unittest tests/runtime/test_bpm_sim.py
"""

import os
import random
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_tax import _load  # noqa: E402  (loads the libraries straight from priv/programs)
from runtime_errors import ana_for, Error  # noqa: E402  (the runtime's own error classes, only in bpm.sim: L-094)

sim = _load("bpm.sim")
ana_for(sim)
MODEL = {"nodes": [{"id": "s", "type": "start"}, {"id": "e", "type": "end"}], "edges": [{"from": "s", "to": "e"}]}


class TestSimulationErrors(unittest.TestCase):
    def test_l_108_an_unknown_distribution_names_the_field_and_the_choices(self):
        with self.assertRaises(Error) as e:
            sim.sample(random.Random(1), {"dist": "normal"})
        self.assertEqual((e.exception.code, e.exception.data), ("INVALID_PARAMETER", {"field": "dist"}))
        self.assertIn("triangular", e.exception.message)

    def test_l_108_too_large_says_what_to_reduce(self):
        with self.assertRaises(Error) as e:
            sim.simulate(MODEL, {}, {"days": 1_000_000, "arrivals_per_day": 10, "runs": 1})
        self.assertEqual(e.exception.code, "SIMULATION_TOO_LARGE")
        self.assertIn("reduza", e.exception.message)

    def test_a_small_simulation_still_runs(self):
        r = sim.simulate(MODEL, {}, {"days": 2, "arrivals_per_day": 3, "runs": 2, "seed": 7})
        self.assertGreater(r["cases"], 0)


if __name__ == "__main__":
    unittest.main()
