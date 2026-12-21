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
        # With a change of code it is the code's (the same code is the plan's: D10, below).
        self.assertEqual(kinds(sim.compare(night(9, [stmt(rpc=500.0)], sha="bbb"), self.history(rpc=200.0))), ["rows"])
        self.assertEqual(sim.compare(night(9, [stmt(rpc=50.0)], sha="bbb"), self.history(rpc=20.0)), [])  # only 30 rows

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

    def test_l_078_a_program_checker_finding_that_moved_lines_is_not_new(self):
        def lint(target, sev="warning"):
            return {"rule": "lint", "target": target, "severity": sev, "title": target, "category": "performance"}
        hist = [night(d, [], advice=[lint("tax.engine:530:dynamic_sql"), lint("master.core:12:sql_in_loop")])
                for d in range(1, 8)]
        # An edit above it: the same finding on another line, and the target's new format (fingerprint).
        moved = night(9, [], advice=[lint("tax.engine:556:dynamic_sql"), lint("master.core:sql_in_loop:0123456789abcdef")])
        self.assertEqual(sim.compare(moved, hist), [])
        # One more of the same rule in the program is new.
        more = night(9, [], advice=[lint("tax.engine:dynamic_sql:aaaaaaaaaaaaaaaa"),
                                    lint("tax.engine:dynamic_sql:bbbbbbbbbbbbbbbb", "serious")])
        found = sim.compare(more, hist)
        self.assertEqual([(f["kind"], f["severity"]) for f in found], [("advice", "serious")])
        self.assertEqual((found[0]["evidence"]["before"], found[0]["evidence"]["after"]), (1, 2))
        self.assertIn("tax.engine, dynamic_sql (1 a mais", found[0]["title"])
        # Its issue stays open while the program has the rule (the key is the program and the rule).
        self.assertIn(found[0]["fingerprint"], sim.advice_keep(moved, hist + [more]))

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


def explain_log(query, steps, duration=812.5):
    """A database log as the nightly simulation writes it: auto_explain in JSON, one plan after the other, with lines
    of other processes in between."""
    def node(i):
        kind, rel, est, real, loops = steps[i]
        n = {"Node Type": kind, "Plan Rows": est, "Actual Rows": real, "Actual Loops": loops}
        if rel:
            n.update({"Relation Name": rel.split(".")[1], "Schema": rel.split(".")[0], "Filter": "(status = $1)",
                      "Rows Removed by Filter": 99900})
        if i + 1 < len(steps):
            n["Plans"] = [node(i + 1)]
        return n
    # As the server writes it (L-077): every line of the message after the first starts with a tab.
    plan = "\n".join("\t" + x for x in json.dumps({"Query Text": query, "Plan": node(0)}, indent=2).splitlines())
    return (f"2026-12-20 05:00:00.001 UTC [41] LOG:  checkpoint starting: time\n"
            f"2026-12-20 05:00:01.002 UTC [77] LOG:  duration: {duration} ms  plan:\n{plan}\n"
            f"2026-12-20 05:00:01.010 UTC [41] LOG:  checkpoint complete\n")


class TestPlanJump(unittest.TestCase):
    """Spec 083 fase 2, T-083-09 (D10, RF-083-09, CA-083-07): a jump with the same code is classified "plano", with
    the plan auto_explain recorded; the clock alone never says it (CA-083-04)."""
    SQL = "SELECT id FROM sales.sales_order WHERE status = $1"
    BAD = [("Seq Scan", "sales.sales_order", 50000, 100, 1)]          # a generic plan: estimated half the table

    def plans(self, steps=None, query=None):
        return sim.parse_plans(explain_log(query or self.SQL, steps or self.BAD))

    def test_the_log_gives_the_plan_by_the_cores_fingerprint(self):
        found = self.plans()
        h = sim.statement_hash("SELECT id   FROM sales.sales_order\n WHERE status = $1")
        self.assertEqual(list(found), [h])
        rec = found[h][0]
        self.assertEqual(rec["duration_ms"], 812.5)
        self.assertIn("Seq Scan em sales.sales_order — estimou 50000, real 100 × 1, o filtro descartou 99900", rec["plan"])
        self.assertEqual(rec["misestimates"], [{"step": "Seq Scan", "table": "sales.sales_order", "estimated": 50000,
                                                "real": 100, "loops": 1}])

    def test_a_plan_cut_by_another_line_is_skipped_and_the_slowest_are_kept(self):
        cut = explain_log(self.SQL, self.BAD).replace('\t  "Plan"', '2026-12-20 LOG:  other\n\t  "Plan"')
        self.assertEqual(sim.parse_plans(cut), {})
        log = "".join(explain_log(self.SQL, self.BAD, duration=d) for d in (300, 900, 500, 700))
        self.assertEqual([p["duration_ms"] for p in sim.parse_plans(log)[sim.statement_hash(self.SQL)]], [900, 700, 500])

    def test_without_verbose_the_table_has_no_schema(self):
        log = explain_log(self.SQL, self.BAD).replace('"Schema": "sales",', "")
        rec = next(iter(sim.parse_plans(log).values()))[0]
        self.assertIn("Seq Scan em sales_order — estimou 50000", rec["plan"])
        self.assertEqual(rec["misestimates"][0]["table"], "sales_order")

    def test_a_good_estimate_is_no_misestimate(self):
        good = self.plans([("Index Scan", "sales.sales_order", 120, 100, 1)])
        self.assertEqual(next(iter(good.values()))[0]["misestimates"], [])
        small = self.plans([("Seq Scan", "sales.sales_order", 5000, 1, 1)])       # 5 000 rows: below the floor
        self.assertEqual(next(iter(small.values()))[0]["misestimates"], [])

    def nights(self, n=7, **kw):
        h = sim.statement_hash(self.SQL)
        return [dict(night(d, [stmt(h=h, **kw)]), plans={}) for d in range(1, n + 1)], h

    def test_ca_083_07_a_bad_generic_plan_is_classified_plano_with_its_plan(self):
        hist, h = self.nights()
        cur = dict(night(9, [stmt(h=h)]), plans=self.plans())
        found = sim.compare(cur, hist)
        self.assertEqual(kinds(found), ["plan_jump"])
        f = found[0]
        self.assertEqual(f["evidence"]["signal"], "estimate")
        self.assertIn("estimativa errada em sales.sales_order (estimou 50000, leu 100)", f["title"])
        self.assertIn("estimou 50000, real 100", f["evidence"]["plans"][0]["plan"])
        body = sim.perf_body(f, cur, "http://run")
        self.assertIn("**Plano**", body)
        self.assertIn("Plano registrado (auto_explain, 812 ms", body)
        self.assertIn("plano genérico ruim", body)
        # Before the nights recorded plans there is nothing to compare with: no finding on the first night.
        old = [{k: v for k, v in n.items() if k != "plans"} for n in hist]
        self.assertEqual(sim.compare(cur, old), [])

    def test_a_wrong_estimate_the_baseline_had_is_not_new(self):
        hist, h = self.nights()
        hist[2]["plans"] = self.plans()
        self.assertEqual(sim.compare(dict(night(9, [stmt(h=h)]), plans=self.plans()), hist), [])

    def test_rows_jump_with_the_same_code_is_plano(self):
        hist, h = self.nights(rpc=200.0)
        found = sim.compare(dict(night(9, [stmt(h=h, rpc=500.0)]), plans={}), hist)
        self.assertEqual(kinds(found), ["plan_jump"])
        self.assertEqual(found[0]["evidence"]["signal"], "rows")
        self.assertIn("sem mudança de código", found[0]["title"])
        self.assertIn("Nenhuma chamada passou do limite", sim.perf_body(found[0], night(9, []), "u"))

    def test_time_jump_with_the_same_code_needs_a_recorded_plan_and_a_big_jump(self):
        hist, h = self.nights(mean=10.0)
        slow = stmt(h=h, mean=40.0)
        slow["max_ms"] = "900"                                                     # previous night: 30 ms
        rec = self.plans([("Index Scan", "sales.sales_order", 120, 100, 1)])      # a recorded plan, good estimate
        found = sim.compare(dict(night(9, [slow]), plans=rec), hist)
        self.assertEqual(kinds(found), ["plan_jump"])
        self.assertEqual(found[0]["evidence"]["signal"], "time")
        # CA-083-04: without a recorded plan the clock alone opens nothing...
        self.assertEqual(sim.compare(dict(night(9, [slow]), plans={}), hist), [])
        # ...nor with a plan when the slowest call grew less than PLAN_MAX_JUMP times (machine noise).
        slow["max_ms"] = "120"
        self.assertEqual(sim.compare(dict(night(9, [slow]), plans=rec), hist), [])


class TestCarry(unittest.TestCase):
    """L-070 (where else): a worsening that persists stays a finding against the reference measured before it began —
    the rolling median of 7 nights took it in after ~4 nights and the issue closed without a fix."""

    def run_nights(self, values, sha_change_at=8, field="rpc"):
        """Nights 1..7 at 200 rows per call, then `values`; each night compared with the earlier ones and given the
        findings it produced, as the nightly job does with the artifacts."""
        hist = [night(d, [stmt(rpc=200.0)]) for d in range(1, 8)]
        out = []
        for i, v in enumerate(values):
            d = 8 + i
            cur = night(d, [stmt(**{field: v})], sha="bbb" if d >= sha_change_at else "aaa")
            found = sim.compare(cur, hist)
            carried = [f for f in found if f.get("carried") and f.get("absent")]
            cur["findings"] = [f for f in found if f not in carried]
            cur["carried"] = carried
            out.append(cur)
            hist.append(cur)
        return out

    def test_l_070_a_persistent_worsening_stays_a_finding_until_it_is_undone(self):
        nights = self.run_nights([500.0] * 9 + [200.0])
        for n in nights[:-1]:
            self.assertEqual(kinds(n["findings"]), ["rows"], n["at"])
            self.assertEqual(n["findings"][0]["evidence"]["rows_per_call_before"], 200.0)
        self.assertTrue(nights[5]["findings"][0].get("carried"))      # the median took it in: carried, not new
        self.assertEqual(nights[-1]["findings"], [])                  # undone: gone, and its issue closes

    def test_a_night_without_the_statement_keeps_the_issue_open(self):
        hist = [night(d, [stmt(rpc=200.0)]) for d in range(1, 8)]
        first = night(8, [stmt(rpc=500.0)], sha="bbb")
        first["findings"] = sim.compare(first, hist)
        empty = night(9, [], sha="bbb")
        found = sim.compare(empty, hist + [first])
        self.assertEqual([(f["kind"], f["absent"]) for f in found], [("rows", 1)])

    def test_a_plan_change_that_persists_keeps_its_issue(self):
        hist = [night(d, [stmt()]) for d in range(1, 8)]
        first = night(8, [stmt(scans=[("sales.sales_order", 50000)])])
        first["findings"] = sim.compare(first, hist)
        self.assertEqual(kinds(first["findings"]), ["plan"])
        again = sim.compare(night(9, [stmt(scans=[("sales.sales_order", 50000)])]), hist + [first])
        self.assertEqual(kinds(again), ["plan"])
        self.assertEqual(again[0]["evidence"]["plan_before"], [])

    def test_perf_compare_keeps_the_unmeasured_without_a_comment(self):
        import tempfile
        hist = [night(d, [stmt(rpc=200.0)]) for d in range(1, 8)]
        first = night(8, [stmt(rpc=500.0)], sha="bbb")
        with tempfile.TemporaryDirectory() as d:
            for i, n in enumerate(hist + [first]):
                os.makedirs(os.path.join(d, "h", str(i)))
                json.dump(n, open(os.path.join(d, "h", str(i), "perf.json"), "w"))
            json.dump({"findings": sim.compare(first, hist)}, open(os.path.join(d, "h", "7", "perf-findings.json"), "w"))
            json.dump(night(9, [], sha="bbb"), open(os.path.join(d, "cur.json"), "w"))
            sim.perf_compare(os.path.join(d, "cur.json"), os.path.join(d, "h"), os.path.join(d, "out.json"))
            out = json.load(open(os.path.join(d, "out.json")))
        self.assertEqual(out["findings"], [])
        self.assertEqual(len(out["carried"]), 1)
        self.assertIn(out["carried"][0]["fingerprint"], out["keep"])


class TestWiring(unittest.TestCase):
    """D10: the nightly simulation starts the database with auto_explain in JSON and hands its log to "perf"."""

    def test_the_night_records_plans_and_reads_them_back(self):
        root = os.path.join(HERE, "..", "..")
        wf = open(os.path.join(root, ".github", "workflows", "simulation.yml"), encoding="utf-8").read()
        compose = open(os.path.join(root, "docker-compose.yml"), encoding="utf-8").read()
        self.assertIn('ANA_PG_EXPLAIN_MS: "200"', wf)
        self.assertIn("ANA_PG_EXPLAIN_FORMAT: json", wf)
        self.assertIn('ANA_PG_EXPLAIN_VERBOSE: "on"', wf)
        self.assertIn("auto_explain.log_verbose=${ANA_PG_EXPLAIN_VERBOSE:-off}", compose)
        self.assertIn("PG_LOG: db.log", wf)
        self.assertIn("docker compose logs --no-log-prefix db > db.log", wf)
        self.assertIn("auto_explain.log_format=${ANA_PG_EXPLAIN_FORMAT:-text}", compose)
        self.assertIn("auto_explain.log_timing=off", compose)         # D7: no step timed, the measure unchanged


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
