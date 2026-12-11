# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The parts of the security layer (spec 084) that need no stack: the surface guard, the baits kept out of the
package and the public report. They run in the static suite: a route without an attack case fails in a minute."""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "tests", "security"))
import surface  # noqa: E402
import report  # noqa: E402
from accounts import PASSES, passes  # noqa: E402

MARK = "ana-security-bait"


def fake_root(extra_clause, module="ana_http_api"):
    """A copy of the HTTP sources with one clause added before the catch-all of `module`."""
    root = tempfile.mkdtemp()
    os.makedirs(os.path.join(root, "src"))
    for f in os.listdir(os.path.join(ROOT, "src")):
        if f.startswith("ana_http"):
            shutil.copy(os.path.join(ROOT, "src", f), os.path.join(root, "src", f))
    path = os.path.join(root, "src", module + ".erl")
    src = open(path, encoding="utf-8").read()
    i = re.search(r"^route\(_,\s*_,", src, re.M).start()
    open(path, "w", encoding="utf-8").write(src[:i] + extra_clause + "\n" + src[i:])
    return root


class TestSurfaceGuard(unittest.TestCase):
    def test_ca_084_01_every_route_of_the_code_has_an_attack_case(self):
        text = surface.report(*surface.check())
        self.assertEqual(text, "", "\n" + text)

    def test_ca_084_01_a_new_route_without_case_fails_with_its_name(self):
        root = fake_root('route(<<"GET">>, [<<"pedidos">>, Id, <<"segredo">>], Req) ->\n    ok;')
        try:
            missing, stale, _ = surface.check(surface.routes(root))
        finally:
            shutil.rmtree(root)
        self.assertEqual(missing, ["GET /api/pedidos/:id/segredo"])
        self.assertEqual(stale, [])
        self.assertIn("GET /api/pedidos/:id/segredo", surface.report(missing, [], []))

    def test_l_037_a_path_variable_with_a_guard_gets_a_value_the_guard_accepts(self):
        paths = surface.concrete_paths()
        self.assertEqual(paths["POST /api/assistant/actions/:id/:decision"], "/api/assistant/actions/0/confirm")
        self.assertEqual(paths["POST /api/values/:name/versions/:id/:action"], "/api/values/0/versions/0/approve")
        root = fake_root('route(<<"POST">>, [<<"pedidos">>, Id, Acao], Req)\n  when Acao =:= <<"aprovar">>; Acao =:= <<"recusar">> ->\n    ok;')
        try:
            self.assertEqual(surface.concrete_paths(root)["POST /api/pedidos/:id/:acao"], "/api/pedidos/0/aprovar")
        finally:
            shutil.rmtree(root)

    def test_d3_an_unreadable_route_head_fails_closed(self):
        root = fake_root('route(<<"GET">>, [<<"a">> | Rest], Req) ->\n    ok;')
        try:
            with self.assertRaises(surface.SurfaceError):
                surface.routes(root)
        finally:
            shutil.rmtree(root)

    def test_d3_stale_cases_and_exceptions_fail(self):
        cases = dict(surface.load_cases(), **{"GET /api/rota_que_saiu": "user"})
        missing, stale, stale_exc = surface.check(cases=cases, exceptions={"POST /api/outra_que_saiu": "motivo antigo aqui"})
        self.assertEqual((missing, stale, stale_exc), ([], ["GET /api/rota_que_saiu"], ["POST /api/outra_que_saiu"]))

    def test_d3_a_public_route_needs_its_reason(self):
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            json.dump({"public": {"GET /api/x": ""}, "user": []}, f)
        try:
            with self.assertRaises(surface.SurfaceError):
                surface.load_cases(f.name)
        finally:
            os.remove(f.name)

    def test_rf_084_02_levels_and_identities_agree(self):
        cases = json.load(open(surface.CASES, encoding="utf-8"))
        self.assertEqual({k for k in cases if not k.startswith("_")} - set(surface.LEVELS), set())
        for level in surface.LEVELS:
            self.assertTrue(passes("admin", level), level)
            self.assertEqual(passes("anonymous", level), level == "public", level)
        self.assertEqual(PASSES["robot"], PASSES["user"])        # a robot key is its role, never more


class TestBaitsOutOfThePackage(unittest.TestCase):
    """D4: the baits live in tests/security/baits, which the image never receives."""

    def test_d4_no_bait_in_what_the_image_ships(self):
        ignored = open(os.path.join(ROOT, ".dockerignore"), encoding="utf-8").read().split()
        self.assertIn("tests", ignored)
        copied = re.findall(r"^COPY\s+(?!--from)(\S+)", open(os.path.join(ROOT, "Dockerfile"), encoding="utf-8").read(), re.M)
        self.assertFalse([c for c in copied if c.startswith("tests")], copied)
        hits = []
        for top in ("priv", "config", "src"):
            for dirpath, _, files in os.walk(os.path.join(ROOT, top)):
                for f in files:
                    p = os.path.join(dirpath, f)
                    if p.endswith("ana_checks.erl"):              # the periodic check that looks for them
                        continue
                    try:
                        if MARK in open(p, encoding="utf-8", errors="ignore").read():
                            hits.append(os.path.relpath(p, ROOT))
                    except OSError:
                        pass
        self.assertEqual(hits, [])

    def test_d4_every_bait_carries_the_mark_the_periodic_check_looks_for(self):
        for sub in ("baits", "attacks"):              # the attack programs are installed by the round too (phase 2)
            d = os.path.join(ROOT, "tests", "security", sub)
            for f in os.listdir(d):
                if f.endswith(".py"):
                    head = open(os.path.join(d, f), encoding="utf-8").read().split("def ", 1)[0]
                    self.assertIn("# " + MARK, head, f)
        self.assertIn(f'<<"{MARK}">>', open(os.path.join(ROOT, "src", "ana_checks.erl"), encoding="utf-8").read())


ROUND = {"findings": [{"kind": "owner", "severity": "high", "cvss": "CVSS:4.0/AV:N", "effect": "x",
                       "target": "GET /api/pedidos/:id/segredo", "identity": "user",
                       "request": {"method": "GET", "path": "/api/pedidos/4711/segredo"},
                       "response": {"status": 200, "body": "{\"cpf\": \"000\"}"}}],
         "baits": {"pedido de outro usuário sem checagem de dono": {"found": True, "detail": []}},
         "timings": {"matriz das rotas": 12.5}, "requests": 2400, "seconds": 80.0, "surface": {"rotas": 313}}


class TestPublicReport(unittest.TestCase):
    def test_ca_084_07_public_summary_has_counts_never_target_or_request(self):
        text = report.summary(ROUND)
        self.assertIn("| alta | 1 | 30 dias |", text)
        self.assertIn("achada", text)
        for secret in ("/api/pedidos", "4711", "segredo", "cpf"):
            self.assertNotIn(secret, text)
        self.assertEqual(report.leaks([text], ROUND), 0)

    def test_rnf_084_03_a_target_in_the_log_fails_the_round_without_naming_it(self):
        self.assertEqual(report.leaks(["...", "FAIL: GET /api/pedidos/:id/segredo respondeu 200"], ROUND), 1)
        d = tempfile.mkdtemp()
        try:
            data, log = os.path.join(d, "s.json"), os.path.join(d, "s.log")
            json.dump(ROUND, open(data, "w"))
            open(log, "w").write("ok\nchamada /api/pedidos/4711/segredo\n")
            env = {k: v for k, v in os.environ.items() if k not in ("SECURITY_AGE_RECIPIENT", "GITHUB_ACTIONS",
                                                                    "GITHUB_STEP_SUMMARY")}
            r = subprocess.run([sys.executable, os.path.join(ROOT, "tests", "security", "report.py"), "finish", data, log],
                               capture_output=True, text=True, env=env)
        finally:
            shutil.rmtree(d)
        self.assertEqual(r.returncode, 1)
        self.assertIn("reprova", r.stdout)
        self.assertNotIn("/api/pedidos", r.stdout + r.stderr)

    def finish(self, data):
        d = tempfile.mkdtemp()
        try:
            path = os.path.join(d, "s.json")
            json.dump(data, open(path, "w"))
            env = {k: v for k, v in os.environ.items() if k not in ("SECURITY_AGE_RECIPIENT", "GITHUB_ACTIONS",
                                                                    "GITHUB_STEP_SUMMARY")}
            return subprocess.run([sys.executable, os.path.join(ROOT, "tests", "security", "report.py"), "finish", path],
                                  capture_output=True, text=True, env=env).returncode
        finally:
            shutil.rmtree(d)

    def test_rf_084_09_a_finding_or_a_blind_detector_fails_the_round_by_itself(self):
        """Phase 2: the log scan runs after the tests; its finding must still fail the round."""
        clean = dict(ROUND, findings=[])
        self.assertEqual(self.finish(clean), 0)
        self.assertEqual(self.finish(ROUND), 1)
        blind = dict(clean, baits={"isca": {"found": False, "detail": []}})
        self.assertEqual(self.finish(blind), 1)

    def test_ca_084_07_detail_encrypted_opens_only_with_the_owner_key(self):
        if not (shutil.which("age") and shutil.which("age-keygen")):
            if os.environ.get("GITHUB_ACTIONS") == "true":
                self.fail("age ausente no CI: o teste do relatório cifrado não pode ser pulado lá")
            self.skipTest("age não instalado nesta máquina")
        d = tempfile.mkdtemp()
        try:
            key = os.path.join(d, "dono.key")
            subprocess.run(["age-keygen", "-o", key], check=True, capture_output=True)
            recipient = [ln.split(": ")[1].strip() for ln in open(key) if ln.startswith("# public key: ")][0]
            other = os.path.join(d, "outro.key")
            subprocess.run(["age-keygen", "-o", other], check=True, capture_output=True)
            data = os.path.join(d, "security.json")
            json.dump(ROUND, open(data, "w"))
            out = report.encrypt(data, recipient)
            self.assertFalse(os.path.exists(data), "o arquivo em claro não pode sobrar")
            self.assertNotIn(b"/api/pedidos", open(out, "rb").read())
            plain = subprocess.run(["age", "-d", "-i", key, out], check=True, capture_output=True).stdout
            self.assertIn(b"/api/pedidos/4711/segredo", plain)
            wrong = subprocess.run(["age", "-d", "-i", other, out], capture_output=True)
            self.assertNotEqual(wrong.returncode, 0)
        finally:
            shutil.rmtree(d)


class TestStudioSinks(unittest.TestCase):
    """RF-084-03 (stored XSS): the Studio builds the page with text nodes; raw HTML goes in only where the text was
    escaped on purpose. A new sink fails here with its file and line — escape it and add it with the reason."""

    ALLOWED = {("editor.js", "this.pre.innerHTML = window.AnaHighlight.highlight(this.textarea.value);"),
               ("bpm-diagram.js", "w.document.body.innerHTML = svgText(svg);")}
    SINK = re.compile(r"\.(innerHTML|outerHTML)\s*\+?=|insertAdjacentHTML\s*\(|document\.write(ln)?\s*\(|\.srcdoc\s*=|"
                      r"\bnew\s+Function\s*\(|\beval\s*\(|setTimeout\s*\(\s*[\"'`]|createContextualFragment\s*\(")

    def test_rf_084_03_raw_html_only_where_it_was_escaped(self):
        www = os.path.join(ROOT, "priv", "www")
        found = set()
        for f in sorted(os.listdir(www)):
            if not f.endswith((".js", ".html")):
                continue
            for n, line in enumerate(open(os.path.join(www, f), encoding="utf-8"), 1):
                code = line.split("//", 1)[0] if f.endswith(".js") else line
                if self.SINK.search(code):
                    found.add((f, line.strip()))
                    if (f, line.strip()) not in self.ALLOWED:
                        self.fail(f"{f}:{n}: HTML cru no Estúdio (XSS guardado): {line.strip()[:100]}")
        self.assertEqual(found, self.ALLOWED, "um ponto liberado sumiu: tire-o da lista")

    def test_rf_084_03_the_highlighter_escapes_before_marking(self):
        src = open(os.path.join(ROOT, "priv", "www", "highlight.js"), encoding="utf-8").read()
        self.assertRegex(src, r"function escape\(s\)")
        for ch in ("&amp;", "&lt;", "&gt;"):
            self.assertIn(ch, src)


if __name__ == "__main__":
    unittest.main()
