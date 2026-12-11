# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Spec 062 (D9) and L-043: the before × after comparison of the core baseline fails on a real regression and not on
the noise of a shared runner — here, a delivery or two waiting for a Python process to start."""
import importlib.util
import os
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
_spec = importlib.util.spec_from_file_location("ab_compare", os.path.join(HERE, "..", "load", "ab_compare.py"))
ab = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ab)


def outbox(p50, p95):
    return {"outbox": {"messages": 100, "p50_ms": p50, "p95_ms": p95}}


class TestAbCompare(unittest.TestCase):
    def test_l_043_cold_python_in_the_queue_p95_is_not_a_regression(self):
        _, bad = ab.compare(outbox(7.4, 47.7), outbox(10.4, 237.3))          # PR #72, code not touching the queue
        self.assertEqual(bad, [])

    def test_a_slower_queue_still_fails(self):
        _, bad = ab.compare(outbox(7.4, 47.7), outbox(9.0, 360.0))
        self.assertEqual(bad, ["fila de integração p95 (ms)"])
        _, bad = ab.compare(outbox(7.4, 47.7), outbox(40.0, 60.0))            # every delivery slower: the p50 sees it
        self.assertEqual(bad, ["fila de integração p50 (ms)"])


if __name__ == "__main__":
    unittest.main()
