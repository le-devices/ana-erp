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



class TestWeek(unittest.TestCase):
    """T-067-13 (D11, RF-067-12, CA-067-09): the weekly run with the simulated clock — the workflow, its gate, its
    issues apart from the night's, the clock only in that stack and the closing of the month at the end."""
    NOW = 1797508800        # 2026-12-17 12:00 UTC: a Thursday in Brasília (ISO week 2026-W51)

    def workflow(self):
        return open(os.path.join(ROOT, ".github", "workflows", "simulation-week.yml"), encoding="utf-8").read()

    def test_d11_35_calendar_days_with_the_clock_on_sunday_off_the_hour(self):
        wf = self.workflow()
        self.assertIn("DAYS: ${{ github.event.inputs.days || '35' }}", wf)
        self.assertIn('CLOCK: "1"', wf)
        self.assertIn("-f docker-compose.yml -f docker/sim-clock.yml up", wf)
        crons = [line.split('"')[1] for line in wf.splitlines() if "- cron:" in line]
        self.assertEqual(len(crons), 2, "disparo principal e de reserva")
        self.assertTrue(all(c.split()[0] not in ("0", "00") and c.split()[4] == "0" for c in crons), "domingo, fora da hora cheia")
        self.assertIn("PERIOD: week", wf)
        self.assertIn("WORKFLOW: simulation-week.yml", wf)
        self.assertIn("SIM_LABEL: uso-simulado-semana", wf)
        self.assertIn('SIM_GOAL_MIN: "180"', wf)

    def test_the_night_never_has_the_clock(self):
        night = open(os.path.join(ROOT, ".github", "workflows", "simulation.yml"), encoding="utf-8").read()
        self.assertNotIn("sim-clock", night)
        self.assertNotIn("CLOCK", night)

    def test_the_clock_keeps_monotonic_time_true_and_reaches_only_the_stack(self):
        text = open(os.path.join(ROOT, "docker", "sim-clock.yml"), encoding="utf-8").read()
        self.assertIn('FAKETIME_DONT_FAKE_MONOTONIC: "1"', text)          # timers and timeouts stay true
        self.assertIn('ERL_FLAGS: "+C multi_time_warp"', text)            # the runtime follows the system clock
        # L-064: nothing shared between processes — the database drops from root to postgres and cannot open root's semaphore.
        self.assertIn('FAKETIME_DISABLE_SHM: "1"', text)
        self.assertNotIn("FAKETIME_DONT_RESET", text)
        self.assertIn("user: postgres", text)                              # the database never drops from root
        self.assertEqual(text.count("ANA_SIM_CLOCK_FILE"), 1)              # only the core moves the clock
        compose = open(os.path.join(ROOT, "docker-compose.yml"), encoding="utf-8").read()
        self.assertNotIn("faketime", compose.lower())
        erl = open(os.path.join(ROOT, "src", "ana_sim_clock.erl"), encoding="utf-8").read()
        self.assertIn('ana_instance:role() =/= <<"production">>', erl)

    def decide(self, runs, me=500):
        out = io.StringIO()
        env = {"EVENT": "schedule", "GITHUB_RUN_ID": str(me), "REPO": "o/r", "PERIOD": "week", "WORKFLOW": "simulation-week.yml"}
        with mock.patch.dict(os.environ, env), mock.patch.object(sim, "gh", return_value=json.dumps(runs)) as gh, \
                mock.patch.object(sim.time, "time", return_value=self.NOW), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(io.StringIO()):
            sim.gate()
        self.assertIn("simulation-week.yml", gh.call_args[0])
        return out.getvalue().strip()

    def test_one_weekly_run_per_week_in_brasilia(self):
        run_ = lambda rid, created: {"databaseId": rid, "createdAt": created, "status": "completed", "conclusion": "success"}  # noqa: E731
        self.assertEqual(self.decide([run_(400, "2026-12-14T10:23:00Z")]), "run=false")      # Monday of the same week
        self.assertEqual(self.decide([run_(400, "2026-12-14T02:23:00Z")]), "run=true")       # still Sunday the 13th in Brasília
        self.assertEqual(self.decide([run_(400, "2026-12-06T10:23:00Z")]), "run=true")       # last week

    def test_the_weeks_findings_have_their_own_label(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "report.json")
            json.dump({"status": "done", "id": 1, "seed": 2, "started_at": "2026-12-13T07:30:00Z",
                       "finished_at": "2026-12-13T10:45:00Z", "findings": []}, open(path, "w"))
            env = {"SIM_LABEL": "uso-simulado-semana", "SIM_PREFIX": "uso simulado — semana", "SIM_GOAL_MIN": "180"}
            out = io.StringIO()
            with mock.patch.dict(os.environ, env), mock.patch.object(sim, "sync_issues", return_value=0) as sync, \
                    contextlib.redirect_stdout(out):
                sim.issues(path)
        self.assertEqual((sync.call_args[0][0], sync.call_args[0][2]), ("uso-simulado-semana", "uso simulado — semana"))
        self.assertIn("Duração: 195.0 min (meta: até 180 min) — **acima da meta**", out.getvalue())

    def test_the_run_asks_for_the_clock_and_logs_in_again_when_the_session_expires(self):
        answers = iter([(200, {"token": "a"}), (200, {"id": 7, "seed": 1}), (401, {}), (200, {"token": "b"}),
                        (200, {"status": "done", "findings": []})])
        calls = []

        def http(method, path, body=None, token=None):
            calls.append((method, path, body, token))
            return next(answers)
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"CLOCK": "1", "DAYS": "35"}), \
                mock.patch.object(sim, "http", side_effect=http), mock.patch.object(sim.time, "sleep"), \
                contextlib.redirect_stdout(io.StringIO()):
            sim.run(os.path.join(tmp, "r.json"))
        self.assertEqual(calls[1][2]["clock"], True)
        self.assertEqual(calls[1][2]["days"], 35)
        self.assertEqual(calls[-1][3], "b")                               # polled again with the new session


class TestClosingScenario(unittest.TestCase):
    """CA-067-09: the closing at the end of the weekly run, built without the core (a fake `ana`)."""

    def plan(self, clock, closed=None, mistakes=()):
        class Ana:
            class Error(Exception):
                pass

            def sql_value(self, q, *a):
                return closed if "closed_until" in q else None
        src = open(os.path.join(ROOT, "priv", "programs", "simulation.scenario.py"), encoding="utf-8").read()
        mod = {"ana": Ana(), "__name__": "scenario"}
        exec(compile(src, "simulation.scenario", "exec"), mod)
        state = {"seed": 1, "scenario": "fechamento", "clock": clock, "mistakes": list(mistakes), "setup": {"tag": "9"}}
        steps = []
        for item in mod["BUILDERS"]["fechamento"](state, {}, mod["rng"](state)):
            step = item() if callable(item) else item
            steps.append(step and (step["persona"], step["program"], step["params"], step.get("mistake", False)))
        return steps, mod["datetime"].date.today().replace(day=1) - mod["datetime"].timedelta(days=1)

    def test_without_the_clock_nothing_is_closed(self):
        self.assertEqual(self.plan(clock=False)[0], [])

    def test_ca_067_09_the_month_is_closed_and_a_late_posting_is_a_mistake(self):
        steps, last = self.plan(clock=True)
        self.assertEqual([s[:2] for s in steps], [("admin", "finance.reconcile_all"), ("admin", "finance.reconciliations"),
                                                  ("admin", "finance.close_period"), ("contador", "finance.post_entry"),
                                                  ("admin", "finance.close_period")])
        self.assertEqual(steps[2][2], {"action": "close"})                 # the previous month, by the routine's default
        self.assertEqual((steps[3][2]["entry_date"], steps[3][3]), (last.isoformat(), True))

    def test_already_closed_and_mistake_done_are_skipped(self):
        steps, last = self.plan(clock=True, closed=None, mistakes=[3])
        self.assertIsNone(steps[3])                                        # the mistake was refused once: the run goes on
        import datetime
        steps, _ = self.plan(clock=True, closed=datetime.date(2999, 1, 1))
        self.assertIsNone(steps[2])

if __name__ == "__main__":
    unittest.main()
