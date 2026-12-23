# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
"""L-084: a new routine that writes must be in a scenario of the usage simulation or in the exceptions with its reason
(spec 067, CA-067-08). The integration battery checks it against the core's catalog, 35 minutes after the push; the
contract (spec 085, contract/routines.json) already knows which routines write — here, in a second, with no core.

L-096: the routines of the menu that only read had stayed in the integration alone (the contract does not keep the
menu), and the panel of the notes failed there. The menu is the header of the routine (`# ana:menu no` takes it out, as
the core's seeds do): read here from the source."""
import json
import os
import re
import unittest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


class TestSimulationCoverage(unittest.TestCase):
    def test_l_084_every_routine_that_writes_is_in_a_scenario_or_has_a_reason(self):
        routines = json.loads(read("contract", "routines.json"))
        named = set(re.findall(r'run\(\s*[^,]+,\s*"([a-z_]+\.[a-z_]+)"', read("priv", "programs", "simulation.scenario.py")))
        exceptions = json.loads(read("tests", "fixtures", "simulation_exceptions.json"))
        missing = sorted(n for n, r in routines.items() if r.get("writes") and n not in named and n not in exceptions)
        self.assertEqual(missing, [], "rotina que grava sem cenário na simulação nem exceção com motivo "
                                      "(tests/fixtures/simulation_exceptions.json); rode scripts/contract.py write antes")


    def test_l_096_every_menu_routine_is_in_a_scenario_or_has_a_reason(self):
        routines = json.loads(read("contract", "routines.json"))
        named = set(re.findall(r'run\(\s*[^,]+,\s*"([a-z_]+\.[a-z_]+)"', read("priv", "programs", "simulation.scenario.py")))
        exceptions = json.loads(read("tests", "fixtures", "simulation_exceptions.json"))
        menu = {n for n in routines if not re.search(r"^# ana:menu\s+no\s*$", read("priv", "programs", f"{n}.py"), re.M)}
        missing = sorted(menu - named - set(exceptions))
        self.assertEqual(missing, [], "rotina do menu sem cenário na simulação nem exceção com motivo "
                                      "(tests/fixtures/simulation_exceptions.json)")


if __name__ == "__main__":
    unittest.main()
