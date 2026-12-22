# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Spec 059 (D7, RF-059-07; etapa 5) without a database: what "a note left to deliver" means is written in three places
that must agree — the partial index of migration 123 (what the safety timer reads), the follow-up's pending query
(ana_fiscal_delivery) and the program that takes them (fiscal.deliver, ATTEMPTS). A drift would make the timer see notes
the program never takes (waking every 5 minutes for nothing) or the program take notes the timer never sees.

Run: python3 -m unittest tests/runtime/test_nfse_delivery.py
"""

import ast
import os
import re
import unittest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")


def read(*path):
    with open(os.path.join(ROOT, *path), encoding="utf-8") as f:
        return f.read()


def attempts_in(text):
    return {int(n) for n in re.findall(r"delivery_attempts\s*<\s*(\d+)", text)}


class TestOneMeaningOfPending(unittest.TestCase):
    def test_index_worker_and_program_agree_on_the_attempts(self):
        tree = ast.parse(read("priv", "programs", "fiscal.deliver.py"))
        program = next(n.value.value for n in tree.body if isinstance(n, ast.Assign)
                       and any(getattr(t, "id", None) == "ATTEMPTS" for t in n.targets))
        migration = read("priv", "migrations", "123_nfse_delivery.sql")
        index = migration[migration.index("CREATE INDEX document_to_deliver_idx"):].split(";")[0]
        worker = read("src", "ana_fiscal_delivery.erl")
        self.assertEqual(attempts_in(index), {program})
        self.assertEqual(attempts_in(worker), {program})
        for text in (index, worker):
            self.assertIn("status = 'authorized'", text)
            self.assertIn("delivered_at IS NULL", text)

    def test_the_program_reads_the_same_condition_with_the_constant(self):
        source = read("priv", "programs", "fiscal.deliver.py")
        self.assertIn("d.status = 'authorized' AND d.delivered_at IS NULL AND d.delivery_attempts < $3", source)
        self.assertIn("SKIP LOCKED", source)

    def test_the_authorization_wakes_the_topic_the_worker_listens_to(self):
        migration = read("priv", "migrations", "123_nfse_delivery.sql")
        self.assertIn("pg_notify('ana_wake', 'fiscal')", migration)
        self.assertIn('topic => <<"fiscal">>', read("src", "ana_fiscal_delivery.erl"))
        self.assertRegex(read("src", "ana_events.erl"), r'<<"receipts">>, <<"fiscal">>\]')
        self.assertIn("worker(ana_fiscal_delivery, [])", read("src", "ana_sup.erl"))


if __name__ == "__main__":
    unittest.main()
