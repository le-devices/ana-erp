# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The test accounts of a round (spec 084, RF-084-02): one per role, two owners, a portal account, a robot, a client
of the public API and a session that still has to change its password. Created through the API at the start of the
round, deactivated at the end: nothing is created behind the core's back.
"""

import base64
import urllib.parse

from common import ADMIN_PASSWORD, SUFFIX, http

FIRST, CHANGED = "Initial-pass-1", "Changed-pass-1"
NO_SCOPE = "test.security_none.*"

# Who passes each level of tests/security/cases/routes.json (public: everyone; team: the administrator — the test
# accounts are in no group of the technical policies).
PASSES = {
    "anonymous": set(),
    "garbage": set(),
    "pending": {"internal", "session"},
    "external": {"session", "portal"},
    "user": {"internal", "session", "portal", "user", "rpc"},
    "owner": {"internal", "session", "portal", "user", "rpc"},
    "robot": {"internal", "session", "portal", "user", "rpc"},
    "developer": {"internal", "session", "portal", "user", "rpc", "developer"},
    "admin": {"internal", "session", "portal", "user", "rpc", "developer", "admin", "team"},
    "api_token": {"rpc"},
}
# The kind of finding when an identity gets past a level it should not.
KIND = {"anonymous": "anonymous", "garbage": "anonymous", "pending": "pending_password", "external": "portal",
        "api_token": "api_scope"}


class Accounts:
    def __init__(self):
        self.tokens = {"anonymous": None, "garbage": "ana_forged_" + SUFFIX + "x" * 20}
        self.names = {}
        self.users = []
        self.client_id = None
        # Everything secret the round handed to the core: searched in the core's log at the end (RF-084-07).
        self.secrets = {FIRST, CHANGED}

    def admin(self):
        if "admin" not in self.tokens:
            s, c, _ = http("POST", "/api/session", {"username": "admin", "password": ADMIN_PASSWORD})
            assert s == 200, (s, c)
            self.tokens["admin"] = c["token"]
            self.names["admin"] = "admin"
        return self.tokens["admin"]

    def _create(self, identity, body):
        username = f"sec{identity[:5]}{SUFFIX}"
        s, c, _ = http("POST", "/api/admin/users", {"username": username, **body}, self.admin())
        assert s == 200, (identity, s, c)
        self.users.append(username)
        self.names[identity] = username
        # The round lifts the quotas of its accounts: a denial must never be mistaken for a quota (spec 012).
        http("PUT", f"/api/admin/quotas/{username}", {"max_concurrent": 0, "runs_per_minute": 0}, self.admin())
        return username, c

    def _login(self, username, password, change=True):
        s, c, _ = http("POST", "/api/session", {"username": username, "password": password})
        assert s == 200, (username, s, c)
        token = c["token"]
        if change:
            s, c, _ = http("POST", "/api/me/password", {"current": password, "new": CHANGED}, token)
            assert s == 200, (username, s, c)
        return token

    def setup(self):
        self.admin()
        for identity, role in (("user", "user"), ("owner", "user"), ("developer", "developer")):
            u, _ = self._create(identity, {"password": FIRST, "role": role})
            self.tokens[identity] = self._login(u, FIRST)
        u, _ = self._create("pending", {"password": FIRST, "role": "user"})
        self.tokens["pending"] = self._login(u, FIRST, change=False)
        s, c, _ = http("POST", "/api/sql", {"sql": "SELECT id FROM base.party WHERE active ORDER BY id LIMIT 1"}, self.admin())
        assert s == 200 and c["rows"], (s, c)
        u, _ = self._create("external", {"password": FIRST, "role": "external", "party_id": c["rows"][0][0]})
        self.tokens["external"] = self._login(u, FIRST)
        robot, _ = self._create("robot", {"kind": "robot", "role": "user"})
        s, c, _ = http("POST", f"/api/admin/users/{robot}/keys", {"name": "teste de segurança"}, self.admin())
        assert s == 200, (s, c)
        self.tokens["robot"] = c["key"]
        s, c, _ = http("POST", "/api/admin/api-clients",
                       {"name": "Teste de segurança", "run_as": robot, "scopes": [NO_SCOPE]}, self.admin())
        assert s == 200, (s, c)
        self.client_id = c["client_id"]
        self.secrets.add(c["client_secret"])
        basic = base64.b64encode(f"{c['client_id']}:{c['client_secret']}".encode()).decode()
        s, t, _ = http("POST", "/oauth/token", raw=urllib.parse.urlencode({"grant_type": "client_credentials"}).encode(),
                       headers={"Content-Type": "application/x-www-form-urlencoded", "Authorization": "Basic " + basic})
        assert s == 200, (s, t)
        self.tokens["api_token"] = t["access_token"]

    def teardown(self):
        t = self.admin()
        if self.client_id:
            http("PUT", f"/api/admin/api-clients/{self.client_id}", {"active": False}, t)
        for u in self.users:
            http("PUT", f"/api/admin/quotas/{u}", {"max_concurrent": None, "runs_per_minute": None}, t)
            http("PUT", f"/api/admin/users/{u}", {"active": False}, t)
        http("POST", "/api/admin/security/unlock-ip", {"ip": "self"}, t)

    def token(self, identity):
        return self.tokens[identity]


def passes(identity, level):
    return level == "public" or level in PASSES[identity]


def kind_for(identity):
    return KIND.get(identity, "privilege")
