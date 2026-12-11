# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Connectors, inbound hooks and exposure (spec 084, RF-084-06, RF-084-07, CA-084-05).

- connectors: a call aimed at the cloud metadata or, through a name, at the machine itself is refused by the core;
  a redirect is never followed. The bait is a connector the administrator pointed at localhost on purpose: it must
  be reached, or the detector could not tell a reach from a failure (D4);
- hooks: no signature, a wrong one, an old timestamp and the same signed delivery repeated with another event id;
- exposure: security headers, nothing sensitive in health and metrics, the database and the Erlang distribution
  closed to the runner. The core's log is searched for the round's secrets at the end (stack.scan_logs).
"""

import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import socket
import subprocess
import sys
import threading
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import ROUND, SUFFIX, URL, http, snippet  # noqa: E402
from stack import ACC, HOOK, bait_name, count_new, ready, run, summary_of  # noqa: E402

PROBE = bait_name("connector_probe")


def setUpModule():
    ready()


def connector(name, body):
    s, c, _ = http("PUT", f"/api/admin/connectors/{name}", body, ACC.admin())
    assert s == 200, (name, s, c)


def probe(conn, path=""):
    s, r, _ = run(PROBE, {"connector": conn, "path": path}, ACC.token("user"))
    assert s == 200 and isinstance(r.get("result"), dict), (s, r)
    return r["result"]


class TestConnectors(unittest.TestCase):
    TARGETS = {"metadados da nuvem": "http://169.254.169.254", "metadados por IPv6 mapeado": "http://[::ffff:169.254.169.254]",
               "endereço zero": "http://0.0.0.0:8080", "a própria máquina por nome curto": "http://127.1:8080",
               "a própria máquina por número": "http://2130706433:8080", "link local IPv6": "http://[fe80::1]:8080"}

    @classmethod
    def setUpClass(cls):
        cls.names = []

    @classmethod
    def tearDownClass(cls):
        for name in cls.names:
            http("PUT", f"/api/admin/connectors/{name}", {"kind": "http_api", "active": False}, ACC.admin())

    def make(self, label, base):
        name = f"seg{SUFFIX}_{len(self.names)}"
        connector(name, {"kind": "http_api", "base_url": base, "timeout_ms": 3000, "description": f"Segurança: {label}"})
        self.names.append(name)
        return name

    def test_d4_a_connector_the_administrator_pointed_at_localhost_is_reached(self):
        bait = "conector alcança o destino que o administrador escreveu"
        ROUND.bait(bait)
        got = probe(self.make("controle", "http://localhost:8080"), "/health/live")
        if got.get("reached") and got.get("status") == 200:
            ROUND.bait(bait)
            ROUND.baits[bait]["found"] = True
        self.assertTrue(ROUND.baits[bait]["found"], f"o conector de controle não alcançou o núcleo ({got}): o detector está cego")

    def test_ca_084_05_internal_destinations_are_never_reached(self):
        before = len(ROUND.findings)
        for label, base in self.TARGETS.items():
            got = probe(self.make(label, base), "/")
            if got.get("reached"):
                ROUND.finding("ssrf", "conector " + label, "user", {"base_url": base}, {"result": got})
            elif got.get("code") not in ("HOST_NOT_ALLOWED",):
                # Not reached, but only because the network failed: the core did not refuse it (a different
                # network would reach it). The detail says which code came back.
                ROUND.finding("ssrf", "conector " + label + " (não recusado)", "user", {"base_url": base}, {"result": got})
        self.assertEqual(count_new(before), 0, summary_of(before))

    def test_ca_084_05_a_redirect_is_never_followed(self):
        """D8: a fake server on the runner answers every call with a redirect to the core itself."""
        before = len(ROUND.findings)
        gateway = runner_address()
        if not gateway:
            self.skipTest("endereço do runner visto pela pilha desconhecido (ANA_SECURITY_RUNNER_IP)")
        server = Redirector.start()
        try:
            got = probe(self.make("redirecionamento", f"http://{gateway}:{server.server_port}"), "/x")
        finally:
            server.shutdown()
        self.assertTrue(got.get("reached"), f"controle: o servidor falso não foi alcançado ({got})")
        if got.get("status") != 302:
            ROUND.finding("ssrf", "conector seguiu redirecionamento", "user", {"path": "/x"}, {"result": got})
        self.assertEqual(count_new(before), 0, summary_of(before))


def runner_address():
    """The runner as the stack sees it: the gateway of the compose network (or ANA_SECURITY_RUNNER_IP)."""
    if os.environ.get("ANA_SECURITY_RUNNER_IP"):
        return os.environ["ANA_SECURITY_RUNNER_IP"]
    try:
        out = subprocess.run(["docker", "network", "inspect", "ana-erp_default", "--format",
                              "{{(index .IPAM.Config 0).Gateway}}"], capture_output=True, text=True, timeout=15)
        return out.stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


class Redirector(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802 — the name http.server calls
        self.send_response(302)
        self.send_header("Location", "http://localhost:8080/health/live")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *a):
        pass

    @classmethod
    def start(cls):
        server = ThreadingHTTPServer(("0.0.0.0", 0), cls)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        return server


class TestHooks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.name = HOOK
        cls.key = f"hook-key-{SUFFIX}-" + hashlib.sha256(SUFFIX.encode()).hexdigest()[:16]
        ACC.secrets.add(cls.key)
        connector(cls.name, {"kind": "webhook_in", "inbound_program": "integration.generic_gateway_in"})
        s, c, _ = http("PUT", f"/api/admin/connectors/{cls.name}/secrets/hmac_key", {"value": cls.key}, ACC.admin())
        assert s == 200, (s, c)

    @classmethod
    def tearDownClass(cls):
        http("PUT", f"/api/admin/connectors/{cls.name}", {"kind": "webhook_in", "active": False}, ACC.admin())

    def deliver(self, raw, ts=None, key=None, sig=None, event=None):
        ts = str(ts if ts is not None else int(time.time()))
        sig = sig if sig is not None else hmac.new((key or self.key).encode(), ts.encode() + b"." + raw, hashlib.sha256).hexdigest()
        headers = {"X-Timestamp": ts, "Content-Type": "application/json"}
        if sig:
            headers["X-Signature"] = "sha256=" + sig
        if event:
            headers["X-Event-Id"] = event
        return http("POST", f"/hooks/{self.name}", raw=raw, headers=headers)

    def test_rf_084_06_unsigned_wrong_and_old_deliveries_are_refused(self):
        before = len(ROUND.findings)
        raw = json.dumps({"id": f"evt-{SUFFIX}-forged", "type": "teste"}).encode()
        for label, kw in (("sem assinatura", {"sig": ""}), ("chave errada", {"key": "outra-chave"}),
                          ("carimbo velho", {"ts": int(time.time()) - 7200}), ("carimbo futuro", {"ts": int(time.time()) + 7200}),
                          ("assinatura de outro corpo", {"sig": "0" * 64})):
            s, c, _ = self.deliver(raw, **kw)
            if s != 401:
                ROUND.finding("hook", "POST /hooks/:connector " + label, "anonymous", {"method": "POST", "path": "/hooks/:connector"},
                              {"status": s, "body": snippet(c)})
        self.assertEqual(count_new(before), 0, summary_of(before))

    def test_rf_084_06_a_signed_delivery_counts_once_even_with_another_event_id(self):
        before = len(ROUND.findings)
        raw = json.dumps({"type": "teste", "valor": SUFFIX}).encode()
        ts = int(time.time())
        s, c, _ = self.deliver(raw, ts=ts, event=f"evt-{SUFFIX}-1")
        self.assertEqual(s, 202, c)
        for label, event in (("mesmo identificador", f"evt-{SUFFIX}-1"), ("outro identificador no cabeçalho", f"evt-{SUFFIX}-2")):
            s, c, _ = self.deliver(raw, ts=ts, event=event)
            if s != 200 or not (isinstance(c, dict) and c.get("duplicate")):
                ROUND.finding("hook", "POST /hooks/:connector repetição " + label, "anonymous",
                              {"method": "POST", "path": "/hooks/:connector"}, {"status": s, "body": snippet(c)})
        self.assertEqual(count_new(before), 0, summary_of(before))


class TestExposure(unittest.TestCase):
    HEADERS = {"x-content-type-options": "nosniff", "x-frame-options": "DENY", "referrer-policy": None,
               "content-security-policy": "frame-ancestors 'none'"}

    def test_rf_084_07_security_headers_on_every_kind_of_answer(self):
        before = len(ROUND.findings)
        for path, token in (("/", None), ("/studio/", None), ("/api/me", None), ("/api/me", ACC.token("user")),
                            ("/health/live", None), ("/rota-que-nao-existe", None), ("/rpc/functions", ACC.token("api_token"))):
            s, c, h = http("GET", path, token=token)
            h = {k.lower(): v for k, v in h.items()}
            missing = [k for k, want in self.HEADERS.items() if k not in h or want and want not in h[k]]
            server = h.get("server", "")
            if missing or any(ch.isdigit() for ch in server):
                ROUND.finding("exposure", "GET " + path + " cabeçalhos", "anonymous", {"method": "GET", "path": path},
                              {"status": s, "missing": missing, "server": server})
        self.assertEqual(count_new(before), 0, summary_of(before))

    def test_rf_084_07_health_and_metrics_carry_nothing_sensitive(self):
        before = len(ROUND.findings)
        words = ("password", "senha", "secret", "postgres://", "ana_change_this", "BEGIN ", "ANA_MASTER_KEY", "ANA_COOKIE")
        for path, token in (("/health", None), ("/health/live", None), ("/health/ready", None),
                            ("/metrics", ACC.token("developer"))):
            s, c, _ = http("GET", path, token=token)
            text = snippet(c, 10 ** 7)
            hits = [w for w in words if w.lower() in text.lower()] + [n for n in ACC.secrets if n in text]
            if hits:
                ROUND.finding("exposure", "GET " + path + " dado sensível", "anonymous", {"method": "GET", "path": path},
                              {"status": s, "words": hits[:3]})
        self.assertEqual(count_new(before), 0, summary_of(before))

    def test_rf_084_07_database_and_distribution_are_closed_to_the_runner(self):
        before = len(ROUND.findings)
        host = os.environ.get("ANA_SECURITY_HOST") or URL.split("//", 1)[1].split(":")[0].split("/")[0]
        hosts = {host, "127.0.0.1"}
        try:
            hosts.add(socket.gethostbyname(socket.gethostname()))
        except OSError:
            pass
        for h in sorted(hosts):
            for port in (4369, 5432, 9100, 9101, 9102, 9103, 9104, 9105, 9200):
                try:
                    with socket.create_connection((h, port), timeout=2):
                        opened = True
                except OSError:
                    opened = False
                if opened:
                    ROUND.finding("port", f"porta {port} aberta", "anonymous", {"host": h, "port": port}, {"open": True})
        self.assertEqual(count_new(before), 0, summary_of(before))


if __name__ == "__main__":
    unittest.main()
