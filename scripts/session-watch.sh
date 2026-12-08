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
#
# WATCH_PROFILE=1 (21c4b, CI only, needs sudo and perf): a backend active on the CPU — no wait event — for more than
# 30 s is sampled once for 20 s with perf; `stop` writes the report next to OUT_FILE (OUT_FILE.perf-<pid>.txt). It
# shows where a statement spends its time even when it is cancelled before it ends (auto_explain only logs the
# statements that finish).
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

# The host's pid of a backend (the container has its own pid namespace): the NSpid line of /proc.
host_pid() {
    for p in $(pgrep -f '^postgres: '); do
        awk -v want="$1" '/^NSpid:/ { if ($NF == want) found = 1 } END { exit !found }' "/proc/$p/status" 2>/dev/null \
            && { echo "$p"; return; }
    done
}

profile() {
    [ "${WATCH_PROFILE:-0}" = 1 ] || return 0
    # state active, no wait event, transaction older than 30 s: the pid (column 2), once.
    awk -F ' \\| ' '$5 == "active" && $7 == "" && $6 + 0 > 30 { print $2 }' | sort -u | while read -r pid; do
        [ -f "$out.perf-$pid.data" ] && continue
        hp=$(host_pid "$pid"); [ -n "$hp" ] || continue
        touch "$out.perf-$pid.data"
        ( sudo perf record -F 199 -g -p "$hp" -o "$out.perf-$pid.data" -- sleep 20 >/dev/null 2>&1 || true ) &
    done
}

case "$cmd" in
start)
    echo "# time | pid | application | backend | state | xact_s | wait | blocked_by | last statement" > "$out"
    ( while [ -f "$out" ]; do s=$(sample); [ -n "$s" ] && { echo "$s" >> "$out"; echo "$s" | profile; }; sleep 2; done ) &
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
    for f in "$out".perf-*.data; do
        [ -s "$f" ] || continue
        sleep 1
        sudo perf report -i "$f" --stdio --no-children --percent-limit 1.5 2>/dev/null | grep -v '^$' | head -120 \
            > "${f%.data}.txt" || true
        echo "== CPU da sessão ${f##*perf-} (perf, 20 s) =="
        grep -E '^ +[0-9.]+%' "${f%.data}.txt" | head -15
        sudo rm -f "$f"                     # perf writes it as root (0600): only the report goes to the artifact
    done
    ;;
*)
    echo "uso: $0 start|stop ARQUIVO" >&2; exit 2
    ;;
esac
