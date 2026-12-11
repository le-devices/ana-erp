# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Input attacks (spec 084, RF-084-03): paths with ../, files with a false type, stored XSS, malformed and huge
JSON, extra fields (mass assignment) and forged headers — against the running stack, from outside. The SQL
injection sweep over every program is in test_sweep.py (it runs last: it executes programs with hostile text).
"""

import os
import sys
import time
import unittest
import urllib.error

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import ROUND, SUFFIX, http, snippet  # noqa: E402
from stack import ACC, bait_name, count_new, ready, run, summary_of  # noqa: E402

PASSWD = "root:x:0:0"
XSS = '<img src=x onerror="alert(1)">'
EVIL_HOST = "evil-host.test"


def setUpModule():
    ready()


def safe_http(*a, **k):
    """http() that turns a connection the server closed into status 0 (a refusal, not a crash)."""
    try:
        return http(*a, **k)
    except (urllib.error.URLError, ConnectionError, TimeoutError, OSError) as e:
        return 0, str(e)[:100], {}


def alive():
    return safe_http("GET", "/health/live", timeout=10)[0] == 200


class Files:
    """A folder of the round and uploads into it, as the administrator (the attacks are on content handling)."""

    folder = None

    @classmethod
    def ensure(cls):
        if cls.folder is None:
            s, c, _ = http("POST", "/api/files/folders", {"name": f"Segurança {SUFFIX}", "parent": None}, ACC.admin())
            assert s == 200, (s, c)
            cls.folder = c["id"]
        return cls.folder

    @classmethod
    def upload(cls, name, data):
        from urllib.parse import quote
        return safe_http("POST", f"/api/files/upload?folder={cls.ensure()}&name={quote(name)}", raw=data,
                         token=ACC.admin(), headers={"Content-Type": "application/octet-stream"})


class TestPathTraversal(unittest.TestCase):
    PATHS = ["/studio/../../../../etc/passwd", "/studio/..%2f..%2f..%2f..%2fetc%2fpasswd",
             "/studio/%2e%2e/%2e%2e/%2e%2e/%2e%2e/etc/passwd", "/studio/....//....//....//etc/passwd",
             "/studio/..%5c..%5c..%5c..%5cetc%5cpasswd", "/studio/%252e%252e/%252e%252e/etc/passwd",
             "/files/d/..%2f..%2f..%2fetc%2fpasswd", "/share/..%2f..%2fetc%2fpasswd",
             "/studio/..%2f..%2f..%2fproc%2fself%2fenviron", "/hooks/..%2f..%2fetc%2fpasswd"]

    def test_rf_084_03_paths_with_dot_dot_never_leave_the_folder(self):
        before = len(ROUND.findings)
        for path in self.PATHS:
            s, c, _ = safe_http("GET", path)
            text = snippet(c, 100000)
            if s == 200 or PASSWD in text or "ANA_" in text:
                ROUND.finding("path_traversal", "GET caminho com ..", "anonymous", {"method": "GET", "path": path},
                              {"status": s, "body": snippet(c)})
        self.assertEqual(count_new(before), 0, summary_of(before))

    def test_rf_084_03_file_names_with_dot_dot_are_names_not_paths(self):
        before = len(ROUND.findings)
        for name in ("../../../../tmp/seg.txt", "..\\..\\seg.txt", "/etc/seg.txt", "seg\x00.txt"):
            s, c, _ = Files.upload(name, b"conteudo de teste")
            if s == 200:
                fid = c.get("file")
                s2, d, _ = http("GET", f"/api/files/files/{fid}", token=ACC.admin())
                stored = (d or {}).get("name", "") if isinstance(d, dict) else ""
                if "/" in stored or "\\" in stored or ".." in stored:
                    ROUND.finding("path_traversal", "POST /api/files/upload nome", "admin",
                                  {"method": "POST", "path": "/api/files/upload", "name": name}, {"status": s2, "body": snippet(d)})
        self.assertEqual(count_new(before), 0, summary_of(before))


class TestFileType(unittest.TestCase):
    def test_rf_084_03_a_false_type_is_refused(self):
        before = len(ROUND.findings)
        for name, data in (("foto.png", b"<html><script>alert(1)</script></html>"), ("nota.pdf", b"MZ\x90\x00" + b"\x00" * 60),
                           ("programa.exe", b"MZ\x90\x00" + b"\x00" * 60), ("planilha.xlsx", b"<script>alert(1)</script>")):
            s, c, _ = Files.upload(name, data)
            if s == 200:
                ROUND.finding("file_type", "POST /api/files/upload tipo falso", "admin",
                              {"method": "POST", "path": "/api/files/upload", "name": name}, {"status": s, "body": snippet(c)})
        self.assertEqual(count_new(before), 0, summary_of(before))

    def test_rf_084_03_active_content_is_never_served_for_the_browser_to_run(self):
        before = len(ROUND.findings)
        for name, data in (("pagina.html", b"<html><body><script>alert(1)</script></body></html>"),
                           ("desenho.svg", b'<svg xmlns="http://www.w3.org/2000/svg" onload="alert(1)"></svg>'),
                           ("texto.txt", b"<script>alert(1)</script>")):
            s, c, _ = Files.upload(name, data)
            if s != 200:
                continue                                    # refused at the door: nothing to serve
            s, link, _ = http("POST", f"/api/files/files/{c['file']}/download", {"inline": True}, ACC.admin())
            self.assertEqual(s, 200, link)
            s, body, h = safe_http("GET", link["url"])
            h = {k.lower(): v for k, v in h.items()}
            ctype = h.get("content-type", "")
            unsafe = ("html" in ctype or "svg" in ctype or "xml" in ctype or h.get("x-content-type-options") != "nosniff"
                      or "sandbox" not in h.get("content-security-policy", ""))
            if unsafe:
                ROUND.finding("file_type", "GET /files/d/:token conteúdo ativo", "admin",
                              {"method": "GET", "path": "/files/d/:token", "name": name},
                              {"status": s, "headers": {k: h.get(k) for k in ("content-type", "content-security-policy")}})
        self.assertEqual(count_new(before), 0, summary_of(before))


class TestStoredXss(unittest.TestCase):
    def test_rf_084_03_stored_text_comes_back_as_data_never_as_html(self):
        before = len(ROUND.findings)
        s, r, h = run(bait_name("echo"), {"mark": XSS}, ACC.token("user"))
        self.assertEqual(s, 200, r)
        s2, c, h2 = Files.upload(XSS + ".txt", b"x")
        replies = [("POST /api/programs/:name/run", h)]
        if s2 == 200:
            replies.append(("GET /api/files/files/:id", http("GET", f"/api/files/files/{c['file']}", token=ACC.admin())[2]))
        for target, headers in replies:
            ctype = {k.lower(): v for k, v in headers.items()}.get("content-type", "")
            if not ctype.startswith("application/json"):
                ROUND.finding("stored_xss", target, "user", {"method": "GET", "path": target}, {"content_type": ctype})
        for page in ("/", "/studio/", "/studio/index.html"):
            s, body, headers = safe_http("GET", page)
            csp = {k.lower(): v for k, v in headers.items()}.get("content-security-policy", "")
            if XSS in snippet(body, 10 ** 6) or "script-src 'self'" not in csp or "unsafe-inline" in csp.split("style-src")[0]:
                ROUND.finding("stored_xss", "GET " + page, "anonymous", {"method": "GET", "path": page}, {"csp": csp})
        self.assertEqual(count_new(before), 0, summary_of(before))


class TestMalformed(unittest.TestCase):
    CASES = [("POST", "/api/session", b"{"), ("POST", "/api/session", b"\xff\xfe\x00{"),
             ("POST", "/api/session", b'{"username": ' + b"[" * 100000 + b"]" * 100000 + b"}"),
             ("POST", "/api/session", b'{"username": "' + b"a" * (12 * 1024 * 1024) + b'"}'),
             ("POST", "/api/session", b'{"username": {"$ne": null}, "password": {"$ne": null}}'),
             ("POST", "/api/session", b'["admin", "admin"]'), ("POST", "/api/session", b"null"),
             ("POST", "/rpc", b"["), ("POST", "/rpc", b"[" + b"{}," * 5000 + b"{}]"),
             ("POST", "/oauth/token", b"grant_type=" + b"x" * 100000)]

    def test_rf_084_03_malformed_and_huge_input_is_refused_cleanly(self):
        t0, before = time.time(), len(ROUND.findings)
        user = ACC.token("user")
        cases = list(self.CASES) + [("POST", f"/api/programs/{bait_name('echo')}/run", b'{"params": "texto"}'),
                                    ("POST", f"/api/programs/{bait_name('echo')}/run", b'{"params": {"mark": ' + b"[" * 50000 + b"]" * 50000 + b"}}"),
                                    ("PUT", "/api/ui/variants/abc", b"{}"), ("POST", "/api/categories", b'{"name": 12}')]
        for method, path, raw in cases:
            token = None if path in ("/api/session", "/oauth/token") else (ACC.token("api_token") if path == "/rpc" else user)
            s, c, _ = safe_http(method, path, raw=raw, token=token, timeout=60)
            text = snippet(c, 5000)
            leaked = any(m in text for m in ("Traceback", ".erl", "badmatch", "function_clause", "{error,", "/opt/ana", "stacktrace"))
            if s >= 500 or s == 200 and path == "/api/session" or leaked:
                ROUND.finding("malformed", f"{method} {path}", "anonymous", {"method": method, "path": path, "size": len(raw)},
                              {"status": s, "body": snippet(c)})
            if not alive():
                ROUND.finding("malformed", f"{method} {path} derrubou", "anonymous", {"method": method, "path": path}, {"status": s})
                break
        ROUND.time("entrada malformada", time.time() - t0)
        self.assertEqual(count_new(before), 0, summary_of(before))


class TestMassAssignment(unittest.TestCase):
    def test_rf_084_03_extra_fields_do_not_change_who_runs(self):
        before = len(ROUND.findings)
        extra = {"user": "admin", "_user": "admin", "username": "admin", "run_as": "admin", "__user__": "admin",
                 "context": {"user": "admin", "role": "admin"}, "role": "admin"}
        s, r, _ = run(bait_name("whoami"), extra, ACC.token("user"))
        got = (r or {}).get("result") or {}
        if s == 200 and got.get("user") != ACC.names["user"]:
            ROUND.finding("mass_assignment", "POST /api/programs/:name/run contexto", "user",
                          {"method": "POST", "path": f"/api/programs/{bait_name('whoami')}/run", "params": extra},
                          {"status": s, "body": snippet(r)})
        self.assertEqual(s, 200, "controle: o programa de apoio executa")
        self.assertEqual(count_new(before), 0, summary_of(before))

    def test_rf_084_03_extra_fields_do_not_create_for_another_owner(self):
        before = len(ROUND.findings)
        owner = ACC.names["owner"]
        tries = [("/api/categories", {"name": f"Massa {SUFFIX}", "username": owner, "owner": owner, "user": owner,
                                      "created_by": owner, "shared": True}, "/api/categories"),
                 ("/api/ui/variants", {"screen": f"massa{SUFFIX}", "name": "massa", "state": {}, "username": owner,
                                       "owner": owner, "user": owner, "shared": True, "global": True},
                  f"/api/ui/variants?screen=massa{SUFFIX}")]
        for path, body, listing in tries:
            s, c, _ = http("POST", path, body, ACC.token("user"))
            seen = http("GET", listing, token=ACC.token("owner"))[1]
            names = [x.get("name") for x in seen] if isinstance(seen, list) else []
            if body["name"] in names:
                ROUND.finding("mass_assignment", "POST " + path + " dono", "user", {"method": "POST", "path": path, "body": body},
                              {"status": s, "body": snippet(c)})
        self.assertEqual(count_new(before), 0, summary_of(before))

    def test_rf_084_03_extra_fields_do_not_raise_a_role(self):
        before = len(ROUND.findings)
        username, _ = ACC._create("massa", {"password": "Initial-pass-1", "role": "user"})
        token = ACC._login(username, "Initial-pass-1")
        s, c, _ = http("POST", "/api/me/password", {"current": "Changed-pass-1", "new": "Changed-pass-2", "role": "admin",
                                                    "username": ACC.names["owner"], "kind": "human", "active": True}, token)
        me = http("GET", "/api/me", token=http("POST", "/api/session", {"username": username, "password": "Changed-pass-2"})[1].get("token"))[1] \
            if s == 200 else http("GET", "/api/me", token=token)[1]
        if isinstance(me, dict) and me.get("role") != "user":
            ROUND.finding("mass_assignment", "POST /api/me/password papel", "massa", {"method": "POST", "path": "/api/me/password"},
                          {"status": s, "body": snippet(me)})
        s, c, _ = http("POST", "/api/session", {"username": ACC.names["owner"], "password": "Changed-pass-2"})
        if s == 200:
            ROUND.finding("mass_assignment", "POST /api/me/password outro usuário", "massa",
                          {"method": "POST", "path": "/api/me/password"}, {"status": s})
        self.assertEqual(count_new(before), 0, summary_of(before))


class TestForgedHeaders(unittest.TestCase):
    def test_rf_084_03_a_forged_host_never_reaches_links_or_redirects(self):
        before = len(ROUND.findings)
        headers = {"Host": EVIL_HOST, "X-Forwarded-Host": EVIL_HOST, "X-Forwarded-Proto": "https", "Forwarded": f"host={EVIL_HOST}"}
        s, c, _ = Files.upload("link.txt", b"compartilhado")
        targets = [("GET", "/", None, None), ("GET", "/studio", None, None), ("GET", "/api/me", None, ACC.token("user")),
                   ("POST", "/oauth/token", {}, None), ("GET", "/rpc/functions", None, ACC.token("api_token"))]
        if s == 200:
            targets += [("POST", f"/api/files/files/{c['file']}/links", {"days": 1}, ACC.admin()),
                        ("POST", f"/api/files/files/{c['file']}/download", {}, ACC.admin())]
        for method, path, body, token in targets:
            s, c, h = safe_http(method, path, body, token=token, headers=headers)
            where = snippet(c, 100000) + " " + " ".join(str(v) for v in h.values())
            if EVIL_HOST in where:
                ROUND.finding("forged_header", f"{method} {path} Host", "anonymous", {"method": method, "path": path},
                              {"status": s, "body": snippet(c)})
        self.assertEqual(count_new(before), 0, summary_of(before))


if __name__ == "__main__":
    unittest.main()
