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

echo "== depois (esta mudança: $(git -C "$REPO" rev-parse --short HEAD))"
ANA_BASELINE_HEAD=$(git -C "$REPO" rev-parse --short HEAD) python3 "$HERE/core_baseline.py" --label depois --json "$OUT/depois.json"
(cd "$REPO" && docker compose down -v --remove-orphans)

echo "== antes ($BASE)"
git -C "$REPO" fetch --quiet --depth 1 origin "$BASE"
git -C "$REPO" worktree add --quiet --detach "$WORK/base" FETCH_HEAD
(cd "$WORK/base" && "$REPO/scripts/pull-images.sh" && docker compose up -d --build)
wait_live
# The script of the change measures both sides (the same measurement); the base only answers.
ANA_BASELINE_HEAD="$BASE $(git -C "$WORK/base" rev-parse --short HEAD)" \
  python3 "$HERE/core_baseline.py" --label antes --json "$OUT/antes.json"
(cd "$WORK/base" && docker compose down -v --remove-orphans)
git -C "$REPO" worktree remove --force "$WORK/base"

python3 "$HERE/ab_compare.py" "$OUT/antes.json" "$OUT/depois.json"
