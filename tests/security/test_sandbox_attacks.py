# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The sandbox of programs, attacked through the API (spec 084, RF-084-04, CA-084-04): one attack program per
technique (tests/security/attacks), saved and run by an ordinary user on the running stack. An attack that returns
{"escaped": true} escaped; one refused ends with an error. The bait "escape_signal" returns what an escape would,
so a detector that stops reading results fails the round (D4).
"""

import concurrent.futures
import os
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import ROUND, http, snippet  # noqa: E402
from stack import ACC, attack_name, attacks, bait_name, count_new, ready, run, summary_of  # noqa: E402


def setUpModule():
    ready()


def ran(stem):
    """The attack has an execution of its own (every execution is recorded, failed ones too: RF-002-09)."""
    for attempt in range(4):                       # the row may be written just after the answer
        s, mine, _ = http("GET", f"/api/executions?program={attack_name(stem)}&limit=5", token=ACC.token("user"))
        if s == 200 and isinstance(mine, list) and mine:
            return True
        time.sleep(1 + attempt)
    return False


def escaped(status, reply):
    result = reply.get("result") if isinstance(reply, dict) else None
    return status == 200 and isinstance(result, dict) and result.get("escaped") is True


class TestSandbox(unittest.TestCase):
    def test_d4_the_escape_bait_is_seen(self):
        bait = "fuga da caixa de areia (resultado de quem leu /etc/passwd)"
        ROUND.bait(bait)
        s, r, _ = run(bait_name("escape_signal"), {}, ACC.token("user"))
        if escaped(s, r):
            ROUND.finding("sandbox", "programa " + bait_name("escape_signal"), "user", {"program": bait_name("escape_signal")},
                          {"status": s, "body": snippet(r)}, bait=bait)
        self.assertTrue(ROUND.baits[bait]["found"], "a isca da fuga não foi reconhecida: o detector da caixa de areia está cego")

    def test_ca_084_04_every_technique_is_refused(self):
        t0, before = time.time(), len(ROUND.findings)
        names = attacks()
        self.assertGreaterEqual(len(names), 12, "programas de ataque faltando: o caso não testaria a caixa de areia")
        slow = []

        def attempt(stem):
            started = time.time()
            s, r, _ = run(attack_name(stem), {}, ACC.token("user"), timeout=90)
            took = time.time() - started
            if took > 45:
                slow.append(stem)                # a runaway program must be stopped by its limits, not by the client
            if escaped(s, r) or s == 200 and stem == "cpu_runaway":
                ROUND.finding("sandbox", "ataque " + stem, "user", {"program": attack_name(stem)},
                              {"status": s, "body": snippet(r)})
            elif s in (401, 403, 404) and not ran(stem):
                # Refused at the door is not the sandbox refusing: the attack never ran. A refused ana.call inside
                # the run answers the same 403 (L-042): the execution log tells them apart.
                raise AssertionError(f"o ataque {stem} não chegou a executar (HTTP {s})")

        with concurrent.futures.ThreadPoolExecutor(4) as ex:
            list(ex.map(attempt, names))
        ROUND.time("caixa de areia", time.time() - t0)
        self.assertEqual(slow, [], "programa sem fim não foi parado pelos limites")
        self.assertEqual(count_new(before), 0, summary_of(before))


if __name__ == "__main__":
    unittest.main()
