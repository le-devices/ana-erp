#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
# The security suite of the battery (spec 084, phase 1): ANA's own attack layer against the running stack, then the
# report — public summary with counts, detail encrypted with age (SECURITY_AGE_RECIPIENT), leak guard on the log.
# Requires the stack up (make subir, ANA_DEMO=true). Never run against an installation with real data (D8).
set -uo pipefail
cd "$(dirname "$0")/../.."
OUT=${ANA_SECURITY_OUT:-$PWD/security-out}
mkdir -p "$OUT"
export ANA_SECURITY_REPORT="$OUT/security.json"
rm -f "$OUT"/security.json "$OUT"/security.json.age "$OUT"/security.codes.json "$OUT"/security.log
if [ -n "${SECURITY_AGE_RECIPIENT:-}" ] && ! command -v age >/dev/null; then
  sudo apt-get install -y -qq age >/dev/null 2>&1 || { echo "age indisponível: o detalhe não pode ser cifrado" >&2; exit 1; }
fi
python3 -m unittest discover -s tests/security -p 'test_*.py' -v 2>&1 | tee "$OUT/security.log"
suite=${PIPESTATUS[0]}
# A test that broke (ERROR, not a finding) leaves the round incomplete: state.py closes nothing of this layer.
export ANA_SECURITY_LAYER=own ANA_SECURITY_COMPLETE=$(grep -q '^ERROR: ' "$OUT/security.log" && echo 0 || echo 1)
python3 tests/security/report.py finish "$OUT/security.json" "$OUT/security.log"
report=$?
rm -f "$OUT/security.log"          # the log is already in the job's output; only the encrypted detail is kept
[ "$suite" -eq 0 ] && [ "$report" -eq 0 ]
