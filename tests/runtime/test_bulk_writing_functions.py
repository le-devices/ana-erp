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
DROP = re.compile(r"DROP\s+FUNCTION\s+(?:IF\s+EXISTS\s+)?([\w.]+)\s*(?:\((.*?)\))?", re.I | re.S)
# L-092: "UPDATE finance.receipt r SET" (with an alias) writes too — the first pattern did not see it.
WRITES = re.compile(r"\b(insert\s+into|update\s+(?:only\s+)?[\w.]+(?:\s+(?:as\s+)?(?!set\b)\w+)?\s+set|delete\s+from)\b",
                    re.I)


def arg_types(args):
    """The signature of a definition: the argument types, without names and defaults (L-074: an overload with other
    arguments is another function — keyed by name alone, the last one hid the others)."""
    types = []
    for a in re.split(r",(?![^(]*\))", args):
        a = re.sub(r"\s+DEFAULT\s+.*$|\s*=.*$", "", a.strip(), flags=re.I | re.S)
        words = a.split()
        if not words:
            continue
        if words[0].upper() in ("IN", "OUT", "INOUT", "VARIADIC"):
            words = words[1:]
        types.append(" ".join(words[1:] if len(words) > 1 else words).lower())
    return tuple(types)


def final_functions():
    """name → bodies of every overload left by the migrations, each the last definition of its signature (a DROP
    with the argument list drops that overload; without it, every overload of the name)."""
    out = {}
    for path in sorted(glob.glob(os.path.join(ROOT, "priv", "migrations", "*.sql"))):
        src = open(path, encoding="utf-8").read()
        events = [(m.start(), m.group(1).lower(), arg_types(m.group(2)), m.group(5)) for m in DEF.finditer(src)]
        events += [(m.start(), m.group(1).lower(), None if m.group(2) is None else arg_types(m.group(2)), None)
                   for m in DROP.finditer(src)]
        for _, name, sig, body in sorted(events, key=lambda e: e[0]):
            if name.startswith("%"):
                continue
            if body is None and sig is None:
                out.pop(name, None)
            elif body is None:
                out.get(name, {}).pop(sig, None)
                if not out.get(name, True):
                    out.pop(name)
            else:
                out.setdefault(name, {})[sig] = body
    return {n: "\n".join(bodies.values()) for n, bodies in out.items()}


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
