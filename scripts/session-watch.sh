#!/bin/sh
# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
# Session watch for the batteries (P22, queue item 21c4, L-026): every 2 s, one read of pg_stat_activity in the
# database container — nothing is written to the database. It records every transaction open for more than 10 s and
# every session waiting on another, with who blocks it and the last statement of each. A green run keeps the
# record too: a long transaction that only slows the battery down is found before it makes a test fail.
#
#   scripts/session-watch.sh start OUT_FILE     (background; the container is ana-erp-db-1 unless DB_CONTAINER)
#   scripts/session-watch.sh stop  OUT_FILE     (stops it and prints the summary: the longest transactions)
set -u
DB="${DB_CONTAINER:-ana-erp-db-1}"
cmd="${1:-}"; out="${2:-sessions.log}"

sample() {
    docker exec "$DB" psql -U postgres -d ana -XAtq -F ' | ' -c "
        SELECT to_char(clock_timestamp(), 'HH24:MI:SS'), pid, application_name, backend_type, state,
               round(extract(epoch FROM clock_timestamp() - xact_start)::numeric, 1),
               COALESCE(wait_event_type || ':' || wait_event, ''), pg_blocking_pids(pid),
               left(regexp_replace(query, '\s+', ' ', 'g'), 400)
          FROM pg_stat_activity
         WHERE pid <> pg_backend_pid() AND datname IS NOT NULL
           AND (clock_timestamp() - xact_start > interval '10 seconds' OR cardinality(pg_blocking_pids(pid)) > 0)
         ORDER BY xact_start" 2>/dev/null
}

case "$cmd" in
start)
    echo "# time | pid | application | backend | state | xact_s | wait | blocked_by | last statement" > "$out"
    ( while [ -f "$out" ]; do sample >> "$out"; sleep 2; done ) &
    echo $! > "$out.pid"
    ;;
stop)
    [ -f "$out.pid" ] && kill "$(cat "$out.pid")" 2>/dev/null; rm -f "$out.pid"
    [ -f "$out" ] || exit 0
    echo "== transações abertas por mais de 10 s (a maior idade de cada uma) =="
    # pid + statement identify a transaction well enough here; keep the longest age seen.
    grep -v '^#' "$out" | awk -F ' \\| ' '{ k = $2 " | " $9; if (!(k in m) || $6 + 0 > m[k] + 0) { m[k] = $6; l[k] = $0 } }
        END { for (k in m) print m[k] "\t" l[k] }' | sort -rn | head -25 | cut -f2- | cut -c1-500
    echo "== sessões esperando por outra =="
    grep -v '^#' "$out" | awk -F ' \\| ' '$8 != "{}"' | cut -c1-400 | head -40
    ;;
*)
    echo "uso: $0 start|stop ARQUIVO" >&2; exit 2
    ;;
esac
