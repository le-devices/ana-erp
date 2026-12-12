# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Spec 067 (D14, item 21c6f): the bigger night — its coverage against the catalog of routines and the gate that lets
only one scheduled night run per date in Brasília. No core, no GitHub: the report is written here, gh is faked."""
import contextlib
import importlib.util
import io
import json
import os
import re
import tempfile
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..", "..")
_spec = importlib.util.spec_from_file_location("simulation", os.path.join(ROOT, ".github", "simulation.py"))
sim = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sim)

CATALOG = [{"name": "sales.create_order", "in_menu": True, "writes": True},
           {"name": "sales.order_report", "in_menu": True, "writes": False},
           {"name": "finance.post_receipt", "in_menu": False, "writes": True},
           {"name": "base.lookup_party", "in_menu": False, "writes": False}]


def report(tmp, programs, start="2026-12-11T05:20:00Z", end="2026-12-11T05:38:30Z"):
    path = os.path.join(tmp, "report.json")
    json.dump({"status": "done", "started_at": start, "finished_at": end,
               "stats": {"scenarios": 400, "programs": programs}}, open(path, "w"))
    return path


class TestCoverage(unittest.TestCase):
    def test_d14_target_is_menu_or_writing(self):
        with tempfile.TemporaryDirectory() as tmp:
            c = sim.coverage_of(CATALOG, report(tmp, ["sales.create_order", "base.lookup_party"]))
        self.assertEqual((c["target"]["total"], c["target"]["covered"]), (3, ["sales.create_order"]))
        self.assertEqual((c["menu"]["total"], c["writes"]["total"]), (2, 2))
        self.assertEqual(c["ran"], ["base.lookup_party", "sales.create_order"])
        self.assertEqual(c["seconds"], 1110)

    def test_without_report_nothing_is_claimed(self):
        self.assertIsNone(sim.coverage_of(CATALOG, "/nonexistent/report.json"))

    def summary(self, tmp, cur, prev=None):
        cur_file = os.path.join(tmp, "perf.json")
        json.dump({"coverage": cur}, open(cur_file, "w"))
        hist = os.path.join(tmp, "history")
        if prev:
            os.makedirs(os.path.join(hist, "1"))
            json.dump({"coverage": prev}, open(os.path.join(hist, "1", "perf.json"), "w"))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            sim.coverage(cur_file, hist)
        return out.getvalue()

    def test_summary_shows_coverage_duration_and_what_changed(self):
        with tempfile.TemporaryDirectory() as tmp:
            before = sim.coverage_of(CATALOG, report(tmp, ["sales.create_order", "sales.order_report"]))
            now = sim.coverage_of(CATALOG, report(tmp, ["sales.create_order", "finance.post_receipt"]))
            text = self.summary(tmp, now, before)
        self.assertIn("| do menu ou que gravam (meta: 100 %) | 2 | 3 | 66.7 % | 66.7 % |", text)
        self.assertIn("18.5 min (meta da noite: até 45 min)", text)
        self.assertIn("Novas na cobertura (1): `finance.post_receipt`", text)
        self.assertIn("**Saíram da cobertura** (1): `sales.order_report`", text)

    def test_d14_a_night_below_the_previous_one_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            before = sim.coverage_of(CATALOG, report(tmp, ["sales.create_order", "sales.order_report"]))
            now = sim.coverage_of(CATALOG, report(tmp, ["sales.create_order"]))
            with self.assertRaises(SystemExit) as stop:
                self.summary(tmp, now, before)
        self.assertEqual(stop.exception.code, 1)

    def test_t_067_09_summary_counts_routines_in_a_scenario_or_with_a_reason(self):
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(sim, "scenario_routines", return_value={"sales.create_order"}), \
                mock.patch.object(sim, "exception_routines", return_value={"finance.post_receipt": "T-067-10"}):
            text = self.summary(tmp, sim.coverage_of(CATALOG, report(tmp, ["sales.create_order"])))
        self.assertIn("Conferidas (num cenário ou numa exceção com motivo): 2 de 3; só exceção: 1.", text)

    def test_first_night_has_no_comparison(self):
        with tempfile.TemporaryDirectory() as tmp:
            text = self.summary(tmp, sim.coverage_of(CATALOG, report(tmp, ["sales.create_order"])))
        self.assertIn("| 1 | 3 | 33.3 % | — |", text)
        self.assertNotIn("Saíram", text)


class TestGate(unittest.TestCase):
    NOW = 1796986800        # 2026-12-11 11:00 UTC = 08:00 in Brasília

    def decide(self, runs, me=500, event="schedule"):
        out = io.StringIO()
        env = {"EVENT": event, "GITHUB_RUN_ID": str(me), "REPO": "o/r"}
        with mock.patch.dict(os.environ, env), mock.patch.object(sim, "gh", return_value=json.dumps(runs)), \
                mock.patch.object(sim.time, "time", return_value=self.NOW), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(io.StringIO()):
            sim.gate()
        return out.getvalue().strip()

    def run_(self, rid, created, status="completed", conclusion="success"):
        return {"databaseId": rid, "createdAt": created, "status": status, "conclusion": conclusion}

    def test_manual_run_always_runs(self):
        self.assertEqual(self.decide([self.run_(400, "2026-12-11T05:20:00Z")], event="workflow_dispatch"), "run=true")

    def test_backup_stands_down_when_the_night_ran(self):
        self.assertEqual(self.decide([self.run_(500, "2026-12-11T10:47:00Z", "in_progress", None),
                                      self.run_(400, "2026-12-11T05:20:00Z")]), "run=false")

    def test_backup_stands_down_while_the_night_is_running_or_found_something(self):
        self.assertEqual(self.decide([self.run_(400, "2026-12-11T05:20:00Z", "in_progress", None)]), "run=false")
        self.assertEqual(self.decide([self.run_(400, "2026-12-11T05:20:00Z", conclusion="failure")]), "run=false")

    def test_backup_runs_when_the_main_trigger_was_dropped_or_cancelled(self):
        self.assertEqual(self.decide([self.run_(400, "2026-12-10T05:20:00Z")]), "run=true")         # yesterday only
        self.assertEqual(self.decide([self.run_(400, "2026-12-11T05:20:00Z", conclusion="cancelled")]), "run=true")

    def test_date_is_brasilia(self):
        # 02:30 UTC on the 11th is still the 10th in Brasília: yesterday's night, not today's.
        self.assertEqual(self.decide([self.run_(400, "2026-12-11T02:30:00Z")]), "run=true")

    def test_a_later_trigger_never_stops_the_earlier(self):
        self.assertEqual(self.decide([self.run_(600, "2026-12-11T10:47:00Z", "queued", None)], me=500), "run=true")


class TestExceptionsFile(unittest.TestCase):
    """T-067-09 (RF-067-10): the file itself, without the core — the exact catalog is checked by the integration
    suite (TestSimulationCoverage)."""

    def test_every_exception_is_a_routine_with_a_reason_and_no_scenario(self):
        exceptions = sim.exception_routines()
        self.assertGreater(len(exceptions), 0)
        programs = {f[:-3] for f in os.listdir(os.path.join(ROOT, "priv", "programs")) if f.endswith(".py")}
        self.assertEqual(sorted(set(exceptions) - programs), [], "exceção de rotina que não existe")
        self.assertEqual([n for n, why in exceptions.items() if not str(why).strip()], [], "exceção sem motivo")
        self.assertEqual(sorted(set(exceptions) & sim.scenario_routines()), [], "já tem cenário: tire do arquivo")

    def test_planned_reasons_point_to_an_open_task(self):
        tasks = open(os.path.join(ROOT, "specs", "067-usage-simulation", "tasks.md"), encoding="utf-8").read()
        for why in set(sim.exception_routines().values()):
            for task in re.findall(r"T-067-\d+", why):
                self.assertIn(f"- [ ] {task} ", tasks, f"{why}: a tarefa {task} não está aberta em tasks.md")


class TestWorkflow(unittest.TestCase):
    def test_d14_volume_schedule_and_coverage_in_the_night(self):
        wf = open(os.path.join(ROOT, ".github", "workflows", "simulation.yml"), encoding="utf-8").read()
        self.assertIn("DAYS: ${{ github.event.inputs.days || '10' }}", wf)
        self.assertIn("PER_DAY: ${{ github.event.inputs.per_day || '40' }}", wf)
        crons = [line.split('"')[1] for line in wf.splitlines() if "- cron:" in line]
        self.assertEqual(len(crons), 2, "disparo principal e de reserva")
        self.assertTrue(all(c.split()[0] not in ("0", "00") for c in crons), "fora da hora cheia")
        self.assertIn("if: needs.gate.outputs.run == 'true'", wf)
        self.assertIn("simulation.py coverage", wf)


if __name__ == "__main__":
    unittest.main()
