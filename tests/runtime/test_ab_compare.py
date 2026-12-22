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


# L-086: the counted work decides exactly; the measured numbers fail only when a second round confirms them.
def side(work=None, worst=100.0):
    return {"load": {"worst_interactive_p95_ms": worst, "errors": 0, "per_action": {}},
            "work": work if work is not None else {"faturar pedido": cnt(30, 12)}}


def cnt(sql, rows, stable=True, errors=0):
    return {"sql": sql, "rows": rows, "errors": errors, "runs": 3, "stable": stable}


class TestWorkCensus(unittest.TestCase):
    def test_l_086_one_more_statement_is_an_exact_regression(self):
        _, bad, _ = ab.work(side(), side({"faturar pedido": cnt(33, 12)}), accepted={})
        self.assertEqual(bad, ["trabalho: faturar pedido (comandos SQL)"])
        _, bad, _ = ab.work(side(), side({"faturar pedido": cnt(30, 15)}), accepted={})
        self.assertEqual(bad, ["trabalho: faturar pedido (linhas lidas)"])

    def test_l_086_the_same_or_less_work_passes_and_an_accepted_increase_too(self):
        self.assertEqual(ab.work(side(), side(), accepted={})[1], [])
        text, bad, _ = ab.work(side(), side({"faturar pedido": cnt(27, 12)}), accepted={})
        self.assertEqual(bad, [])
        self.assertIn("melhorou", text)
        accepted = {"faturar pedido": {"sql": 33, "rows": 12, "reason": "nota fiscal retida até a autorização"}}
        text, bad, _ = ab.work(side(), side({"faturar pedido": cnt(33, 12)}), accepted=accepted)
        self.assertEqual(bad, [])
        self.assertIn("nota fiscal retida", text)
        # Beyond what was accepted is a regression again.
        self.assertTrue(ab.work(side(), side({"faturar pedido": cnt(34, 12)}), accepted=accepted)[1])
        # Once the base carries it, the acceptance is reported as removable.
        _, _, notes = ab.work(side({"faturar pedido": cnt(33, 12)}), side({"faturar pedido": cnt(33, 12)}),
                              accepted=accepted)
        self.assertTrue(any("pode sair" in n for n in notes), notes)

    def test_l_086_unstable_counts_never_decide_and_new_failures_do(self):
        _, bad, notes = ab.work(side(), side({"faturar pedido": cnt(40, 12, stable=False)}), accepted={})
        self.assertEqual(bad, [])
        self.assertTrue(notes)
        _, bad, _ = ab.work(side(), side({"faturar pedido": cnt(0, 0, errors=3)}), accepted={})
        self.assertEqual(bad, ["trabalho: faturar pedido falhou 3 de 3 vezes"])
        _, bad, _ = ab.work(side(), side({}), accepted={})
        self.assertEqual(bad, ["trabalho: faturar pedido não foi medida"])

    def test_l_086_a_measured_regression_waits_for_confirmation(self):
        # PR #171: "faturar pedido" p95 87 → 225 ms with 33 samples; the rerun gave 135.4 → 135.9.
        _, exact, measured = ab.report(side(worst=125.2), side(worst=225.5), "r1")
        self.assertEqual((exact, measured), ([], ["carga: pior p95 interativo (ms)"]))
        _, _, measured2 = ab.report(side(worst=159.6), side(worst=146.9), "r2")
        self.assertEqual(measured2, [])


class TestFixedSeed(unittest.TestCase):
    def test_l_086_the_same_seed_makes_the_same_choices(self):
        import random
        import sys
        sys.path.insert(0, os.path.join(HERE, "..", "load"))
        import sizing_load as S

        class D:
            words, parties, orders, items, open_orders = ["a", "b", "c"], [1, 2, 3, 4], [10, 11], ["X", "Y"], [10]

        calls = []
        orig, orig_http = S.run, S.http
        # Nothing leaves the process: the programs and the one route of the mix ("tela inicial") are recorded only.
        S.run = lambda t, program, params: (calls.append((program, json_key(params))), (True, {}))[1]
        S.http = lambda method, path, body=None, token=None, timeout=60: (calls.append((method, path)), (200, []))[1]
        try:
            acts = S.actions(D())
            seq = []
            for seed in (86, 86):
                calls.clear()
                rng = random.Random(seed * 1000)
                for _ in range(40):
                    name, _, _, fn = rng.choices(acts, [a[1] for a in acts])[0]
                    fn("t", rng)
                seq.append(list(calls))
        finally:
            S.run, S.http = orig, orig_http
        self.assertEqual(seq[0], seq[1])
        self.assertGreater(len(seq[0]), 20)


def json_key(params):
    import json
    return json.dumps(params, sort_keys=True)


if __name__ == "__main__":
    unittest.main()
