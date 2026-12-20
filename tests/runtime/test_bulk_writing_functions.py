# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Spec 083 (D9, RF-083-08, CA-083-06), without a database: the functions the migrations leave that write are the ones
in priv/bulk_writing_functions.json, each with its kind and reason. The battery checks the same against the catalog
(TestDatabaseCostClasses); this one fails earlier, in the static job."""
import glob
import json
import os
import re
import unittest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
DEF = re.compile(r"CREATE\s+(?:OR\s+REPLACE\s+)?(?:FUNCTION|PROCEDURE)\s+([\w.]+)\s*\((.*?)\)\s*(.*?)AS\s+(\$\w*\$)(.*?)\4",
                 re.S | re.I)
DROP = re.compile(r"DROP\s+FUNCTION\s+(?:IF\s+EXISTS\s+)?([\w.]+)", re.I)
WRITES = re.compile(r"\b(insert\s+into|update\s+\S+\s+set|delete\s+from)\b", re.I)


def final_functions():
    """name → body of the last definition, in the order of the migrations (a function dropped is gone)."""
    out = {}
    for path in sorted(glob.glob(os.path.join(ROOT, "priv", "migrations", "*.sql"))):
        src = open(path, encoding="utf-8").read()
        events = [(m.start(), m.group(1).lower(), m.group(5)) for m in DEF.finditer(src)]
        events += [(m.start(), m.group(1).lower(), None) for m in DROP.finditer(src)]
        for _, name, body in sorted(events, key=lambda e: e[0]):
            if body is None:
                out.pop(name, None)
            elif not name.startswith("%"):
                out[name] = body
    return out


class TestBulkWritingFunctions(unittest.TestCase):
    def setUp(self):
        with open(os.path.join(ROOT, "priv", "bulk_writing_functions.json"), encoding="utf-8") as f:
            self.listed = json.load(f)["functions"]
        self.functions = final_functions()

    def test_ca_083_06_every_function_that_writes_is_listed(self):
        writing = {n for n, body in self.functions.items() if WRITES.search(body)}
        self.assertEqual(sorted(writing - set(self.listed)), [],
                         "função que grava fora de priv/bulk_writing_functions.json: 'volume' ou 'bounded', com o motivo")
        self.assertEqual(sorted(set(self.listed) - writing), [], "não gravam mais: tire da lista")

    def test_each_entry_has_a_kind_and_a_reason(self):
        self.assertEqual([k for k, v in self.listed.items()
                          if v.get("kind") not in ("volume", "bounded") or not v.get("reason", "").strip()], [])

    def test_a_function_that_calls_a_volume_one_is_volume_too(self):
        volume = {k for k, v in self.listed.items() if v["kind"] == "volume"}
        callers = {n for n, body in self.functions.items() for v in volume
                   if n != v and re.search(re.escape(v) + r"\s*\(", body, re.I)}
        self.assertEqual(sorted(c for c in callers if c not in volume), [])


if __name__ == "__main__":
    unittest.main()
