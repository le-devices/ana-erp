# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Spec 083 (T-083-03, T-083-04): the comparison of the nightly performance watch, with no core and no GitHub —
the nights are built here; the issues go to a fake gh."""
import importlib.util
import json
import os
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
_spec = importlib.util.spec_from_file_location("simulation", os.path.join(HERE, "..", "..", ".github", "simulation.py"))
sim = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sim)


def stmt(h="a1", calls=100, mean=2.0, rpc=1.0, programs=("sales.create_order",), scans=()):
    return {"hash": h, "sql": f"SELECT … {h}", "calls": calls, "total_ms": str(calls * mean), "mean_ms": str(mean),
            "max_ms": str(mean * 3), "rows": int(calls * rpc), "rows_per_call": str(rpc), "programs": list(programs),
            "seq_scans": [{"table": t, "table_rows": n} for t, n in scans]}


def night(day, statements, sha="aaa", version="0.1.0", runs=100, advice=()):
    return {"at": f"2026-12-{day:02d}T05:00:00Z", "sha": sha, "version": version, "statements": statements,
            "executions": [{"program": "sales.create_order", "runs": runs, "failed": 0}], "advice": list(advice)}


def kinds(found):
    return sorted(f["kind"] for f in found)


class TestCompare(unittest.TestCase):
    def history(self, n=7, **kw):
        return [night(d, [stmt(**kw)]) for d in range(1, n + 1)]

    def test_first_night_compares_nothing(self):
        self.assertEqual(sim.compare(night(9, [stmt(scans=[("sales.sales_order", 50000)])]), []), [])

    def test_ca_083_02_plan_change_found_with_before_and_after(self):
        cur = night(9, [stmt(scans=[("sales.sales_order", 50000)])])
        found = sim.compare(cur, self.history())
        self.assertEqual(kinds(found), ["plan"])
        ev = found[0]["evidence"]
        self.assertEqual(ev["plan_before"], [])
        self.assertEqual(ev["plan_after"][0]["table"], "sales.sales_order")
        self.assertIn("sales.create_order", ev["programs"])
        # Undone, the finding is gone (and the nightly job closes its issue).
        self.assertEqual(sim.compare(night(10, [stmt()]), self.history() + [cur]), [])

    def test_scan_of_a_small_table_is_not_a_plan_change(self):
        self.assertEqual(sim.compare(night(9, [stmt(scans=[("base.uom", 12)])]), self.history()), [])

    def test_rows_per_call_rise(self):
        self.assertEqual(kinds(sim.compare(night(9, [stmt(rpc=500.0)]), self.history(rpc=200.0))), ["rows"])
        self.assertEqual(sim.compare(night(9, [stmt(rpc=50.0)]), self.history(rpc=20.0)), [])     # +150 %, only 30 rows

    def test_calls_per_execution_rise_is_n_plus_one(self):
        found = sim.compare(night(9, [stmt(calls=2000)]), self.history(calls=100))
        self.assertEqual(kinds(found), ["calls"])
        self.assertEqual(found[0]["evidence"]["calls_per_run_after"], 20.0)

    def test_ca_083_04_two_nights_without_code_change_open_nothing_for_time(self):
        hist = self.history() + [night(8, [stmt(mean=20.0)])]
        hist[:-1] = [night(d, [stmt(mean=10.0)]) for d in range(1, 8)]
        self.assertEqual(sim.compare(night(9, [stmt(mean=20.0)]), hist), [])
        # The same two nights after a change of code do.
        hist = [night(d, [stmt(mean=10.0)]) for d in range(1, 8)] + [night(8, [stmt(mean=20.0)], sha="bbb")]
        self.assertEqual(kinds(sim.compare(night(9, [stmt(mean=20.0)], sha="bbb"), hist)), ["time"])

    def test_one_slow_night_is_not_a_time_finding(self):
        hist = [night(d, [stmt(mean=10.0)]) for d in range(1, 9)]
        self.assertEqual(sim.compare(night(9, [stmt(mean=20.0)], sha="bbb"), hist), [])

    def test_new_advice_of_medium_severity_or_more(self):
        a = {"rule": "fk_without_index", "target": "finance.receipt.party_id", "severity": "warning", "title": "Índice"}
        info = {"rule": "growth", "target": "x", "severity": "info", "title": "Cresce"}
        found = sim.compare(night(9, [], advice=[a, info]), [night(8, [])])
        self.assertEqual(kinds(found), ["advice"])
        self.assertEqual(sim.compare(night(10, [], advice=[a]), [night(9, [], advice=[a])]), [])

    def test_l_070_an_advice_absent_one_night_is_not_new_again(self):
        """19/12/2026: the same N+1 advice opened issues on 12/12, 16/12 and 19/12 and closed them the next day — an
        advice shows up only on the nights whose drawn scenarios run its program."""
        a = {"rule": "n_plus_one", "target": "tax.engine:c6ae", "severity": "warning", "title": "N+1",
             "category": "performance"}
        hist = [night(10, [], advice=[a]), night(11, [], advice=[a]), night(12, []), night(13, [])]
        self.assertEqual(sim.compare(night(14, [], advice=[a]), hist), [])
        old = [night(d, []) for d in range(1, 9)]
        self.assertEqual(kinds(sim.compare(night(9, [], advice=[a]), [night(0, [], advice=[a])] + old)), ["advice"],
                         "gone for more than the baseline's 7 nights: new again")

    def test_l_070_advice_issues_stay_open_while_the_advice_is_recent(self):
        a = {"rule": "n_plus_one", "target": "tax.engine:c6ae", "severity": "warning", "title": "N+1"}
        fp = sim.fingerprint("advice", "n_plus_one:tax.engine:c6ae")
        self.assertEqual(sim.advice_keep(night(9, [], advice=[a]), []), [fp])               # there tonight
        hist = [night(3, [], advice=[a])] + [night(d, []) for d in range(4, 9)]
        self.assertEqual(sim.advice_keep(night(9, []), hist), [fp])                         # 6 nights ago
        hist = [night(2, [], advice=[a])] + [night(d, []) for d in range(3, 9)]
        self.assertEqual(sim.advice_keep(night(9, []), hist), [], "7 nights without it: the issue may close")

    def test_l_044_checks_of_security_and_data_quality_are_not_performance(self):
        """The daily checks share the advice table (spec 033); the long nights trigger them — no performance issue."""
        checks = [{"rule": "example_secret", "target": "master_key", "severity": "critical", "title": "Chave de exemplo",
                   "category": "security"},
                  {"rule": "master_quality", "target": "party:Sem e-mail", "severity": "warning", "title": "Sem e-mail",
                   "category": "integrity"}]
        plan = {"rule": "missing_index", "target": "sales.sales_order", "severity": "warning", "title": "Índice",
                "category": "performance"}
        found = sim.compare(night(9, [], advice=checks + [plan]), [night(8, [])])
        self.assertEqual([f["title"] for f in found], ["Dica nova: Índice"])

    def test_previous_version_night_is_part_of_the_baseline(self):
        old = night(1, [stmt(rpc=200.0)], version="0.0.9")
        recent = [night(d, [stmt(rpc=200.0)]) for d in range(10, 18)]
        cur = night(20, [stmt(rpc=200.0)])
        self.assertEqual(sim.compare(cur, [old] + recent), [])
        fp = {f["fingerprint"] for f in sim.compare(night(20, [stmt(rpc=900.0)]), [old] + recent)}
        self.assertEqual(len(fp), 1)


class TestIssues(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.open = []
        self.real_gh = sim.gh

        def fake(*args, input_text=None):
            self.calls.append(args)
            if args[:2] == ("issue", "list"):
                return json.dumps(self.open)
            return ""
        sim.gh = fake
        os.environ["REPO"] = "exemplo/ana"

    def tearDown(self):
        sim.gh = self.real_gh

    def test_rf_083_04_opens_new_notes_seen_and_closes_gone(self):
        self.open = [{"number": 7, "title": "[desempenho] velho (0123456789abcdef)"},
                     {"number": 8, "title": "[desempenho] ainda (fedcba9876543210)"}]
        items = [{"fingerprint": "fedcba9876543210", "title": "ainda", "body": "b"},
                 {"fingerprint": "aaaaaaaaaaaaaaaa", "title": "novo", "body": "b"}]
        created = sim.sync_issues("desempenho", "d", "desempenho", items, True, "http://run")
        self.assertEqual(created, 1)
        verbs = [(c[0], c[1], c[2] if len(c) > 2 else None) for c in self.calls]
        self.assertIn(("issue", "comment", "8"), verbs)
        self.assertIn(("issue", "close", "7"), verbs)
        opened = [c for c in self.calls if c[:2] == ("issue", "create")]
        self.assertIn("[desempenho] novo (aaaaaaaaaaaaaaaa)", opened[0])

    def test_l_070_kept_issues_stay_open_and_a_finding_that_returns_reopens_its_issue(self):
        self.open = [{"number": 7, "title": "[desempenho] dica (0123456789abcdef)", "state": "OPEN"},
                     {"number": 5, "title": "[desempenho] voltou (aaaaaaaaaaaaaaaa)", "state": "CLOSED",
                      "stateReason": "COMPLETED"},
                     {"number": 4, "title": "[desempenho] dispensada (bbbbbbbbbbbbbbbb)", "state": "CLOSED",
                      "stateReason": "NOT_PLANNED"}]
        items = [{"fingerprint": "aaaaaaaaaaaaaaaa", "title": "voltou", "body": "b"},
                 {"fingerprint": "bbbbbbbbbbbbbbbb", "title": "dispensada", "body": "b"}]
        created = sim.sync_issues("desempenho", "d", "desempenho", items, True, "http://run", keep=["0123456789abcdef"])
        self.assertEqual(created, 0)
        verbs = [c[:3] for c in self.calls]
        self.assertIn(("issue", "reopen", "5"), verbs)
        self.assertNotIn(("issue", "close", "7"), verbs)
        self.assertFalse([c for c in self.calls if c[:2] == ("issue", "create")], "a person dismissed it: stays closed")
        self.assertIn("--state", self.calls[1])
        self.assertEqual(self.calls[1][self.calls[1].index("--state") + 1], "all")

    def test_without_earlier_nights_nothing_is_closed(self):
        self.open = [{"number": 7, "title": "[desempenho] velho (0123456789abcdef)"}]
        sim.sync_issues("desempenho", "d", "desempenho", [], False, "http://run")
        self.assertFalse([c for c in self.calls if c[:2] == ("issue", "close")])

    def test_summary_and_issue_body_carry_the_evidence(self):
        import contextlib
        import io
        import tempfile
        cur = night(9, [stmt(scans=[("sales.sales_order", 50000)])])
        cur.update(collect_seconds=4.2, budget={"operations": {"create_order": {
            "label": "Criar pedido", "program": "sales.create_order", "max_ms": 600}}})
        found = sim.compare(cur, [night(d, [stmt()]) for d in range(1, 8)])
        with tempfile.TemporaryDirectory() as d:
            cf, ff = os.path.join(d, "perf.json"), os.path.join(d, "findings.json")
            json.dump(cur, open(cf, "w"))
            json.dump({"nights": 7, "findings": found}, open(ff, "w"))
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                sim.perf_issues(ff, cf)
        text = out.getvalue()
        self.assertIn("Plano trocado", text)
        self.assertIn("| Criar pedido | `sales.create_order` | 100 |", text)
        body = [c for c in self.calls if c[:2] == ("issue", "create")]
        self.assertEqual(len(body), 1)


if __name__ == "__main__":
    unittest.main()
