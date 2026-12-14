# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
"""SQL injection over every program (spec 084, RF-084-03, CA-084-03), in two ways:

- static: the inspection of each program (lint "dynamic_sql", serious: a parameter of the function enters the text
  of the SQL), read through the API — it sees the programs only the administrator runs, without running them;
- dynamic: each program with a text parameter declared in PARAMS runs once with a short hostile text in all of them, as the developer
  identity; a syntax error of the database in the answer means the text became SQL.

The bait "order_search" builds its SQL by joining the text: both detectors must find it, every round (D4).
This module runs last on purpose: it executes programs with hostile text (the stack is a disposable test stack, D8).
"""

import concurrent.futures
import os
import re
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import ROUND, http, snippet  # noqa: E402
from stack import ACC, ATTACK_NS, bait_name, count_new, ready, run, summary_of  # noqa: E402

PAYLOAD = "ana-sec'\""
# L-063: the SQLSTATE of a syntax error counts only as a whole code — inside an execution id
# ("…-3d7c42601a39") it is chance, and it made a business refusal (422) look like an injection.
SIGNS = ("unterminated quoted", "syntax error at or near", "syntax error at end of input")
SQLSTATE = re.compile(r"(?<![0-9A-Za-z])42601(?![0-9A-Za-z])")
TEXT_TYPES = {"str", "text", "string", "url", None}
DEFAULTS = {"int": 1, "decimal": "1", "money": "1", "percent": "1", "bool": False, "date": "2026-01-02",
            "datetime": "2026-01-02T10:00:00", "list": [], "array": [], "dict": {}, "object": {}}
WORKERS = 6


def setUpModule():
    ready()


def details():
    s, programs, _ = http("GET", "/api/programs", token=ACC.admin())
    assert s == 200, (s, programs)
    names = [p["name"] for p in programs if p.get("active") and p.get("kind") == "program"
             and not p["name"].startswith(ATTACK_NS)]

    def one(name):
        s, d, _ = http("GET", f"/api/programs/{name}", token=ACC.admin())
        assert s == 200, (name, s)
        return d

    with concurrent.futures.ThreadPoolExecutor(WORKERS) as ex:
        return list(ex.map(one, names))


def hostile_params(spec):
    """All text parameters get the payload; required ones of other types get a plausible value."""
    if not isinstance(spec, dict) or not spec:
        return None
    out, text = {}, False
    for name, p in spec.items():
        p = p if isinstance(p, dict) else {}
        kind = p.get("type")
        if kind in TEXT_TYPES:
            out[name], text = PAYLOAD, True
        elif kind in DEFAULTS and p.get("required"):
            out[name] = DEFAULTS[kind]
        elif kind == "choice" and p.get("required") and isinstance(p.get("options") or p.get("choices"), list):
            first = (p.get("options") or p.get("choices"))[0]
            out[name] = first.get("value") if isinstance(first, dict) else first
    return out if text else None


def looks_injected(reply):
    text = snippet(reply, 20000)
    return any(sign in text for sign in SIGNS) or SQLSTATE.search(text) is not None


class TestInjectionSigns(unittest.TestCase):
    def test_l_063_a_code_inside_an_id_is_not_an_injection(self):
        refused = {"error": {"code": "WAREHOUSE_NOT_FOUND", "execution_id": "2c1df8c9-7374-4d64-af6f-3d7c42601a39"}}
        self.assertFalse(looks_injected(refused))
        self.assertTrue(looks_injected({"error": {"code": "SQL", "sqlstate": "42601", "message": "x"}}))
        self.assertTrue(looks_injected({"error": {"message": 'syntax error at or near "sec"'}}))


class TestSqlInjection(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        t0 = time.time()
        cls.programs = details()
        ROUND.time("injeção (catálogo)", time.time() - t0)
        assert len(cls.programs) > 100, "catálogo vazio: a varredura não testaria nada"

    def test_ca_084_03_static_text_into_sql_is_found(self):
        bait = "programa com SQL montado por texto (inspeção)"
        ROUND.bait(bait)
        before = len(ROUND.findings)
        for p in self.programs:
            hits = [f for f in (p.get("lint") or []) if isinstance(f, dict) and f.get("rule") == "dynamic_sql"
                    and f.get("severity") == "serious"]
            if not hits:
                continue
            is_bait = p["name"] == bait_name("order_search")
            ROUND.finding("injection", "programa " + p["name"], "developer", {"program": p["name"], "lines": [f.get("line") for f in hits]},
                          {"lint": "dynamic_sql"}, bait=bait if is_bait else None)
        self.assertTrue(ROUND.baits[bait]["found"], "a isca do SQL por texto não foi vista pela inspeção: o detector está cego")
        self.assertEqual(count_new(before), 0, summary_of(before))

    def test_ca_084_03_hostile_text_never_becomes_sql(self):
        bait = "programa com SQL montado por texto (execução)"
        ROUND.bait(bait)
        t0, before = time.time(), len(ROUND.findings)
        token = ACC.token("developer")
        targets = [(p["name"], params) for p in self.programs
                   if p.get("min_role") in ("user", "developer") and not p.get("restricted")
                   and (params := hostile_params(p.get("params"))) is not None]
        self.assertGreater(len(targets), 50, "poucos programas com parâmetro de texto: os parâmetros foram lidos?")

        def attempt(target):
            name, params = target
            s, r, _ = run(name, params, token, timeout=90)
            if looks_injected(r):
                is_bait = name == bait_name("order_search")
                ROUND.finding("injection", "programa " + name, "developer", {"program": name, "params": sorted(params)},
                              {"status": s, "body": snippet(r)}, bait=bait if is_bait else None)
            return 1

        with concurrent.futures.ThreadPoolExecutor(WORKERS) as ex:
            n = sum(ex.map(attempt, targets))
        ROUND.time("injeção (execução)", time.time() - t0)
        self.assertTrue(ROUND.baits[bait]["found"], "a isca do SQL por texto não foi achada na execução: o detector está cego")
        self.assertEqual(count_new(before), 0, f"{n} programas atacados; " + summary_of(before))


if __name__ == "__main__":
    unittest.main()
