# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Spec 084, phase 3 (T-084-10, RF-084-08, D4): the standard scanners of the weekly round, without a stack — fixed
versions, every route a developer reaches in the API description ZAP attacks (or left out with a reason), every
accepted alert with its reason, the baits kept out of the product, and the readers of each scanner's output."""
import importlib.util
import json
import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "tests", "security"))
_spec = importlib.util.spec_from_file_location("scan", os.path.join(ROOT, "tests", "security", "scanners", "scan.py"))
scan = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(scan)


def read(*path):
    with open(os.path.join(ROOT, *path), encoding="utf-8") as f:
        return f.read()


class TestFixedVersions(unittest.TestCase):
    def test_rf_084_08_every_scanner_image_is_pinned_by_digest(self):
        for name, image in scan.IMAGES.items():
            self.assertRegex(image, r":[\w.]+@sha256:[0-9a-f]{64}$", name)
        for image in re.findall(r"image:\s*(\S+)", read("tests", "security", "scanners", "compose.yml")):
            self.assertRegex(image, r"@sha256:[0-9a-f]{64}$")
        self.assertRegex(scan.TEMPLATES[1], r"^v\d+\.\d+\.\d+$")

    def test_d8_the_round_closes_the_way_out_after_the_downloads(self):
        wf = read(".github", "workflows", "intrusion.yml")
        self.assertLess(wf.index("scan.py prepare"), wf.index("DOCKER-USER"))
        self.assertLess(wf.index("DOCKER-USER"), wf.index("scanners/run.sh"))
        self.assertFalse("logs" in wf[wf.index("Own layer"):], "o log do núcleo depois do ataque pode nomear alvos (D5)")

    def test_d4_the_baits_never_reach_the_product(self):
        self.assertIn("tests", read(".dockerignore").split())
        self.assertNotIn("bait", read("deploy", "Caddyfile"))
        self.assertFalse("bait" in read("docker-compose.yml") or "scanners" in read("docker-compose.yml"))


    def test_rf_082_03_the_scanned_edge_is_the_production_edge_and_offers_hybrid_key_exchange(self):
        """The round scans the same Caddy the client runs; 2.10+ (Go 1.24) offers X25519MLKEM768 (testssl FS_KEMs)."""
        prod = re.search(r"proxy:\s*\n\s*image:\s*(\S+)", read("deploy", "docker-compose.prod.yml")).group(1)
        edge = re.search(r"edge:\s*\n\s*image:\s*(\S+)", read("tests", "security", "scanners", "compose.yml")).group(1)
        self.assertEqual(prod, edge)
        self.assertRegex(prod, r"@sha256:[0-9a-f]{64}$")
        major, minor = map(int, re.match(r"caddy:(\d+)\.(\d+)", prod).groups())
        self.assertGreaterEqual((major, minor), (2, 10))

    def test_breach_exception_holds_only_while_the_product_sets_no_cookie(self):
        """The BREACH exception rests on sessions travelling in the Authorization header, never in a cookie."""
        self.assertIn("BREACH", scan.exceptions()["testssl"])
        for folder in ("src", os.path.join("priv", "www")):
            for base, _dirs, names in os.walk(os.path.join(ROOT, folder)):
                for name in names:
                    with open(os.path.join(base, name), errors="ignore") as f:
                        text = f.read().lower()
                    # the core may drop a cookie it receives (ana_connector); it never sends one
                    self.assertNotRegex(text, r'set_resp_cookie|<<"set-cookie">>|document\.cookie', name)


class TestApiDescription(unittest.TestCase):
    def setUp(self):
        self.routes = scan.load_routes()
        self.excluded = scan.exceptions()["api_routes"]

    def test_every_route_a_developer_reaches_is_attacked_or_left_out_with_a_reason(self):
        api = scan.api_description(self.routes, self.excluded)
        described = {(m.upper(), p) for p, ops in api["paths"].items() for m in ops}
        for key, level in self.routes.items():
            if level not in scan.DEVELOPER_LEVELS or key in self.excluded:
                continue
            method, path = key.split(" ", 1)
            self.assertIn(("GET" if method == "*" else method, re.sub(r":(\w+)", r"{\1}", path)), described, key)
        self.assertGreater(len(api["paths"]), 100)
        self.assertEqual(api["servers"][0]["url"], scan.CORE)

    def test_a_left_out_route_exists_and_says_why(self):
        for key, reason in self.excluded.items():
            self.assertIn(key, self.routes, "rota fora da descrição que não existe mais")
            self.assertGreater(len(reason), 20, key)

    def test_the_session_of_the_scan_survives_the_scan(self):
        api = scan.api_description(self.routes, self.excluded)
        self.assertNotIn("delete", api["paths"].get("/api/session", {}))
        self.assertNotIn("/api/me/password", api["paths"])

    def test_path_parameters_are_declared(self):
        api = scan.api_description({"GET /api/programs/:name/x/:id": "user"}, {})
        op = api["paths"]["/api/programs/{name}/x/{id}"]["get"]
        self.assertEqual([p["name"] for p in op["parameters"]], ["name", "id"])


class TestExceptions(unittest.TestCase):
    def test_rnf_084_02_every_accepted_alert_has_its_reason(self):
        for tool in ("zap", "nuclei", "testssl", "trivy"):
            for rule, e in scan.exceptions()[tool].items():
                self.assertGreater(len(e.get("reason", "")), 20, (tool, rule))
                if e.get("where"):
                    re.compile(e["where"])


class TestReaders(unittest.TestCase):
    """Each scanner's own output format, as its version writes it."""
    table = {"zap": {"10055": {"reason": "x" * 30, "where": "/studio/"}}, "nuclei": {}, "testssl": {"cert_revocation": {"reason": "x" * 30}},
             "trivy": {"CVE-1": {"reason": "x" * 30}}}

    def test_ca_084_06_zap_finds_its_bait_and_reports_medium_and_above_elsewhere(self):
        report = {"site": [
            {"@name": "http://bait", "@host": "bait", "alerts": [{"pluginid": "10038", "riskcode": "2", "instances": [{"uri": "http://bait/"}]}]},
            {"@name": "http://ana:8080", "@host": "ana", "alerts": [
                {"pluginid": "40012", "riskcode": "3", "name": "XSS refletido", "instances": [{"uri": "http://ana:8080/api/x"}]},
                {"pluginid": "10055", "riskcode": "2", "name": "CSP", "instances": [{"uri": "http://ana:8080/studio/a.js"}]},
                {"pluginid": "10055", "riskcode": "2", "name": "CSP", "instances": [{"uri": "http://ana:8080/api/y"}]},
                {"pluginid": "10096", "riskcode": "1", "name": "baixo", "instances": [{"uri": "http://ana:8080/"}]}]}]}
        findings, found = scan.read_zap(report, bait_host="bait", table=self.table)
        self.assertTrue(found)
        self.assertEqual([(f["rule"], f["severity"]) for f in findings], [("40012", "high"), ("10055", "medium")])
        self.assertFalse(scan.read_zap({"site": [{"@host": "bait", "alerts": [{"pluginid": "10096", "riskcode": "1"}]}]},
                                       bait_host="bait")[1])

    def test_nuclei_finds_the_exposed_git_config(self):
        lines = [json.dumps({"template-id": "git-config", "info": {"severity": "medium"}, "matched-at": "http://bait/.git/config"}),
                 json.dumps({"template-id": "env-file", "info": {"severity": "high", "name": "env"}, "matched-at": "http://ana:8080/.env"}),
                 json.dumps({"template-id": "tech", "info": {"severity": "info"}, "matched-at": "http://ana:8080/"}), ""]
        findings, found = scan.read_nuclei(lines, "http://bait", self.table)
        self.assertTrue(found)
        self.assertEqual([(f["rule"], f["severity"]) for f in findings], [("env-file", "high")])

    def test_testssl_bait_is_hsts_missing_and_the_internal_certificate_is_accepted(self):
        bait = [{"id": "HSTS", "severity": "LOW", "finding": "not offered"}]
        self.assertTrue(scan.read_testssl(bait, bait=True)[1])
        self.assertFalse(scan.read_testssl([{"id": "HSTS", "severity": "OK", "finding": "365 days"}], bait=True)[1])
        edge = [{"id": "cert_revocation", "severity": "HIGH", "finding": "no CRL"},
                {"id": "SSLv3", "severity": "HIGH", "finding": "offered"},
                {"id": "BREACH", "severity": "LOW", "finding": "potentially"}]
        self.assertEqual([f["rule"] for f in scan.read_testssl(edge, table=self.table)[0]], ["SSLv3"])
        chain = [{"id": "intermediate_cert_expiration <#1>", "severity": "HIGH", "finding": "expires <= 20 days"},
                 {"id": "FS_KEMs", "severity": "MEDIUM", "finding": "No KEMs offered"}]
        self.assertEqual([f["rule"] for f in scan.read_testssl(chain, table=scan.exceptions())[0]], ["FS_KEMs"])
        grade = lambda g: scan.read_testssl([{"id": "overall_grade", "severity": "MEDIUM", "finding": g}],  # noqa: E731
                                            table=scan.exceptions())[0]
        self.assertEqual(grade("B"), [])
        self.assertEqual(len(grade("C")), 1)
        with self.assertRaises(RuntimeError):
            scan.read_testssl([{"id": "scanProblem", "severity": "FATAL", "finding": "no connection"}])

    def test_trivy_reports_high_and_critical_and_its_bait(self):
        report = {"Results": [{"Target": "img (debian 12)", "Vulnerabilities": [
            {"VulnerabilityID": "CVE-1", "PkgName": "a", "Severity": "CRITICAL"},
            {"VulnerabilityID": "CVE-2", "PkgName": "b", "Severity": "HIGH", "InstalledVersion": "1", "FixedVersion": "2"},
            {"VulnerabilityID": "CVE-3", "PkgName": "c", "Severity": "MEDIUM"}]}]}
        self.assertEqual([f["rule"] for f in scan.read_trivy(report, self.table)], ["CVE-2"])
        self.assertTrue(scan.any_vulnerability(report))
        self.assertFalse(scan.any_vulnerability({"Results": [{"Target": "x"}]}))


if __name__ == "__main__":
    unittest.main()
