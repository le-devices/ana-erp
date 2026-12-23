#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
"""L-026 / L-099: every foreign key has an index its check can use, or a line with the reason in
tests/fixtures/fk_without_index.json. One query, used by the integration battery and by scripts/check-local.sh on the
throwaway database with every migration applied — the key without an index shows a second after the migration is
written, not 35 minutes after the push.

    scripts/fk_index_check.py --psql CMD    (CMD runs psql reading SQL from stdin, e.g. "docker exec -i db psql -U ana -d ana")
"""
import json
import os
import subprocess
import sys

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
FIXTURE = os.path.join(ROOT, "tests", "fixtures", "fk_without_index.json")
QUERY = (
    "SELECT c.conrelid::regclass::text || '.' || a.attname || ' -> ' || c.confrelid::regclass::text "
    "FROM pg_constraint c JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = c.conkey[1] "
    "WHERE c.contype = 'f' AND cardinality(c.conkey) = 1 AND c.connamespace::regnamespace::text <> 'pg_catalog' "
    "AND NOT EXISTS (SELECT 1 FROM pg_index i WHERE i.indrelid = c.conrelid AND i.indkey[0] = c.conkey[1] "
    "  AND (i.indpred IS NULL OR pg_get_expr(i.indpred, i.indrelid) = '(' || quote_ident(a.attname) || ' IS NOT NULL)'))"
)


def listed():
    with open(FIXTURE, encoding="utf-8") as f:
        return json.load(f)["references"]


def differences(found, known):
    """(new keys without an index, listed keys that already have one) — both sorted."""
    return sorted(set(found) - set(known)), sorted(set(known) - set(found))


def main(argv):
    if len(argv) != 3 or argv[1] != "--psql":
        print(__doc__)
        return 2
    out = subprocess.run(argv[2] + " -X -q -A -t -v ON_ERROR_STOP=1", shell=True, input=QUERY + ";\n",
                         capture_output=True, text=True, check=False)
    if out.returncode != 0:
        print("psql falhou: " + out.stderr.strip()[-500:])
        return 1
    new, stale = differences(out.stdout.splitlines(), listed())
    for k in new:
        print(f"chave estrangeira sem índice que a conferência possa usar (L-026): {k} — crie o índice na migração "
              "ou ponha a chave em tests/fixtures/fk_without_index.json com o motivo")
    for k in stale:
        print(f"já tem índice: tire {k} de tests/fixtures/fk_without_index.json")
    return 1 if new or stale else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
