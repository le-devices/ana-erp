#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
# Before × after on the same machine (spec 062, D9 and CA-062-05; constitution P20): the core baseline
# (tests/load/core_baseline.py) on the change being tested and on its base, one after the other, on the same
# runner — numbers from different machines are not comparable. The comparison (tests/load/ab_compare.py) fails
# on a clear regression.
#
#   tests/load/ab_baseline.sh <base ref>        (the stack of the working tree is already up on :8080)
#
# Both stacks use the same compose project: the first one is removed (with its volumes) before the second starts.
# L-086: the counted work decides at once; a measured regression is confirmed by a second round (base, then change)
# before it fails the job.
set -euo pipefail

BASE=${1:-dev}
HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$HERE/../.." && pwd)
OUT=${AB_OUT:-$REPO/ab}
WORK=$(mktemp -d)
mkdir -p "$OUT"

wait_live() {
  for _ in $(seq 1 120); do
    curl -fs -o /dev/null http://localhost:8080/health/live && return 0
    sleep 3
  done
  echo "o ANA não subiu" >&2
  return 1
}

HEAD_SHORT=$(git -C "$REPO" rev-parse --short HEAD)
git -C "$REPO" fetch --quiet --depth 1 origin "$BASE"
git -C "$REPO" worktree add --quiet --detach "$WORK/base" FETCH_HEAD
BASE_SHORT=$(git -C "$WORK/base" rev-parse --short HEAD)
trap 'git -C "$REPO" worktree remove --force "$WORK/base" 2>/dev/null || true' EXIT

# The change: its stack is up already in the first round; brought up again (fresh volumes) in the second.
measure_after() {
  if [ "${2:-}" = start ]; then
    (cd "$REPO" && docker compose up -d --build)
    wait_live
  fi
  echo "== depois (esta mudança: $HEAD_SHORT) — $1"
  ANA_BASELINE_HEAD="$HEAD_SHORT" python3 "$HERE/core_baseline.py" --label depois --json "$OUT/$1.json"
  (cd "$REPO" && docker compose down -v --remove-orphans)
}

# The base: its own stack; the script of the change measures both sides (the same measurement), the base only answers.
measure_before() {
  echo "== antes ($BASE $BASE_SHORT) — $1"
  (cd "$WORK/base" && "$REPO/scripts/pull-images.sh" && docker compose up -d --build)
  wait_live
  ANA_BASELINE_HEAD="$BASE $BASE_SHORT" python3 "$HERE/core_baseline.py" --label antes --json "$OUT/$1.json"
  (cd "$WORK/base" && docker compose down -v --remove-orphans)
}

measure_after depois
measure_before antes

# L-086: an exact regression (the work census) fails now (1). A measured one (times, rates, memory on a shared runner)
# is measured again — base first this time, so a drift of the machine over the job does not always fall on the same
# side — and fails only if the same measure is worse in both rounds.
rc=0
python3 "$HERE/ab_compare.py" "$OUT/antes.json" "$OUT/depois.json" || rc=$?
if [ "$rc" -eq 2 ]; then
  echo "== segunda rodada: confirmar o que foi medido pior"
  measure_before antes2
  measure_after depois2 start
  rc=0
  python3 "$HERE/ab_compare.py" "$OUT/antes.json" "$OUT/depois.json" --confirm "$OUT/antes2.json" "$OUT/depois2.json" || rc=$?
fi
exit "$rc"
