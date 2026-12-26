# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Quality gate inspection (spec 064, phase 1) without a database: rules by category, acceptance in the code,
fingerprints, and the product's own programs through the gate (RF-064-09, CA-064-06).

Run: python3 -m unittest tests/runtime/test_quality.py
"""

import ast
import glob
import importlib.util
import os
import re
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_spec = importlib.util.spec_from_file_location("ana_runtime_q", os.path.join(ROOT, "priv", "python", "ana_runtime.py"))
rt = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rt)


def lint(source):
    return rt.lint_program(ast.parse(source), source)


def rules(source):
    return sorted((f["line"], f["rule"], f["severity"]) for f in lint(source))


def latest_functions():
    """{name: (migration, body)} of the last definition of each function or procedure in the migrations: a later
    CREATE OR REPLACE replaces it, a DROP removes it."""
    head = re.compile(r"\b(CREATE\s+(?:OR\s+REPLACE\s+)?(?:FUNCTION|PROCEDURE)|DROP\s+(?:FUNCTION|PROCEDURE)"
                      r"(?:\s+IF\s+EXISTS)?)\s+([a-z_][a-z0-9_]*\.[a-z_][a-z0-9_]*)", re.I)
    defs = {}
    for path in sorted(glob.glob(os.path.join(ROOT, "priv", "migrations", "*.sql"))):
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        for m in head.finditer(text):
            name = m.group(2).lower()
            if m.group(1).upper().startswith("DROP"):
                defs.pop(name, None)
                continue
            tag = re.compile(r"\$([a-z_]*)\$", re.I).search(text, m.end())
            if tag:
                close = text.find(tag.group(0), tag.end())
                defs[name] = (os.path.basename(path), text[tag.end():close])
    return defs


def erlang_strings(text):
    """The string literals of an Erlang source, adjacent ones joined as the compiler does ("a" "b")."""
    out, cur, joined, i, n = [], None, False, 0, len(text)
    while i < n:
        ch = text[i]
        if ch == "%":                                           # a comment, to the end of the line: still adjacent
            i = text.find("\n", i)
            i = n if i < 0 else i
        elif ch == '"':
            j, buf = i + 1, []
            while j < n and text[j] != '"':
                step = 2 if text[j] == "\\" else 1
                buf.append(text[j:j + step])
                j += step
            if joined:
                cur += "".join(buf)
            else:
                if cur is not None:
                    out.append(cur)
                cur = "".join(buf)
            i, joined = j + 1, True
        else:
            if not ch.isspace():
                joined = False
            if ch == "$":                                       # a character literal: $" is not a string
                i += 3 if text[i + 1:i + 2] == "\\" else 2
                continue
            i += 1
    return out + ([cur] if cur is not None else [])


def batches_without_key(text):
    """Each UPDATE or DELETE in `text` joined to unnest(…) without the key also as `= ANY(…)` (L-110)."""
    return [" ".join(text[m.start():m.start() + 160].split()) for m in re.finditer(r"\b(?:UPDATE|DELETE\s+FROM)\b", text, re.I)
            if rt.batch_unbounded(text[m.start():].split(";", 1)[0])]


class Rules(unittest.TestCase):
    """RF-064-01: security, performance, robustness, standards and disk."""

    def test_ca_064_01_fstring_sql_with_received_value_is_serious_with_suggestion(self):
        f = lint("def main(name):\n    return ana.sql(f\"SELECT id FROM base.party WHERE name = '{name}' LIMIT 1\")\n")
        sql = [x for x in f if x["rule"] == "dynamic_sql"]
        self.assertEqual((sql[0]["line"], sql[0]["severity"], sql[0]["category"]), (2, "serious", "security"))
        self.assertIn("$1", sql[0]["suggestion"])

    def test_security_rules(self):
        got = rules("import subprocess\n"
                    "API_TOKEN = 'abc123secretvalue'\n"
                    "def main(x):\n"
                    "    eval(x)\n"
                    "    open('/etc/passwd')\n"
                    "    ana.log(f'token {api_token}')\n")
        self.assertIn((1, "forbidden_import", "serious"), got)
        self.assertIn((2, "hardcoded_secret", "critical"), got)
        self.assertIn((4, "eval_exec", "critical"), got)
        self.assertIn((5, "file_access", "serious"), got)
        self.assertIn((6, "sensitive_output", "serious"), got)

    def test_robustness_rules(self):
        got = rules("def main():\n"
                    "    try:\n"
                    "        x = 1\n"
                    "    except Exception:\n"
                    "        pass\n"
                    "    while True:\n"
                    "        x += 1\n"
                    "    raise ValueError('ruim')\n"
                    "    ana.sql_exec('DELETE FROM s.t')\n")
        self.assertIn((4, "swallowed_exception", "serious"), got)
        self.assertIn((6, "endless_loop", "serious"), got)
        self.assertIn((8, "generic_error", "warning"), got)
        self.assertIn((9, "no_where", "critical"), got)

    def test_standards_and_disk_rules(self):
        got = rules('PARAMS = {"a": {"type": "int"}}\n'
                    "def main(a, ids):\n"
                    "    raise ana.Error('pedido não encontrado', 'x')\n"
                    "    for i in ids:\n"
                    "        ana.sql_exec('INSERT INTO s.t (id) VALUES ($1)', i)\n"
                    "        ana.http('erp', '/x')\n"
                    "    # a BAPI do outro sistema\n")
        self.assertIn((1, "param_label", "info"), got)
        self.assertIn((3, "error_code", "warning"), got)
        self.assertIn((5, "write_in_loop", "warning"), got)
        self.assertIn((6, "external_in_loop", "warning"), got)
        self.assertIn((7, "foreign_terms", "warning"), got)

    def test_good_code_has_no_findings(self):
        self.assertEqual(lint('PARAMS = {"a": {"type": "int", "label": "número"}}\n'
                              "def main(a):\n"
                              "    try:\n"
                              "        r = ana.sql_one('SELECT id FROM s.t WHERE id = $1', a)\n"
                              "    except ana.Error as e:\n"
                              "        ana.log(f'falhou: {e.code}')\n"
                              "        raise\n"
                              "    if not r:\n"
                              "        raise ana.Error('NOT_FOUND', f'registro {a} não encontrado')\n"
                              "    ana.sql_batch('INSERT INTO s.t (id) VALUES ($1)', [[a]])\n"
                              "    return r\n"), [])

    def test_acceptance_in_the_code_and_stable_fingerprint(self):
        src = ("def main():\n"
               "    # ana:lint-ok eval_exec — expressão vem de constante revisada\n"
               "    eval('1 + 1')\n"
               "    eval('2 + 2')\n")
        self.assertEqual([(f["line"], f["rule"]) for f in lint(src)], [(4, "eval_exec")])
        a = lint("def main():\n    eval('2 + 2')\n")[0]["fingerprint"]
        b = lint("# comentário novo\n\n\ndef main():\n    eval('2 + 2')\n")[0]["fingerprint"]
        self.assertEqual(a, b)                                            # the line moved; same finding

    def test_l_071_an_acceptance_that_accepts_nothing_is_a_finding(self):
        # Away from the call: a line between the marker and the query (valid only on the call's lines or the one above).
        src = ("def main(ids):\n"
               "    for i in ids:\n"
               "        # ana:lint-ok sql_in_loop — poucos itens\n"
               "        x = i + 1\n"
               "        ana.sql_one('SELECT id FROM s.t WHERE id = $1', x)\n")
        self.assertEqual([(f["line"], f["rule"]) for f in lint(src)], [(3, "orphan_acceptance"), (5, "sql_in_loop")])
        # Right above the call it accepts the query, and it is no finding itself.
        ok = src.replace("        x = i + 1\n", "").replace("', x)", "', i)")
        self.assertEqual(lint(ok), [])
        # A rule that never fires there (a call of another routine is not SQL written in the loop).
        other = ("def main(ids):\n"
                 "    for i in ids:\n"
                 "        # ana:lint-ok sql_in_loop — uma rotina por item\n"
                 "        ana.call('x.y', id=i)\n")
        self.assertEqual([(f["line"], f["rule"], f["severity"]) for f in lint(other)], [(3, "orphan_acceptance", "warning")])

    def test_l_071_a_write_in_a_loop_is_accepted_by_either_name(self):
        for name in ("sql_in_loop", "write_in_loop"):
            src = ("def main(ids):\n"
                   "    for i in ids:\n"
                   f"        # ana:lint-ok {name} — um por item, poucos\n"
                   "        ana.sql_exec('UPDATE s.t SET n = n + 1 WHERE id = $1', i)\n")
            self.assertEqual(lint(src), [], name)
        # write_in_loop does not accept a read: the marker accepted nothing.
        read = ("def main(ids):\n"
                "    for i in ids:\n"
                "        # ana:lint-ok write_in_loop — um por item\n"
                "        ana.sql_one('SELECT id FROM s.t WHERE id = $1', i)\n")
        self.assertEqual(sorted(f["rule"] for f in lint(read)), ["orphan_acceptance", "sql_in_loop"])

    def test_l_110_a_batch_joined_to_unnest_carries_the_key(self):
        """L-110: joined to unnest(…) only by the key, the batch read the table whole or by the key depending on the
        plan the connection held; the key also as `= ANY(the same array)` reads it by the index in both plans."""
        bad = ("def main(ids, vals):\n"
               "    ana.sql_exec('UPDATE s.t r SET v = x.v FROM unnest($1::bigint[], $2::text[]) AS x(id, v) "
               "WHERE r.id = x.id', ids, vals)\n"
               "    ana.sql_exec('UPDATE s.l l SET q = l.q + x.q FROM (SELECT line, sum(q) AS q FROM unnest($2::int[], "
               "$3::int[]) AS u(line, q) GROUP BY line) x WHERE l.doc = $1 AND l.line = x.line', 1, ids, vals)\n"
               "    ana.sql_exec('DELETE FROM s.c c USING unnest($1::text[]) AS x(n) WHERE c.name = x.n', ids)\n")
        self.assertEqual([(f["line"], f["rule"], f["severity"], f["category"]) for f in lint(bad)],
                         [(n, "batch_join_unbounded", "warning", "performance") for n in (2, 3, 4)])
        self.assertIn("= ANY($1)", lint(bad)[0]["suggestion"])
        good = ("def main(ids, vals):\n"
                "    ana.sql_exec('UPDATE s.t r SET v = x.v FROM unnest($1::bigint[], $2::text[]) AS x(id, v) "
                "WHERE r.id = x.id AND r.id = ANY($1)', ids, vals)\n"
                "    ana.sql_exec('UPDATE s.t SET v = 1 WHERE id = ANY($1)', ids)\n"
                "    ana.sql_exec('UPDATE s.t SET w = ARRAY(SELECT DISTINCT x FROM unnest(w || $2::int[]) x) WHERE id = $1', 1, ids)\n"
                "    ana.sql_exec('INSERT INTO s.t (id, v) SELECT i, v FROM unnest($1::bigint[], $2::text[]) AS x(i, v)', ids, vals)\n"
                "    ana.sql_exec('UPDATE s.t r SET v = \\'(\\' || x.v FROM unnest($1::bigint[], $2::text[]) AS x(id, v) "
                "WHERE r.id = x.id AND r.id = ANY($1)', ids, vals)\n")
        self.assertEqual(lint(good), [])
        # The key of the unnest side does not count: it is the table that must be read by its index.
        self.assertTrue(rt.batch_unbounded("UPDATE s.t r SET v = x.v FROM unnest($1::int[], $2::int[]) AS x(id, v) "
                                           "WHERE r.id = x.id AND x.id = ANY($1)"))
        # Joined by a column of the table, qualified or not (a PL/pgSQL body), in either order.
        self.assertTrue(rt.batch_unbounded("UPDATE s.t SET v = x.v FROM unnest(ids, vs) AS x(id, v) WHERE x.id = id"))
        # Not this class: a match inside OR, or by a computed value (finance.receipt_recheck_for, migration 122).
        self.assertFalse(rt.batch_unbounded("UPDATE s.r r SET recheck = true FROM unnest(k, p, a) AS b(kind, party, amount) "
                                            "WHERE r.status = 'stopped' AND r.direction = CASE b.kind WHEN 'x' THEN 'in' END "
                                            "AND ((r.reason = 'a' AND r.party = b.party) OR (r.amount = b.amount))"))

    def test_rnf_064_01_thousand_lines_fast(self):
        body = "".join(f"    x{i} = ana.sql_one('SELECT id FROM s.t WHERE id = $1', {i})\n" for i in range(1000))
        src = "def main():\n" + body
        t = time.perf_counter()
        lint(src)
        self.assertLess((time.perf_counter() - t) * 1000, 200 * 3)        # 200 ms on a developer machine; slack for CI


class ProductThroughTheGate(unittest.TestCase):
    """RF-064-09, CA-064-06: the product's programs have no serious or critical finding (or a reasoned acceptance)."""

    def test_ca_064_06_product_programs_pass_the_gate(self):
        bad = []
        for path in sorted(glob.glob(os.path.join(ROOT, "priv", "programs", "*.py"))):
            with open(path, encoding="utf-8") as fh:
                src = fh.read()
            for f in lint(src):
                if rt.SEVERITY_ORDER[f["severity"]] >= rt.SEVERITY_ORDER["serious"]:
                    bad.append(f"{os.path.basename(path)}:{f['line']} {f['rule']} — {f['message']}")
        self.assertEqual(bad, [])

    def test_l_071_every_acceptance_accepts_something(self):
        bad = []
        for path in sorted(glob.glob(os.path.join(ROOT, "priv", "programs", "*.py"))):
            with open(path, encoding="utf-8") as fh:
                src = fh.read()
            bad += [f"{os.path.basename(path)}:{f['line']}" for f in lint(src) if f["rule"] == "orphan_acceptance"]
        self.assertEqual(bad, [], "aceitação ana:lint-ok que não aceita nada: ponha-a logo acima da chamada, corrija a "
                                  "regra, ou troque por um comentário comum")

    def test_l_108_every_error_has_a_business_code(self):
        """L-108 (issues #181, #182): ValueError, Exception and the like reach the screen and the API with no code and no
        way out; the nightly watch only flags the new ones, so the old ones stayed. None is left in the product."""
        bad = []
        for path in sorted(glob.glob(os.path.join(ROOT, "priv", "programs", "*.py"))):
            with open(path, encoding="utf-8") as fh:
                src = fh.read()
            bad += [f"{os.path.basename(path)}:{f['line']}" for f in lint(src) if f["rule"] == "generic_error"]
        self.assertEqual(bad, [], "erro sem código de negócio: use ana.Error(\"CODIGO\", \"como resolver\") ou "
                                  "ana.ParamError(\"mensagem\", \"campo\")")

    def test_l_110_every_batch_joined_to_unnest_carries_the_key(self):
        """L-110: the programs, the current definition of each database function and the core's SQL. A batch joined to
        unnest(…) only by the key reads the table whole or by the key depending on the plan the connection holds."""
        bad = []
        for path in sorted(glob.glob(os.path.join(ROOT, "priv", "programs", "*.py"))):
            with open(path, encoding="utf-8") as fh:
                src = fh.read()
            bad += [f"{os.path.basename(path)}:{f['line']}" for f in lint(src) if f["rule"] == "batch_join_unbounded"]
        for name, (migration, body) in sorted(latest_functions().items()):
            bad += [f"{migration} {name}: {sql}" for sql in batches_without_key(body)]
        for path in sorted(glob.glob(os.path.join(ROOT, "src", "*.erl"))):
            with open(path, encoding="utf-8") as fh:
                strings = erlang_strings(fh.read())
            bad += [f"{os.path.basename(path)}: {sql}" for text in strings for sql in batches_without_key(text)]
        self.assertEqual(bad, [], "atualização em lote juntada a unnest só pela chave: acrescente a chave também em "
                                  "= ANY(o mesmo vetor), para a tabela ser lida pelo índice nos dois planos")

    def test_l_110_the_guard_reads_functions_and_the_core(self):
        """The readers of the guard above: the last definition wins, a DROP removes it, Erlang joins adjacent strings."""
        self.assertEqual(erlang_strings('f() -> x("UPDATE s.t c SET a = 1 " %% "comentário"\n  "WHERE id = 1", $", "b").'),
                         ["UPDATE s.t c SET a = 1 WHERE id = 1", "b"])
        self.assertEqual(batches_without_key("BEGIN UPDATE s.t c SET p = x.p FROM unnest(a, b) AS x(id, p) WHERE c.id = x.id; END"),
                         ["UPDATE s.t c SET p = x.p FROM unnest(a, b) AS x(id, p) WHERE c.id = x.id; END"])
        found = latest_functions()
        self.assertEqual(found["inventory.value_movements"][0], "128_batch_update_by_key.sql")

    def test_every_acceptance_has_a_reason(self):
        bad = []
        for path in sorted(glob.glob(os.path.join(ROOT, "priv", "programs", "*.py"))):
            with open(path, encoding="utf-8") as fh:
                text = fh.read().splitlines()
            for n, line in enumerate(text, start=1):
                if "ana:lint-ok" in line and not any(sep in line.split("ana:lint-ok", 1)[1] for sep in ("—", " - ")):
                    bad.append(f"{os.path.basename(path)}:{n}")
        self.assertEqual(bad, [])


if __name__ == "__main__":
    unittest.main()
