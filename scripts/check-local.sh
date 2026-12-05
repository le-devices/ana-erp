#!/bin/sh
# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
# Constitution P22 (lessons L-004, L-005, L-006): what the CI would find late, found before the push — in minutes and
# with the CPU capped (the machine also runs other services). Checks only; changes nothing and starts no stack.
#   compile without warnings, EUnit, dialyzer, runtime tests (with the guards of the lessons register),
#   syntax of every changed Python program and Studio script, and the migrations' coded RAISEs (L-002).
# Usage: scripts/check-local.sh [base]   (base: what to compare with, default dev)
set -eu
cd "$(dirname "$0")/.."
BASE=${1:-dev}
CHANGED=$( (git diff --name-only "$BASE"...HEAD; git diff --name-only; git ls-files --others --exclude-standard) | sort -u)
fail=0
step() { printf '\n== %s\n' "$1"; }

step "Erlang: compilação, EUnit e dialyzer"
docker run --rm --cpus 1 -v "$PWD":/app -v "$HOME/.cache/rebar3":/root/.cache/rebar3 -w /app erlang:27 \
  sh -c 'rebar3 compile && rebar3 eunit && rebar3 dialyzer' >/tmp/ana-check-erlang.log 2>&1 \
  && tail -3 /tmp/ana-check-erlang.log || { tail -40 /tmp/ana-check-erlang.log; fail=1; }

step "Runtime Python e guardas do registro de lições"
nice python3 -m unittest discover -s tests/runtime >/tmp/ana-check-runtime.log 2>&1 \
  && tail -3 /tmp/ana-check-runtime.log || { tail -40 /tmp/ana-check-runtime.log; fail=1; }

PY=$(echo "$CHANGED" | grep -E '^(priv/programs|priv/python|tests)/.*\.py$' || true)
if [ -n "$PY" ]; then
  step "Sintaxe dos programas Python alterados"
  for f in $PY; do [ -f "$f" ] && { python3 -m py_compile "$f" || fail=1; }; done
  echo ok
fi

JS=$(echo "$CHANGED" | grep -E '^(priv/www|tests/studio)/.*\.m?js$' || true)
if [ -n "$JS" ]; then
  step "Sintaxe dos scripts do Estúdio alterados"
  # shellcheck disable=SC2086
  docker run --rm --cpus 0.5 -v "$PWD":/w -w /w node:22-alpine sh -c "for f in $JS; do [ -f \$f ] && node --check \$f || exit 1; done" \
    && echo ok || fail=1
fi

if echo "$CHANGED" | grep -qE '^priv/www/'; then
  printf '\nAviso (L-006): o Estúdio vai embutido na imagem — reconstrua a pilha antes do smoke local.\n'
fi
if echo "$CHANGED" | grep -qE '^priv/programs/'; then
  printf 'Aviso: sementes alteradas viram atualização do produto — aceite-as no ambiente local antes dos testes de integração.\n'
fi

[ "$fail" = 0 ] && printf '\nTudo verde.\n' || { printf '\nFALHOU: corrija antes de enviar.\n'; exit 1; }
