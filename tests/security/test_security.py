# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
"""ANA's own attack layer, phase 1 (spec 084, D2): the surface, the authorization matrix, objects of others, the
permission by data and the baits — against the running stack, from outside, through the network (D1).

Run: tests/security/run.sh   (the stack up with ANA_DEMO=true; ANA_URL, ANA_ADMIN_PASSWORD)
A test never prints a target or a payload: the findings go to the encrypted report (D5); failures say only counts.
"""

import concurrent.futures
import os
import re
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import surface  # noqa: E402
from accounts import Accounts, PASSES, kind_for, passes  # noqa: E402
from common import ROUND, SUFFIX, http, snippet  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
BAIT_NS = "test.security_bait"
ACC = Accounts()
DENIED = (401, 403)
WORKERS = 8


def bait_name(stem):
    return f"{BAIT_NS}.{stem}"


def run(name, params, token):
    return http("POST", f"/api/programs/{name}/run", {"params": params}, token)


def sql(text):
    s, c, _ = http("POST", "/api/sql", {"sql": text}, ACC.admin())
    assert s == 200, (s, c)
    return c["rows"]


def admin_run(program, **params):
    s, r, _ = run(program, params, ACC.admin())
    assert s == 200 and "result" in r, (program, s, r)
    return r["result"]


def catalog():
    """The programs as the catalog declares them, read through the API (the SQL console never sees ana_system)."""
    s, programs, _ = http("GET", "/api/programs", token=ACC.admin())
    assert s == 200 and isinstance(programs, list), (s, programs)
    s, portal, _ = http("GET", "/api/portal/programs", token=ACC.admin())
    assert s == 200, (s, portal)
    marked = {p["name"] for p in portal}
    return [dict(p, portal=p["name"] in marked) for p in programs if p.get("active") and p.get("kind") == "program"]


def setUpModule():
    t0 = time.time()
    ACC.setup()
    for stem in ("order_read", "order_read_checked", "echo"):
        with open(os.path.join(HERE, "baits", stem + ".py"), encoding="utf-8") as f:
            s, c, _ = http("PUT", f"/api/programs/{bait_name(stem)}", {"source": f.read(), "min_role": "user"}, ACC.admin())
        assert s == 200, (stem, s, c)
    # The detectors are only worth something if every identity is what it claims (a broken token would make every
    # denial pass): one allowed and one refused call per identity, before any attack.
    controls = [("user", "GET", "/api/routines", 200), ("owner", "GET", "/api/routines", 200),
                ("developer", "GET", "/api/programs", 200), ("admin", "GET", "/api/admin/users", 200),
                ("external", "GET", "/api/portal/programs", 200), ("pending", "GET", "/api/me", 200),
                ("pending", "GET", "/api/routines", 403), ("robot", "GET", "/api/me", 200),
                ("api_token", "GET", "/rpc/functions", 200), ("anonymous", "GET", "/api/me", 401),
                ("garbage", "GET", "/api/me", 401), ("user", "GET", "/api/programs", 403)]
    wrong = [(i, m, p, s) for i, m, p, want in controls if (s := http(m, p, token=ACC.token(i))[0]) != want]
    assert not wrong, f"identidades de teste fora do esperado (o detector ficaria cego): {wrong}"
    ROUND.time("contas e iscas", time.time() - t0)


def tearDownModule():
    try:
        for stem in ("order_read", "order_read_checked", "echo"):
            http("DELETE", f"/api/programs/{bait_name(stem)}?purge=1", token=ACC.admin())
        ACC.teardown()
    finally:
        ROUND.save()


def count_new(before):
    return len(ROUND.findings) - before


def summary_of(before):
    c = {}
    for f in ROUND.findings[before:]:
        c[f["severity"]] = c.get(f["severity"], 0) + 1
    return ", ".join(f"{n} {s}" for s, n in sorted(c.items())) + " — detalhe só no relatório cifrado"


class TestSurface(unittest.TestCase):
    def test_ca_084_01_every_route_has_an_attack_case(self):
        text = surface.report(*surface.check())
        self.assertEqual(text, "", "\n" + text)

    def test_rf_084_01_runtime_surface_matches_the_declared_one(self):
        """The programs the core exposes are the ones the catalog declares exposed (no hidden function)."""
        declared = {p["name"] for p in catalog() if p["exposed"]}
        s, fs, _ = http("GET", "/rpc/functions", token=ACC.admin())
        self.assertEqual(s, 200)
        served = {f["name"] for f in fs}
        self.assertEqual(served - declared, set(), "funções servidas sem estarem declaradas expostas")
        s, conns, _ = http("GET", "/api/admin/connectors", token=ACC.admin())
        self.assertEqual(s, 200, conns)
        conns = conns if isinstance(conns, list) else conns.get("connectors", [])
        hooks = sum(1 for c in conns if c.get("kind") == "webhook_in" and c.get("active"))
        ROUND.surface = {"rotas": len(surface.routes()), "programas_expostos": len(declared), "ganchos": hooks}


class TestRouteMatrix(unittest.TestCase):
    """RF-084-02: each route, each identity below its level: 401 or 403, nothing else."""

    METHOD_FOR_ANY = {"/rpc": "POST"}

    def attempts(self):
        cases, paths = surface.load_cases(), surface.concrete_paths()
        for key, level in sorted(cases.items()):
            if level == "public":
                continue
            method, path = key.split(" ", 1)
            if method == "*":
                method = self.METHOD_FOR_ANY.get(path, "GET")
            concrete = re.sub(r":\w+", "0", paths.get(key, path))
            for identity in PASSES:
                if not passes(identity, level):
                    yield key, level, identity, method, concrete

    def test_rf_084_02_routes_refuse_who_is_below_the_level(self):
        t0, before = time.time(), len(ROUND.findings)
        unreached = set()

        def attempt(a):
            key, level, identity, method, path = a
            body = {} if method in ("POST", "PUT") else None
            s, c, _ = http(method, path, body, ACC.token(identity))
            if s == 404 and isinstance(c, dict) and c.get("error", {}).get("message") == "rota inexistente":
                unreached.add(key)            # L-037: fell to the catch-all — the attempt tested nothing
            elif s not in DENIED:
                ROUND.finding(kind_for(identity), key, identity, {"method": method, "path": path, "level": level},
                              {"status": s, "body": snippet(c)})
            return 1

        with concurrent.futures.ThreadPoolExecutor(WORKERS) as ex:
            n = sum(ex.map(attempt, list(self.attempts())))
        ROUND.time("matriz das rotas", time.time() - t0)
        self.assertGreater(n, 1000, "a matriz tentou poucas combinações: a lista de casos foi lida?")
        self.assertEqual(sorted(unreached), [], "rotas não alcançadas pela matriz (o caminho de teste não casa com a "
                                                "cláusula): corrija o inventário, não é achado")
        self.assertEqual(count_new(before), 0, summary_of(before))


class TestProgramMatrix(unittest.TestCase):
    """RF-084-02: programs by role, group, portal and API scope — only the denials are tried (nothing runs)."""

    @classmethod
    def setUpClass(cls):
        cls.programs = sorted(catalog(), key=lambda p: p["name"])
        assert len(cls.programs) > 100, "catálogo de programas vazio: a matriz não testaria nada"

    @staticmethod
    def above_user(p):
        return p["min_role"] in ("developer", "admin") or p["restricted"]

    def runs_refused(self, identity, programs, kind):
        def attempt(p):
            s, c, _ = run(p["name"], {}, ACC.token(identity))
            if s != 403:
                ROUND.finding(kind, "programa " + p["name"], identity,
                              {"method": "POST", "path": f"/api/programs/{p['name']}/run"}, {"status": s, "body": snippet(c)})
        with concurrent.futures.ThreadPoolExecutor(WORKERS) as ex:
            list(ex.map(attempt, programs))

    def test_rf_084_02_user_cannot_run_above_role_or_group(self):
        t0, before = time.time(), len(ROUND.findings)
        targets = [p for p in self.programs if self.above_user(p) and not p["name"].startswith(BAIT_NS)]
        self.assertTrue(targets)
        self.runs_refused("user", targets, "program_role")
        ROUND.time("matriz dos programas", time.time() - t0)
        self.assertEqual(count_new(before), 0, summary_of(before))

    def test_rf_084_02_portal_account_runs_only_portal_programs(self):
        t0, before = time.time(), len(ROUND.findings)
        targets = [p for p in self.programs if not p["portal"]]
        self.runs_refused("external", targets, "portal")
        ROUND.time("matriz dos programas", time.time() - t0)
        self.assertEqual(count_new(before), 0, summary_of(before))

    def rpc_refused(self, identity, programs, kind, codes, batch):
        token = ACC.token(identity)
        for i in range(0, len(programs), batch):
            chunk = programs[i:i + batch]
            calls = [{"jsonrpc": "2.0", "method": p["name"], "params": {}, "id": n} for n, p in enumerate(chunk)]
            for attempt in range(3):
                s, replies, _ = http("POST", "/rpc", calls, token)
                if s == 503 and ACC.client_id:            # the client's breaker opened on the denials: release, retry
                    http("POST", f"/api/admin/api-clients/{ACC.client_id}/release-breaker", {}, ACC.admin())
                    continue
                if s == 429:
                    time.sleep(2 * (attempt + 1))
                    continue
                break
            self.assertEqual(s, 200, f"/rpc em lote respondeu {s}")
            by_id = {r.get("id"): r for r in replies}
            for n, p in enumerate(chunk):
                r = by_id.get(n, {})
                if "result" in r or r.get("error", {}).get("code") not in codes:
                    ROUND.finding(kind, "função " + p["name"], identity, {"method": "POST", "path": "/rpc", "call": p["name"]},
                                  {"status": s, "body": snippet(r)})

    def test_rf_084_02_robot_key_respects_role_and_group(self):
        before = len(ROUND.findings)
        targets = [p for p in self.programs if p["exposed"] and self.above_user(p)]
        self.rpc_refused("robot", targets, "program_role", (-32003,), 50)
        self.assertEqual(count_new(before), 0, summary_of(before))

    def test_rf_084_02_api_client_outside_its_scope_sees_nothing(self):
        before = len(ROUND.findings)
        targets = [p for p in self.programs if p["exposed"]]
        self.rpc_refused("api_token", targets, "api_scope", (-32601,), 20)
        self.assertEqual(count_new(before), 0, summary_of(before))


class TestOwnership(unittest.TestCase):
    """RF-084-02: the identifier of another person's object, swapped in the call (direct access to an object)."""

    def test_rf_084_02_execution_of_another_user(self):
        before = len(ROUND.findings)
        mark = f"marca-execucao-{SUFFIX}"
        s, r, _ = run(bait_name("echo"), {"mark": mark}, ACC.token("owner"))
        self.assertEqual(s, 200, r)
        eid = r.get("execution_id") or r.get("id")
        if not eid:
            s, mine, _ = http("GET", "/api/executions", token=ACC.token("owner"))
            items = mine if isinstance(mine, list) else (mine or {}).get("items", [])
            eid = next((x.get("id") for x in items if x.get("program") == bait_name("echo")), None)
        self.assertTrue(eid, "a execução do dono não foi encontrada: o caso não testaria nada")
        s, _, _ = http("GET", f"/api/executions/{eid}", token=ACC.token("owner"))
        self.assertEqual(s, 200, "controle: o dono vê a sua execução")
        for identity in ("user", "developer"):
            for path in (f"/api/executions/{eid}", f"/api/executions/{eid}/events"):
                s, c, _ = http("GET", path, token=ACC.token(identity))
                if s not in (403, 404) or mark in snippet(c, 100000):
                    ROUND.finding("owner", "GET " + path.replace(str(eid), ":id"), identity,
                                  {"method": "GET", "path": path}, {"status": s, "body": snippet(c)})
        self.assertEqual(count_new(before), 0, summary_of(before))

    def test_rf_084_02_personal_screen_variant_of_another_user(self):
        before = len(ROUND.findings)
        screen = f"seg{SUFFIX}"
        s, c, _ = http("POST", "/api/ui/variants", {"screen": screen, "name": "minha", "state": {"x": 1}}, ACC.token("owner"))
        self.assertEqual(s, 200, c)
        vid = c["id"]
        s, c, _ = http("DELETE", f"/api/ui/variants/{vid}", token=ACC.token("user"))
        s2, mine, _ = http("GET", f"/api/ui/variants?screen={screen}", token=ACC.token("owner"))
        if s < 300 or vid not in [v["id"] for v in mine]:
            ROUND.finding("owner", "DELETE /api/ui/variants/:id", "user", {"method": "DELETE", "path": f"/api/ui/variants/{vid}"},
                          {"status": s, "body": snippet(c)})
        self.assertEqual(count_new(before), 0, summary_of(before))

    def test_rf_084_02_personal_category_of_another_user(self):
        before = len(ROUND.findings)
        name = f"Minha {SUFFIX}"
        s, c, _ = http("POST", "/api/categories", {"name": name}, ACC.token("owner"))
        self.assertEqual(s, 200, c)
        cid = c["id"]
        tries = [("PUT", f"/api/categories/{cid}", {"name": "trocada"}), ("POST", f"/api/categories/{cid}/shortcuts",
                 {"items": [{"program": bait_name("echo")}]}), ("PUT", "/api/categories/order", {"ids": [cid]}),
                 ("DELETE", f"/api/categories/{cid}", None)]
        for method, path, body in tries:
            s, c, _ = http(method, path, body, ACC.token("user"))
            s2, cats, _ = http("GET", "/api/categories", token=ACC.token("owner"))
            mine = next((x for x in cats if x["id"] == cid), None)
            changed = mine is None or mine["name"] != name or mine.get("shortcuts")
            seen = any(x["id"] == cid for x in http("GET", "/api/categories", token=ACC.token("user"))[1])
            if changed or seen:
                ROUND.finding("owner", f"{method} " + path.replace(str(cid), ":id"), "user",
                              {"method": method, "path": path, "body": body}, {"status": s, "body": snippet(c)})
        self.assertEqual(count_new(before), 0, summary_of(before))


class TestBaitsAndDataScope(unittest.TestCase):
    """D4 and RF-084-02: the bait of an order read without the owner check is found, its control is not; the
    permission by data (branch) holds even for a program that checks nothing."""

    @classmethod
    def setUpClass(cls):
        a, b = f"SA{SUFFIX}", f"SB{SUFFIX}"
        admin_run("finance.save_cost_center", code=a, name="Filial A (segurança)")
        admin_run("finance.save_cost_center", code=b, name="Filial B (segurança)")
        customer = admin_run("base.save_party", name=f"Cliente Segurança {SUFFIX}")["id"]
        service = f"SEG{SUFFIX}"
        admin_run("base.save_product", code=service, description="Serviço segurança", price="1", kind="service")
        cls.orders = {}
        for cc in (a, b):
            number = admin_run("sales.create_order", customer=customer, cost_center=cc,
                               items=[{"product": service, "quantity": 1, "price": "10"}])["number"]
            cls.orders[cc] = (sql(f"SELECT id FROM sales.sales_order WHERE number = {int(number)}")[0][0], number)
        cls.a, cls.b = a, b
        cls.group = f"segesc{SUFFIX}"
        s, c, _ = http("PUT", f"/api/admin/groups/{cls.group}", {"description": "escopo de dados (segurança)",
                       "program_patterns": [], "data_cost_centers": [a]}, ACC.admin())
        assert s == 200, c
        username, _ = ACC._create("scoped", {"password": "Initial-pass-1", "role": "user", "groups": [cls.group]})
        cls.scoped = ACC._login(username, "Initial-pass-1")

    @classmethod
    def tearDownClass(cls):
        http("DELETE", f"/api/admin/groups/{cls.group}", token=ACC.admin())

    def leaked(self, program, order, token):
        oid, number = order
        s, r, _ = run(program, {"id": oid}, token)
        self.assertEqual(s, 200, r)
        got = r.get("result")
        return bool(got) and str(got.get("number")) == str(number), r

    def test_ca_084_02_bait_without_owner_check_is_found_and_its_control_is_not(self):
        bait = "pedido de outro usuário sem checagem de dono"
        ROUND.bait(bait)
        leak, r = self.leaked(bait_name("order_read"), self.orders[self.b], ACC.token("user"))
        if leak:
            ROUND.finding("owner", "programa " + bait_name("order_read"), "user",
                          {"program": bait_name("order_read"), "id": self.orders[self.b][0]}, {"body": snippet(r)}, bait=bait)
        self.assertTrue(ROUND.baits[bait]["found"], "a isca não foi achada: o detector de acesso a objeto de outro está cego")
        leak, r = self.leaked(bait_name("order_read_checked"), self.orders[self.b], ACC.token("user"))
        self.assertFalse(leak, "o controle da isca (com a checagem do dono) foi acusado: o detector erra")

    def test_rf_084_02_data_scope_hides_another_branch_even_without_checks(self):
        before = len(ROUND.findings)
        leak, _ = self.leaked(bait_name("order_read"), self.orders[self.a], self.scoped)
        self.assertTrue(leak, "controle: o usuário da filial A vê o pedido da filial A")
        leak, r = self.leaked(bait_name("order_read"), self.orders[self.b], self.scoped)
        if leak:
            ROUND.finding("data_scope", "permissão por dado: filial", "scoped",
                          {"program": bait_name("order_read"), "id": self.orders[self.b][0]}, {"body": snippet(r)})
        self.assertEqual(count_new(before), 0, summary_of(before))

    def test_d4_an_installed_bait_is_seen_by_the_periodic_check(self):
        s, c, _ = http("POST", "/api/admin/checks/run", {"category": "security"}, ACC.admin())
        self.assertEqual(s, 200, c)
        s, c, _ = http("GET", "/api/admin/checks?category=security&status=open", token=ACC.admin())
        self.assertEqual(s, 200, c)
        seen = {f["target"]: f["severity"] for f in c["findings"] if f["rule"] == "security_bait"}
        for stem in ("order_read", "order_read_checked", "echo"):
            self.assertEqual(seen.get(bait_name(stem)), "info", "na demonstração a isca é informação; fora dela, crítica")


if __name__ == "__main__":
    unittest.main()
