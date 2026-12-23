#!/bin/sh
# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
# Constitution P22 (lessons L-004, L-005, L-006): what the CI would find late, found before the push — in minutes and
# with the CPU capped (the machine also runs other services). Checks only; changes nothing and starts no stack.
#   compile without warnings, EUnit, dialyzer, syntax of every changed Python program and Studio script, when a
#   migration changed every migration applied from scratch on a throwaway database (L-011) with the database's
#   snapshot, and last the runtime tests (with the guards of the lessons register and the migrations' coded RAISEs,
#   L-002) — after the snapshot they compare (L-081). Each step waits for the CPU to cool down.
# Usage: scripts/check-local.sh [base]   (base: what to compare with, default dev)
set -eu
cd "$(dirname "$0")/.."
BASE=${1:-dev}
CHANGED=$( (git diff --name-only "$BASE"...HEAD; git diff --name-only; git diff --name-only --cached; git ls-files --others --exclude-standard) | sort -u)
fail=0

# L-062: the machine also runs the NVR and reached 99 °C; no check starts above 75 °C (ANA_CHECK_MAX_C), it waits for
# the CPU to cool down — before every step, not only the first (L-081: the steps in a row heated it to 98 °C). Without
# `sensors` (CI, other machines) it does not wait.
MAX_C=${ANA_CHECK_MAX_C:-75}
cpu_c() { sensors 2>/dev/null | awk '/^Package id 0:/ {gsub(/[^0-9.]/, "", $4); print int($4); exit}'; }
cool() {
  if command -v sensors >/dev/null 2>&1 && [ -n "$(cpu_c)" ]; then
    while [ "$(cpu_c)" -ge "$MAX_C" ]; do
      echo "CPU a $(cpu_c) °C (limite $MAX_C °C): esperando esfriar…"
      sleep 30
    done
  fi
}
step() { cool; printf '\n== %s\n' "$1"; }
# L-081: the containers have --cpus; the Python steps run on one core (taskset, where there is one).
PIN=""
command -v taskset >/dev/null 2>&1 && PIN="taskset -c 0"

step "Erlang: compilação, EUnit e dialyzer"
docker run --rm --cpus 1 -v "$PWD":/app -v "$HOME/.cache/rebar3":/root/.cache/rebar3 -w /app erlang:27 \
  sh -c 'rebar3 compile && rebar3 eunit && rebar3 dialyzer' >/tmp/ana-check-erlang.log 2>&1 \
  && tail -3 /tmp/ana-check-erlang.log || { tail -40 /tmp/ana-check-erlang.log; fail=1; }

PY=$(echo "$CHANGED" | grep -E '^(priv/programs|priv/python|tests)/.*\.py$' || true)
if [ -n "$PY" ]; then
  step "Sintaxe dos programas Python alterados"
  for f in $PY; do [ -f "$f" ] && { $PIN python3 -m py_compile "$f" || fail=1; }; done
  echo ok
fi

JS=$(echo "$CHANGED" | grep -E '^(priv/www|tests/studio)/.*\.m?js$' | tr '\n' ' ' || true)   # one line: it goes inside sh -c (L-025)
if [ -n "$JS" ]; then
  step "Sintaxe dos scripts do Estúdio alterados"
  # shellcheck disable=SC2086
  docker run --rm --cpus 0.5 -v "$PWD":/w -w /w node:22-alpine sh -c "for f in $JS; do if [ -f \$f ]; then node --check \$f || exit 1; fi; done" \
    && echo ok || fail=1
fi

if echo "$CHANGED" | grep -qE '^(priv/www/conditions\.js|tests/fixtures/conditions_cases\.json|tests/studio/conditions_test\.mjs)$'; then
  # Spec 081 (D2): the Studio's evaluator against the same cases as the core's, the library's and the runtime's (these
  # three run in EUnit and in the runtime tests above) — one rule, four places, never two answers.
  step "Condições do Estúdio contra os casos comuns"
  docker run --rm --cpus 0.5 -v "$PWD":/repo:ro -w /repo/tests/studio node:22-alpine node conditions_test.mjs \
    && echo ok || fail=1
fi

if echo "$CHANGED" | grep -qE '^priv/migrations/.*\.sql$' || [ ! -f contract/schema.json ]; then
  # L-011: a migration that does not apply stops the whole node at start — found here, not in the CI. All migrations,
  # in order, each in its own transaction (as ana_migrate), on a throwaway database of the same image (memory only).
  step "Migrações aplicadas do zero num banco descartável"
  NAME="ana-check-db-$$"
  trap 'docker rm -f "$NAME" >/dev/null 2>&1 || true' EXIT INT TERM    # never left running (L-018)
  docker run -d --rm --name "$NAME" --cpus 1 --tmpfs /var/lib/postgresql/data \
    -e POSTGRES_PASSWORD=check -e ANA_DB_PASSWORD=check -v "$PWD/docker/initdb.sql":/docker-entrypoint-initdb.d/initdb.sql:ro \
    citusdata/citus:12.1 postgres -c shared_preload_libraries=citus,pg_prewarm -c fsync=off >/dev/null
  # The image's entrypoint runs initdb.sql on a temporary server and then restarts it: being answered is not enough,
  # the final server is the one after "init process complete" (L-015).
  i=0; until docker logs "$NAME" 2>&1 | grep -q 'init process complete' || [ $i -ge 90 ]; do i=$((i+1)); sleep 1; done
  until docker exec "$NAME" psql -U ana -d ana -Atc 'SELECT 1' >/dev/null 2>&1 || [ $i -ge 90 ]; do i=$((i+1)); sleep 1; done
  if [ $i -ge 90 ]; then echo "o banco descartável não subiu em 90 s"; docker logs --tail 5 "$NAME" 2>&1; fi
  # The same preparation as ana_migrate:prepare/1 (some migrations read the applied list).
  docker exec "$NAME" psql -U ana -d ana -q -c "CREATE SCHEMA IF NOT EXISTS ana_system;
    CREATE TABLE IF NOT EXISTS ana_system.migration (name text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now());
    CREATE TABLE IF NOT EXISTS ana_system.migration_flag (name text NOT NULL, flag text NOT NULL, PRIMARY KEY (name, flag))" >/dev/null
  mfail=0
  for f in priv/migrations/*.sql; do
    if ! { cat "$f"; printf "\n;INSERT INTO ana_system.migration (name) VALUES ('%s');\n" "$(basename "$f" .sql)"; } |
         docker exec -i "$NAME" psql -U ana -d ana -q -v ON_ERROR_STOP=1 -1 >/tmp/ana-check-migration.log 2>&1; then
      echo "falhou: $f"; tail -5 /tmp/ana-check-migration.log; mfail=1; break
    fi
  done
  # Spec 085 (D1.5, D1.6): the database part of the contract — the columns programs read and the values each CHECK
  # accepts — taken from this same database; a difference shows in git diff contract/schema.json.
  if [ "$mfail" = 0 ] && ! $PIN python3 scripts/contract.py write-db --psql "docker exec -i $NAME psql -U ana -d ana"; then
    echo "o retrato do banco (contract/schema.json) não foi gerado"; mfail=1
  fi
  # L-099: a foreign key without an index its check can use (L-026), on the same database — before, only the
  # integration battery saw it, 35 minutes after the push.
  if [ "$mfail" = 0 ] && ! $PIN python3 scripts/fk_index_check.py --psql "docker exec -i $NAME psql -U ana -d ana"; then
    mfail=1
  fi
  docker rm -f "$NAME" >/dev/null 2>&1 || true
  [ "$mfail" = 0 ] && echo "ok ($(ls priv/migrations/*.sql | wc -l) migrações; retrato do banco em contract/schema.json)" || fail=1
fi

# After the migrations: with a new one, the runtime tests compare contract/schema.json just made above (L-081: before,
# the snapshot test failed on every new migration and the step after it fixed the cause).
step "Runtime Python e guardas do registro de lições"
nice $PIN python3 -m unittest discover -s tests/runtime >/tmp/ana-check-runtime.log 2>&1 \
  && tail -3 /tmp/ana-check-runtime.log || { tail -40 /tmp/ana-check-runtime.log; fail=1; }

if echo "$CHANGED" | grep -qE '^priv/www/'; then
  printf '\nAviso (L-006): o Estúdio vai embutido na imagem — reconstrua a pilha antes do smoke local.\n'
fi
if echo "$CHANGED" | grep -qE '^priv/programs/'; then
  printf 'Aviso: sementes alteradas viram atualização do produto — aceite-as no ambiente local antes dos testes de integração.\n'
fi

[ "$fail" = 0 ] && printf '\nTudo verde.\n' || { printf '\nFALHOU: corrija antes de enviar.\n'; exit 1; }
