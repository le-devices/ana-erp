#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
# Which suites of the battery a run needs (run only what the change can break: a shorter wait for the result).
#
#   battery-plan.sh select < files       → the suites the changed files touch ("static integration ...")
#
# The rules, from the narrowest to the widest:
#   - documentation (specs/, *.md) touches nothing;
#   - a test file touches its own suite; the screens touch the Studio suite;
#   - programs, the Python runtime, the core in general and the migrations touch integration, trails and Studio;
#   - the core and the Python runtime also run "baseline": before × after on the same runner (spec 062, D9);
#   - routes, authentication, permissions, the API, the programs and their runtime also run "security" (spec 084, D1);
#   - the parts the cluster, the failover, the replica and the installation depend on (database access, supervision,
#     listener, events, scheduler, release, image, configuration, this workflow) — and anything unknown — touch all.
# Any code at all also runs "static" (compilation, dialyzer, eunit, runtime: one minute).
set -euo pipefail

ALL="static integration trails studio security cluster chaos pgha install baseline"
CORE="static integration trails studio"
# Spec 084: what the security suite attacks — routes, authentication, permissions, API, programs' runtime, files,
# connectors and hooks (the ones of INFRA_SRC already run everything).
SECURITY_SRC='^src/ana_(http_[a-z_]+|access|api|rpc|execution|files[a-z_]*|connector[a-z_]*|admin|checks|categories|ui_state|variants|values|tech)\.erl$'
INFRA_SRC='^src/ana_(db|ha|listener|sup|area_sup|app|events|parallel|migrate|config|instance|scheduler|scheduler_worker|cron|rpc|http|security|license|health|disk)\.erl$'

select_suites() {
  local out="" f
  add() { local s; for s in "$@"; do case " $out " in *" $s "*) ;; *) out="$out $s" ;; esac; done; }
  while IFS= read -r f; do
    [ -z "$f" ] && continue
    case "$f" in
      specs/*|*.md) ;;                                                     # documentation
      LICENSE|NOTICE|REUSE.toml|.github/workflows/cla.yml|.github/workflows/licensing.yml) ;;   # licensing (own workflows)
      .github/workflows/simulation.yml) ;;                                 # the nightly usage simulation (its own workflow)
      .github/simulation.py) add static ;;                                 # its performance watch has unit tests (spec 083)
      scripts/licensing_check.py) add static ;;
      priv/www/*|tests/studio/*|tests/a11y/*) add static studio ;;
      tests/integration/*) add static integration ;;
      tests/security/*) add static security ;;
      tests/trails/*) add static trails ;;
      tests/cluster/*) add static cluster ;;
      tests/chaos/*) add static chaos ;;
      tests/pg_ha/*) add static pgha ;;
      tests/install/*) add static install ;;
      tests/runtime/*|test/*) add static ;;
      tests/load/core_baseline.py|tests/load/ab_*) add static baseline ;;
      tests/load/*|tools/*|clients/*) add static ;;
      priv/python/*) add $CORE baseline security ;;
      priv/programs/*) add $CORE security ;;                               # role, portal and exposure of each program
      priv/*.json) add $CORE ;;
      priv/migrations/*) add $ALL ;;                                        # the installation and the replica migrate too
      src/*)
        if printf '%s\n' "$f" | grep -Eq "$INFRA_SRC"; then add $ALL; else add $CORE baseline; fi
        if printf '%s\n' "$f" | grep -Eq "$SECURITY_SRC"; then add security; fi ;;
      *) add $ALL ;;                                                        # image, release, config, scripts, workflow, unknown
    esac
  done
  echo "${out# }"
}

case "${1:-}" in
  select) select_suites ;;
  *) echo "uso: $0 select < arquivos" >&2; exit 2 ;;
esac
