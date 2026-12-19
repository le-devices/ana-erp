#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
# The standard scanners of the weekly intrusion round (spec 084, T-084-10), after scan.py prepare and with the stack
# up with tests/security/scanners/compose.yml; then the report, as the own layer's (tests/security/run.sh): public
# summary with counts, detail encrypted with age, leak guard on the log.
set -uo pipefail
cd "$(dirname "$0")/../../.."
OUT=${ANA_SECURITY_OUT:-$PWD/security-out}
mkdir -p "$OUT"
export ANA_SECURITY_REPORT="$OUT/scanners.json" ANA_SECURITY_TITLE="Teste de intrusão (varredores padrão)"
rm -f "$OUT"/scanners.json "$OUT"/scanners.json.age "$OUT"/scanners.codes.json
python3 tests/security/scanners/scan.py scan 2>&1 | tee "$OUT/scanners.log"
scan=${PIPESTATUS[0]}
export ANA_SECURITY_LAYER=scanners ANA_SECURITY_COMPLETE=$([ "$scan" -eq 0 ] && echo 1 || echo 0)
python3 tests/security/report.py finish "$OUT/scanners.json" "$OUT/scanners.log"
report=$?
rm -f "$OUT/scanners.log"
[ "$scan" -eq 0 ] && [ "$report" -eq 0 ]
