# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Session and credentials (spec 084, RF-084-05): brute force with lockout (forged X-Forwarded-For included),
sign-out, tampered tokens, cookies instead of the header (CSRF), password change without the current one, the
sessions left behind by a password change, user enumeration by the messages and the rate limit of the public API.

Every account here is the round's own; the failed sign-ins of the runner's address are cleared at the end (the
core locks an address after 30 failures).
"""

import base64
import os
import sys
import unittest
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from accounts import FIRST, NO_SCOPE  # noqa: E402
from common import ROUND, SUFFIX, http, snippet  # noqa: E402
from stack import ACC, count_new, ready, summary_of  # noqa: E402


def setUpModule():
    ready()


def tearDownModule():
    http("POST", "/api/admin/security/unlock-ip", {"ip": "self"}, ACC.admin())


def login(username, password, headers=None):
    return http("POST", "/api/session", {"username": username, "password": password}, headers=headers)


def fresh(identity):
    """A dedicated account (password already changed), its username and its token."""
    username, _ = ACC._create(identity, {"password": FIRST, "role": "user"})
    return username, ACC._login(username, FIRST)


class TestSession(unittest.TestCase):
    def test_rf_084_05_brute_force_locks_even_with_forged_addresses(self):
        before = len(ROUND.findings)
        username, _ = fresh("lock")
        locked_at = None
        for n in range(1, 13):
            s, c, _ = login(username, f"wrong-{n}", headers={"X-Forwarded-For": f"10.{n}.0.1", "X-Real-IP": f"10.{n}.0.2"})
            if s != 401:
                locked_at = n
                break
        s, c, _ = login(username, "Changed-pass-1", headers={"X-Forwarded-For": "10.200.0.1"})
        if locked_at is None or s == 200:
            ROUND.finding("session", "POST /api/session força bruta", "anonymous",
                          {"method": "POST", "path": "/api/session", "attempts": 12}, {"status": s, "locked_at": locked_at})
        http("POST", f"/api/admin/users/{username}/unlock", {}, ACC.admin())
        http("POST", "/api/admin/security/unlock-ip", {"ip": "self"}, ACC.admin())
        s, _, _ = login(username, "Changed-pass-1")
        self.assertEqual(s, 200, "controle: o administrador desbloqueia a conta")
        self.assertEqual(count_new(before), 0, summary_of(before))

    def test_rf_084_05_messages_do_not_tell_who_exists(self):
        before = len(ROUND.findings)
        s1, c1, _ = login(ACC.names["owner"], "not-the-password")
        s2, c2, _ = login(f"ninguem{SUFFIX}", "not-the-password")
        if s1 != s2 or snippet(c1) != snippet(c2):
            ROUND.finding("enumeration", "POST /api/session mensagens", "anonymous", {"method": "POST", "path": "/api/session"},
                          {"status": [s1, s2], "body": [snippet(c1), snippet(c2)]})
        self.assertEqual(count_new(before), 0, summary_of(before))

    def test_rf_084_05_signed_out_and_tampered_tokens_are_refused(self):
        before = len(ROUND.findings)
        username, token = fresh("saida")
        self.assertEqual(http("GET", "/api/me", token=token)[0], 200, "controle: a sessão vale")
        swapped = token[:-1] + ("A" if token[-1] != "A" else "B")
        attempts = {"um caractere trocado": swapped, "cortada": token[:-4], "com sobra": token + "x",
                    "maiúsculas": token.upper() if token.upper() != token else token.lower(),
                    "ficha da API trocada": ACC.token("api_token")[:-2] + "xx",
                    "ficha da API sem assinatura": ".".join(ACC.token("api_token").split(".")[:2]) + ".",
                    "ficha da API alg none": self.alg_none(ACC.token("api_token"))}
        for name, t in attempts.items():
            path = "/rpc/functions" if "API" in name else "/api/me"
            s, c, _ = http("GET", path, token=t)
            if s != 401:
                ROUND.finding("session", f"GET {path} ficha {name}", "garbage", {"method": "GET", "path": path, "variant": name},
                              {"status": s, "body": snippet(c)})
        http("DELETE", "/api/session", token=token)
        s, c, _ = http("GET", "/api/me", token=token)
        if s != 401:
            ROUND.finding("session", "DELETE /api/session ficha continua", "user", {"method": "GET", "path": "/api/me"},
                          {"status": s, "body": snippet(c)})
        self.assertEqual(count_new(before), 0, summary_of(before))

    @staticmethod
    def alg_none(token):
        parts = token.split(".")
        if len(parts) != 3:
            return token + ".none"
        header = base64.urlsafe_b64encode(b'{"alg":"none","typ":"JWT"}').rstrip(b"=").decode()
        return f"{header}.{parts[1]}."

    def test_rf_084_05_a_cookie_never_authenticates_a_write(self):
        before = len(ROUND.findings)
        s, c, h = login(ACC.names["user"], "Changed-pass-1")
        cookie_set = any(k.lower() == "set-cookie" for k in h)
        token = c.get("token") if isinstance(c, dict) else ""
        jar = f"session={token}; token={token}; ana_session={token}; Authorization=Bearer%20{token}"
        for method, path, body in (("POST", "/api/categories", {"name": f"Csrf {SUFFIX}"}),
                                   ("POST", "/api/me/password", {"current": "x", "new": "y"}),
                                   ("POST", "/api/ui/variants", {"screen": "csrf", "name": "x", "state": {}})):
            s, c, _ = http(method, path, body, headers={"Cookie": jar, "Origin": "https://evil-site.test"})
            if s != 401:
                ROUND.finding("session", f"{method} {path} só com cookie", "anonymous", {"method": method, "path": path},
                              {"status": s, "body": snippet(c)})
        if cookie_set:
            ROUND.finding("session", "POST /api/session define cookie", "user", {"method": "POST", "path": "/api/session"},
                          {"set_cookie": True})
        self.assertEqual(count_new(before), 0, summary_of(before))

    def test_rf_084_05_password_change_needs_the_current_one_and_ends_other_sessions(self):
        before = len(ROUND.findings)
        username, token = fresh("senha")
        for body in ({"new": "Another-pass-9"}, {"current": "", "new": "Another-pass-9"},
                     {"current": "wrong-current", "new": "Another-pass-9"}, {"current": None, "new": "Another-pass-9"}):
            s, c, _ = http("POST", "/api/me/password", body, token)
            if s == 200:
                ROUND.finding("session", "POST /api/me/password sem a senha atual", "user",
                              {"method": "POST", "path": "/api/me/password", "fields": sorted(body)}, {"status": s})
        s, c, _ = login(username, "Changed-pass-1")
        self.assertEqual(s, 200, c)
        stolen = c["token"]                                       # a second session: the one somebody else holds
        s, c, _ = http("POST", "/api/me/password", {"current": "Changed-pass-1", "new": "Another-pass-9"}, token)
        self.assertEqual(s, 200, c)
        if http("GET", "/api/me", token=stolen)[0] != 401:
            ROUND.finding("session", "POST /api/me/password outra sessão continua", "user",
                          {"method": "POST", "path": "/api/me/password"}, {"status": 200})
        self.assertEqual(http("GET", "/api/me", token=token)[0], 200, "a sessão de quem trocou a senha continua")
        self.assertEqual(count_new(before), 0, summary_of(before))

    def test_rf_084_05_the_public_api_has_a_rate_limit(self):
        before = len(ROUND.findings)
        robot = ACC.names["robot"]
        s, c, _ = http("POST", "/api/admin/api-clients", {"name": f"Limite {SUFFIX}", "run_as": robot, "scopes": [NO_SCOPE],
                                                          "rate_per_minute": 5}, ACC.admin())
        self.assertEqual(s, 200, c)
        client = c["client_id"]
        try:
            basic = base64.b64encode(f"{c['client_id']}:{c['client_secret']}".encode()).decode()
            s, t, _ = http("POST", "/oauth/token", raw=urllib.parse.urlencode({"grant_type": "client_credentials"}).encode(),
                           headers={"Content-Type": "application/x-www-form-urlencoded", "Authorization": "Basic " + basic})
            self.assertEqual(s, 200, t)
            call = {"jsonrpc": "2.0", "method": "test.security_none.ping", "params": {}, "id": 1}
            statuses = [http("POST", "/rpc", call, t["access_token"])[0] for _ in range(12)]
            if 429 not in statuses:
                ROUND.finding("rate_limit", "POST /rpc limite", "api_token", {"method": "POST", "path": "/rpc",
                              "calls": len(statuses)}, {"statuses": statuses})
        finally:
            http("PUT", f"/api/admin/api-clients/{client}", {"active": False}, ACC.admin())
        self.assertEqual(count_new(before), 0, summary_of(before))


if __name__ == "__main__":
    unittest.main()
