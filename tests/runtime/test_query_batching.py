# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
"""L-071 (queue item 21c6k): the portfolio's forecast reads each table once for all its projects — the number of
queries does not grow with the number of projects (it was ~25 per project, three times: one per scenario).

The programs are loaded straight from priv/programs with a fake `ana` that answers every query with what a small
project would have and counts the queries. Run: python3 -m unittest tests/runtime/test_query_batching.py
"""

import datetime
import json
import os
import sys
import types
import unittest
from decimal import Decimal

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PROGRAMS = os.path.join(ROOT, "priv", "programs")


class FakeAna(types.ModuleType):
    """Counts the queries; answers like a database with the given projects, no tax rules and an empty calendar."""

    class Error(Exception):
        def __init__(self, code, message="", data=None):
            super().__init__(message)
            self.code, self.message, self.data = code, message, data

    def __init__(self):
        super().__init__("ana")
        self.calls, self.projects = [], []
        self.context = types.SimpleNamespace(role="admin", user="admin", execution_id=1)

    def _rows(self, sql, args):
        self.calls.append(sql)
        if "FROM projects.project p WHERE code = ANY" in sql:                     # the tax engine's contracts
            return [{"code": p["code"], "j": json.dumps({"id": p["id"], "code": p["code"],
                                                          "customer_id": p["customer_id"]})}
                    for p in self.projects if p["code"] in args[0]]
        if "FROM base.party p WHERE id = ANY" in sql:
            return [{"id": i, "j": json.dumps({"id": i})} for i in args[0]]
        if "FROM projects.task t" in sql:
            ids = args[0] if isinstance(args[0], list) else [args[0]]
            return [{"id": 100 + i, "project_id": i, "code": "1", "name": "Atividade", "planned_hours": Decimal(40),
                     "billable": True, "active": True, "kind": "activity", "parent_id": None, "seq": 1,
                     "owner_employee_id": None, "profile": "HW", "duration_days": 5, "planned_start": None,
                     "planned_finish": None, "status": "planned", "percent_complete": Decimal(0), "actual_start": None,
                     "actual_finish": None, "deliverable": None, "acceptance_criteria": None, "notes": None,
                     "client_visible": True, "updated_at": None, "owner_name": None} for i in ids]
        if "FROM unnest($1::int[]) AS x(id) CROSS JOIN projects.rate_profile" in sql:
            return [{"project_id": i, "code": "HW", "rate": Decimal(300)} for i in args[0]]
        if "FROM projects.rate_profile r LEFT JOIN projects.employee" in sql:
            return [{"code": "HW", "cost": Decimal(100)}]
        return []

    def sql(self, sql, *args):
        return self._rows(sql, args)

    def sql_one(self, sql, *args):
        rows = self._rows(sql, args)
        if "FROM base.company" in sql:
            return {"j": json.dumps({"id": 1})}
        if "FROM projects.policy" in sql:
            return {"id": 1, "target_margin_pct": Decimal(30), "min_margin_pct": Decimal(15), "overhead_pct": Decimal(0),
                    **{f"{k}_{f}": Decimal(10 if k == "pessimistic" else -10) if f != "delay_weeks" else 0
                       for k in ("optimistic", "pessimistic")
                       for f in ("hours_pct", "cost_pct", "rate_pct", "delay_weeks")}}
        return rows[0] if rows else None

    def sql_value(self, sql, *args):
        self.calls.append(sql)
        return 1 if "tax.state" in sql else 0

    def value(self, name, at=None):
        return None

    def log(self, *a, **k):
        pass


FAKE = FakeAna()


def _load(name):
    mod_name = "ana_lib." + name
    if mod_name in sys.modules:
        return sys.modules[mod_name]
    package = "ana_lib." + name.split(".")[0]
    for pkg in ("ana_lib", package):
        if pkg not in sys.modules:
            p = types.ModuleType(pkg)
            p.__path__ = []
            sys.modules[pkg] = p
    m = types.ModuleType(mod_name)
    m.__dict__["ana"] = FAKE
    with open(os.path.join(PROGRAMS, name + ".py"), encoding="utf-8") as f:
        src = f.read()
    sys.modules[mod_name] = m
    setattr(sys.modules[package], name.split(".")[1], m)
    exec(compile(src, name, "exec"), m.__dict__)
    return m


def _load_isolated():
    """Other tests load the same libraries without this fake: load fresh copies wired to FAKE, then put the
    modules of the other tests back."""
    saved = {k: v for k, v in sys.modules.items() if k == "ana" or k == "ana_lib" or k.startswith("ana_lib.")}
    for k in saved:
        del sys.modules[k]
    sys.modules["ana"] = FAKE
    try:
        for dep in ("util.format", "rules.choice", "tax.formula", "tax.engine", "projects.consulting"):
            _load(dep)
        return _load("projects.finance"), sys.modules["ana_lib.tax.engine"]
    finally:
        for k in [k for k in sys.modules if k == "ana" or k == "ana_lib" or k.startswith("ana_lib.")]:
            del sys.modules[k]
        sys.modules.update(saved)


F, ENGINE = _load_isolated()


def fresh(projects):
    """A new execution: no rules cached by the engine yet, no queries counted."""
    ENGINE._CACHE.update(version=None, data=None)
    FAKE.projects, FAKE.calls = projects, []


def project(i):
    return {"id": i, "code": f"P{i}", "name": "Projeto", "customer_id": 1000 + i, "manager": "admin",
            "billing": "hourly", "status": "active", "start_date": datetime.date(2026, 12, 7), "due_date": None,
            "budget_hours": None, "budget_amount": None, "service_tax_rate": None, "service_tax_withheld": False,
            "description": None, "created_at": None, "cost_center": None}


def portfolio_queries(n):
    """The queries of the portfolio's forecast for n projects (projects.portfolio: inputs once, scenarios each)."""
    ps = [project(i) for i in range(1, n + 1)]
    fresh(ps)
    bundle = F.inputs(ps)
    results = [{k: r for k, _, _, r in F.scenarios(p, bundle=bundle)} for p in ps]
    for res in results:
        assert set(res) == {"base", "optimistic", "pessimistic"}, res.keys()
    return len(FAKE.calls)


class TestPortfolioQueries(unittest.TestCase):
    def test_l_071_the_forecast_queries_do_not_grow_with_the_projects(self):
        few, many = portfolio_queries(2), portfolio_queries(12)
        self.assertEqual(few, many, f"{few} consultas com 2 projetos, {many} com 12")
        self.assertLess(many, 30)

    def test_one_project_reads_once_for_all_its_scenarios(self):
        p = project(1)
        fresh([p])
        F.scenarios(p)
        once = len(FAKE.calls)
        p = project(1)                               # a new row: its tax share is computed again
        fresh([p])
        F.scenarios(p, extra={"rate_pct": 10, "hours_pct": 0, "cost_pct": 0, "delay_weeks": 0})
        self.assertEqual(len(FAKE.calls), once, "a simulated scenario reads nothing more")
        self.assertLess(once, 30)

    def test_the_bundle_gives_the_same_projection_as_one_project_alone(self):
        ps = [project(1), project(2)]
        FAKE.projects = ps
        bundle = F.inputs([dict(p) for p in ps])
        alone = F.projection(dict(ps[1]))
        together = F.projection(dict(ps[1]), bundle=bundle)
        for k in ("revenue", "cost", "profit", "hours", "taxes"):
            self.assertEqual(alone[k], together[k], k)


class TestCleanPrograms(unittest.TestCase):
    """21c6k and 21c6l: the programs the night's watch flagged stay without a warning of the program checker (an
    accepted finding needs its `ana:lint-ok` right above the call, with the reason)."""
    PROGRAMS = ("base.find", "base.save_party", "master.import", "projects.access", "projects.consulting",
                "projects.finance", "projects.portfolio", "tax.engine")

    def test_no_warning_left(self):
        import ast
        sys.path.insert(0, os.path.join(ROOT, "priv", "python"))
        import ana_runtime
        for name in self.PROGRAMS:
            with open(os.path.join(PROGRAMS, name + ".py"), encoding="utf-8") as f:
                src = f.read()
            found = [(x["line"], x["rule"]) for x in ana_runtime.lint_program(ast.parse(src), src)
                     if x.get("severity") in ("warning", "serious", "critical")]
            self.assertEqual(found, [], name)

    def test_issue_160_the_indicator_sum_is_fixed_text_with_the_side_as_a_parameter(self):
        seen = []
        real = FAKE.sql_value
        FAKE.sql_value = lambda sql, *args: seen.append((sql, args)) or Decimal("100")
        try:
            for side, sign in (("credit", 1), ("debit", -1)):
                data = types.SimpleNamespace(indicators={"x": {"kind": "account_sum", "definition": {
                    "account_prefixes": ["4.1"], "side": side, "months": 12}}})
                self.assertEqual(ENGINE.indicator_value(data, "x", datetime.date(2026, 12, 21)), Decimal("100"))
                sql, args = seen[-1]
                self.assertIn("sum((l.credit - l.debit) * $5::int)", sql)
                self.assertEqual(args[0], ["4.1%"])
                self.assertEqual(args[-1], sign, side)
        finally:
            FAKE.sql_value = real

    def test_save_party_names_only_its_own_columns(self):
        with open(os.path.join(PROGRAMS, "base.save_party.py"), encoding="utf-8") as f:
            src = f.read()
        self.assertIn("if not set(cols) <= COLUMNS:", src)


if __name__ == "__main__":
    unittest.main()
