# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Spec 062 (D9) and L-043: the before × after comparison of the core baseline fails on a real regression and not on
the noise of a shared runner — here, a delivery or two waiting for a Python process to start."""
import importlib.util
import os
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
_spec = importlib.util.spec_from_file_location("ab_compare", os.path.join(HERE, "..", "load", "ab_compare.py"))
ab = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ab)


def outbox(p50, p95):
    return {"outbox": {"messages": 100, "p50_ms": p50, "p95_ms": p95}}


class TestAbCompare(unittest.TestCase):
    def test_l_043_cold_python_in_the_queue_p95_is_not_a_regression(self):
        _, bad = ab.compare(outbox(7.4, 47.7), outbox(10.4, 237.3))          # PR #72, code not touching the queue
        self.assertEqual(bad, [])

    def test_a_slower_queue_still_fails(self):
        _, bad = ab.compare(outbox(7.4, 47.7), outbox(9.0, 360.0))
        self.assertEqual(bad, ["fila de integração p95 (ms)"])
        _, bad = ab.compare(outbox(7.4, 47.7), outbox(40.0, 60.0))            # every delivery slower: the p50 sees it
        self.assertEqual(bad, ["fila de integração p50 (ms)"])


# L-086: the counted work decides exactly; the measured numbers fail only when a second round confirms them.
def side(work=None, worst=100.0):
    return {"load": {"worst_interactive_p95_ms": worst, "errors": 0, "per_action": {}},
            "work": work if work is not None else {"faturar pedido": cnt(30, 12)}}


def cnt(sql, rows, stable=True, errors=0):
    return {"sql": sql, "rows": rows, "errors": errors, "runs": 3, "stable": stable}


class TestWorkCensus(unittest.TestCase):
    def test_l_086_one_more_statement_is_an_exact_regression(self):
        _, bad, _ = ab.work(side(), side({"faturar pedido": cnt(33, 12)}), accepted={})
        self.assertEqual(bad, ["trabalho: faturar pedido (comandos SQL)"])
        _, bad, _ = ab.work(side(), side({"faturar pedido": cnt(30, 15)}), accepted={})
        self.assertEqual(bad, ["trabalho: faturar pedido (linhas lidas)"])

    def test_l_086_the_same_or_less_work_passes_and_an_accepted_increase_too(self):
        self.assertEqual(ab.work(side(), side(), accepted={})[1], [])
        text, bad, _ = ab.work(side(), side({"faturar pedido": cnt(27, 12)}), accepted={})
        self.assertEqual(bad, [])
        self.assertIn("melhorou", text)
        accepted = {"faturar pedido": {"sql": 33, "rows": 12, "reason": "nota fiscal retida até a autorização"}}
        text, bad, _ = ab.work(side(), side({"faturar pedido": cnt(33, 12)}), accepted=accepted)
        self.assertEqual(bad, [])
        self.assertIn("nota fiscal retida", text)
        # Beyond what was accepted is a regression again.
        self.assertTrue(ab.work(side(), side({"faturar pedido": cnt(34, 12)}), accepted=accepted)[1])
        # Once the base carries it, the acceptance is reported as removable.
        _, _, notes = ab.work(side({"faturar pedido": cnt(33, 12)}), side({"faturar pedido": cnt(33, 12)}),
                              accepted=accepted)
        self.assertTrue(any("pode sair" in n for n in notes), notes)

    def test_l_086_unstable_counts_never_decide_and_new_failures_do(self):
        _, bad, notes = ab.work(side(), side({"faturar pedido": cnt(40, 12, stable=False)}), accepted={})
        self.assertEqual(bad, [])
        self.assertTrue(notes)
        _, bad, _ = ab.work(side(), side({"faturar pedido": cnt(0, 0, errors=3)}), accepted={})
        self.assertEqual(bad, ["trabalho: faturar pedido falhou 3 de 3 vezes"])
        _, bad, _ = ab.work(side(), side({}), accepted={})
        self.assertEqual(bad, ["trabalho: faturar pedido não foi medida"])

    def test_l_086_a_measured_regression_waits_for_confirmation(self):
        # PR #171: "faturar pedido" p95 87 → 225 ms with 33 samples; the rerun gave 135.4 → 135.9.
        _, exact, measured = ab.report(side(worst=125.2), side(worst=225.5), "r1")
        self.assertEqual((exact, measured), ([], ["carga: pior p95 interativo (ms)"]))
        _, _, measured2 = ab.report(side(worst=159.6), side(worst=146.9), "r2")
        self.assertEqual(measured2, [])


class TestFixedSeed(unittest.TestCase):
    def test_l_086_the_same_seed_makes_the_same_choices(self):
        import random
        import sys
        sys.path.insert(0, os.path.join(HERE, "..", "load"))
        import sizing_load as S

        class D:
            words, parties, orders, items, open_orders = ["a", "b", "c"], [1, 2, 3, 4], [10, 11], ["X", "Y"], [10]

        calls = []
        orig, orig_http = S.run, S.http
        # Nothing leaves the process: the programs and the one route of the mix ("tela inicial") are recorded only.
        S.run = lambda t, program, params: (calls.append((program, json_key(params))), (True, {}))[1]
        S.http = lambda method, path, body=None, token=None, timeout=60: (calls.append((method, path)), (200, []))[1]
        try:
            acts = S.actions(D())
            seq = []
            for seed in (86, 86):
                calls.clear()
                rng = random.Random(seed * 1000)
                for _ in range(40):
                    name, _, _, fn = rng.choices(acts, [a[1] for a in acts])[0]
                    fn("t", rng)
                seq.append(list(calls))
        finally:
            S.run, S.http = orig, orig_http
        self.assertEqual(seq[0], seq[1])
        self.assertGreater(len(seq[0]), 20)


def json_key(params):
    import json
    return json.dumps(params, sort_keys=True)



class TestAbBaselineOrchestration(unittest.TestCase):
    """L-086: the order of the rounds in tests/load/ab_baseline.sh, with git, docker, curl and python3 replaced by
    recorders — nothing is built, started or measured. The script only runs whole in the CI (its first version failed
    there on `set -u` before measuring anything)."""

    STUB = {
        "git": """#!/bin/bash
[ "$1" = -C ] && shift 2
case "$1" in
  rev-parse) echo abc1234 ;;
  worktree) [ "$2" = add ] && mkdir -p "$5" ;;
esac
exit 0
""",
        "docker": """#!/bin/bash
echo "docker $*" >> "$LOG"
[ "$2" = config ] && echo '{}'
exit 0
""",
        "curl": "#!/bin/bash\nexit 0\n",
        "python3": """#!/bin/bash
[ "$1" = -c ] && { cat >/dev/null; exit 0; }
case "$1" in
  *core_baseline.py) echo "measure $3 ${5##*/}" >> "$LOG"; echo '{}' > "$5" ;;
  *ab_compare.py)
    n=$(grep -c '^compare' "$LOG" 2>/dev/null); echo "compare $*" >> "$LOG"
    set -- $COMPARE_RC; shift "$n"; exit "${1:-0}" ;;
esac
exit 0
""",
    }

    def run_script(self, compare_rc):
        import subprocess
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            stubs = os.path.join(tmp, "bin")
            os.makedirs(stubs)
            for name, body in self.STUB.items():
                path = os.path.join(stubs, name)
                with open(path, "w") as f:
                    f.write(body)
                os.chmod(path, 0o755)
            log = os.path.join(tmp, "log")
            env = dict(os.environ, PATH=stubs + os.pathsep + os.environ["PATH"], LOG=log,
                       AB_OUT=os.path.join(tmp, "ab"), COMPARE_RC=compare_rc)
            r = subprocess.run(["bash", os.path.join(HERE, "..", "load", "ab_baseline.sh"), "dev"], env=env,
                               capture_output=True, text=True, timeout=60)
            with open(log) as f:
                steps = [line.split()[0] + " " + (line.split()[-1] if line.startswith("measure") else "")
                         for line in f if line.startswith(("measure", "compare"))]
            return r.returncode, [s.strip() for s in steps], r.stderr

    def test_l_086_one_round_when_nothing_is_to_confirm(self):
        rc, steps, err = self.run_script("0")
        self.assertEqual(rc, 0, err)
        self.assertEqual(steps, ["measure depois.json", "measure antes.json", "compare"])

    def test_l_086_an_exact_regression_fails_at_once(self):
        rc, steps, err = self.run_script("1")
        self.assertEqual(rc, 1, err)
        self.assertEqual(steps[-1], "compare")
        self.assertEqual(len(steps), 3)

    def test_l_086_a_measured_regression_is_measured_again_base_first(self):
        rc, steps, err = self.run_script("2 0")
        self.assertEqual(rc, 0, err)
        self.assertEqual(steps, ["measure depois.json", "measure antes.json", "compare",
                                 "measure antes2.json", "measure depois2.json", "compare"])
        rc, _, err = self.run_script("2 1")
        self.assertEqual(rc, 1, err)


if __name__ == "__main__":
    unittest.main()
