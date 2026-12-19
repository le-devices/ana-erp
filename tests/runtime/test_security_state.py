# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Spec 084, T-084-11 and T-084-12 (RF-084-09, RF-084-10, D5, D6, D7, CA-084-07, CA-084-08): the findings between
weekly rounds — opaque codes, deadlines, closing, fixes that must leave a permanent case — read without a stack."""

import json
import os
import re
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "tests", "security"))
import report  # noqa: E402
import scope  # noqa: E402
import state  # noqa: E402
import surface  # noqa: E402
from accounts import PASSES  # noqa: E402


def read(*path):
    with open(os.path.join(ROOT, *path), encoding="utf-8") as f:
        return f.read()


def run(layer, codes, complete=True):
    return {"layer": layer, "complete": complete, "findings": [{"code": c, "severity": s} for c, s in codes]}


FINDING = {"kind": "scanner", "identity": "zap", "target": "https://edge/api/x", "severity": "medium",
           "request": {"rule": "10038", "name": "CSP"}, "response": {"count": 2}, "effect": "x", "cvss": "y"}


class TestCodes(unittest.TestCase):
    def test_d5_the_code_is_stable_opaque_and_keyed_by_the_secret(self):
        a = report.code(FINDING, "salt-1")
        self.assertEqual(a, report.code(dict(FINDING, response={"count": 9}), "salt-1"))   # same weakness, same code
        self.assertNotEqual(a, report.code(FINDING, "salt-2"))
        self.assertNotEqual(a, report.code(dict(FINDING, target="https://edge/api/y"), "salt-1"))
        self.assertRegex(a, r"^[0-9a-f]{12}$")

    def test_ca_084_07_the_public_codes_file_carries_code_and_severity_only(self):
        data = {"findings": [dict(FINDING)], "baits": {"b": {"found": True}}}
        out = report.codes(data, "s", "scanners", True)
        self.assertEqual(set(out["findings"][0]), {"code", "severity"})
        self.assertNotIn("edge/api/x", json.dumps(out))
        self.assertEqual(data["findings"][0]["code"], out["findings"][0]["code"])          # the detail carries it too
        self.assertFalse(report.codes({"findings": [], "baits": {"b": {"found": False}}}, "s", "own", True)["complete"])


class TestMerge(unittest.TestCase):
    def test_d6_a_new_finding_opens_today_and_keeps_its_first_date(self):
        s1 = state.merge({}, [run("own", [("aaa", "high")])], "2026-12-20", {})
        self.assertEqual(s1["open"]["aaa"]["first_seen"], "2026-12-20")
        s2 = state.merge(s1, [run("own", [("aaa", "high")])], "2026-12-27", {})
        self.assertEqual(s2["open"]["aaa"]["first_seen"], "2026-12-20")
        self.assertEqual(state.deadline(s2["open"]["aaa"]), "2027-01-19")
        self.assertFalse(state.overdue(s2["open"]["aaa"], "2027-01-19"))
        self.assertTrue(state.overdue(s2["open"]["aaa"], "2027-01-20"))
        self.assertIsNone(state.deadline({"severity": "low", "first_seen": "2026-12-20"}))

    def test_rf_084_09_a_finding_gone_from_a_complete_layer_closes_and_waits_for_its_case(self):
        s1 = state.merge({}, [run("own", [("aaa", "high")]), run("scanners", [("bbb", "medium")])], "2026-12-20", {})
        s2 = state.merge(s1, [run("own", []), run("scanners", [], complete=False)], "2026-12-27", {})
        self.assertNotIn("aaa", s2["open"])
        self.assertEqual(s2["fixed"]["aaa"]["closed"], "2026-12-27")
        self.assertIn("bbb", s2["open"], "a layer that did not run complete closes nothing")
        s3 = state.merge(s2, [run("own", [])], "2027-01-03", {})
        self.assertIn("bbb", s3["open"], "a layer that did not run at all closes nothing")
        self.assertIn("aaa", s3["fixed"])
        s4 = state.merge(s3, [run("own", [])], "2027-01-10", {"aaa": {}})
        self.assertNotIn("aaa", s4["fixed"], "the case is on record: nothing left to do")

    def test_ca_084_08_a_fixed_finding_that_returns_is_flagged(self):
        s = state.merge({}, [run("own", [("aaa", "critical")])], "2027-02-01", {"aaa": {}})
        self.assertTrue(s["open"]["aaa"].get("back"))
        self.assertIn("Voltaram", state.summary(s, "2027-02-01"))
        self.assertTrue(state.attention(s, "2027-02-01"))

    def test_rf_084_10_the_queue_is_told_what_jumps_ahead(self):
        today = "2026-12-20"
        self.assertFalse(state.attention({"open": {}, "fixed": {}}, today))
        medium = {"open": {"m": {"severity": "medium", "first_seen": today, "layer": "own"}}, "fixed": {}}
        self.assertFalse(state.attention(medium, today))
        self.assertTrue(state.attention(medium, "2027-03-21"), "a passed deadline jumps the queue")
        self.assertTrue(state.attention({"open": {"h": {"severity": "high", "first_seen": today, "layer": "own"}}}, today))
        self.assertTrue(state.attention({"open": {}, "fixed": {"x": {"closed": today}}}, today))

    def test_the_issue_body_round_trips_and_shows_codes_dates_and_deadlines_only(self):
        s = state.merge({}, [run("own", [("aaa", "high"), ("ccc", "low")])], "2026-12-20", {})
        text = state.body(s, "2026-12-20")
        self.assertEqual(state.parse(text), json.loads(json.dumps(s)))
        self.assertIn("2027-01-19", text)
        self.assertEqual(set(re.findall(r'"(\w+)":', text.split("<!-- estado")[1])),
                         {"open", "fixed", "aaa", "ccc", "first_seen", "last_seen", "layer", "severity"})


class TestIssue(unittest.TestCase):
    def test_only_the_workflow_issue_is_read(self):
        """Anyone may open an issue with the same title in a public repository and plant a false state."""
        forged = {"title": state.TITLE, "user": {"login": "someone"}, "number": 1, "body": ""}
        real = {"title": state.TITLE, "user": {"login": state.BOT}, "number": 2, "body": ""}
        pr = {"title": state.TITLE, "user": {"login": state.BOT}, "number": 3, "body": "", "pull_request": {}}
        with mock.patch.object(state, "gh", return_value=[forged, pr, real]):
            self.assertEqual(state.find_issue("o/r")["number"], 2)
        with mock.patch.object(state, "gh", return_value=[forged]):
            self.assertIsNone(state.find_issue("o/r"))

    def test_no_salt_no_state_and_the_summary_says_why(self):
        with mock.patch.object(state, "load_runs", return_value=[]), mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("GITHUB_STEP_SUMMARY", None)
            with mock.patch("builtins.print") as p:
                self.assertEqual(state.update("x"), 0)
        self.assertIn("SECURITY_STATE_SALT", p.call_args[0][0])


class TestFixedOnRecord(unittest.TestCase):
    def test_d7_every_fix_on_record_has_its_attack_case_and_lesson(self):
        lessons = read("specs", "lessons.md")
        for code, entry in state.load_fixed().items():
            self.assertRegex(code, r"^[0-9a-f]{12}$")
            path, test = entry["case"].split("::")
            self.assertTrue(path.startswith("tests/security/"), code)
            self.assertIn(f"def {test}(", read(path), code)
            self.assertIn(f"| {entry['lesson']} |", lessons, code)


class TestWorkflow(unittest.TestCase):
    def test_the_state_is_kept_by_the_weekly_round_only_and_the_salt_is_a_secret(self):
        wf = read(".github", "workflows", "intrusion.yml")
        step = wf[wf.index("- name: Findings between rounds"):]
        self.assertIn("github.event_name != 'pull_request'", step.split("run:")[0])
        self.assertNotIn("vars.SECURITY_STATE_SALT", wf)
        self.assertEqual(wf.count("secrets.SECURITY_STATE_SALT"), 2)          # the two layers' reports
        self.assertIn("issues: write", wf)

    def test_the_scanners_run_even_when_the_own_layer_found_something(self):
        wf = read(".github", "workflows", "intrusion.yml")
        step = wf[wf.index("- name: Scanners\n"):]
        self.assertIn("!cancelled()", step.split("run:")[0])

    def test_rf_084_10_the_queue_looks_at_the_findings_first(self):
        self.assertIn("tests/security/state.py show", read("scripts", "pending-work.prompt.md"))


class TestHumanScope(unittest.TestCase):
    def test_rf_084_11_the_scope_document_is_generated_from_the_inventory_and_current(self):
        self.assertEqual(read("specs", "084-intrusion-tests", "escopo-teste-humano.md"), scope.generate(),
                         "rode python3 tests/security/scope.py")

    def test_every_level_and_identity_is_described(self):
        self.assertEqual(tuple(scope.LEVELS), surface.LEVELS)
        self.assertEqual(set(scope.IDENTITIES), set(PASSES))

    def test_d8_the_scope_holds_no_password(self):
        text = scope.generate()
        for word in ("Initial-pass", "Changed-pass", "ADMIN_PASSWORD"):
            self.assertNotIn(word, text)


if __name__ == "__main__":
    unittest.main()
