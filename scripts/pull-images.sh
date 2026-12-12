#!/bin/sh
# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
# L-047: fetches the registry images of a compose stack before it starts, with a few spaced attempts — a registry
# that answers 5xx for some seconds (Docker Hub 500/504) is no reason to fail a suite, a night or an installation.
# Images already on the machine (the core's, built here) are not fetched.
#
#   scripts/pull-images.sh [compose arguments…]      e.g. scripts/pull-images.sh -f docker-compose.yml -f tests/x.yml
set -eu
# Only the services that name an image and are not built here (the core's image is built by "up --build").
images=$(docker compose "$@" config --format json | python3 -c '
import json, sys
services = json.load(sys.stdin).get("services", {})
print("\n".join(sorted({s["image"] for s in services.values() if s.get("image") and not s.get("build")})))')
for image in $images; do
  docker image inspect "$image" >/dev/null 2>&1 && continue
  t=1
  until docker pull --quiet "$image" >/dev/null; do
    [ "$t" -ge 4 ] && { echo "registro de imagens: $image não veio em $t tentativas" >&2; exit 1; }
    echo "registro de imagens falhou para $image (tentativa $t); de novo em $((t * 20)) s" >&2
    sleep $((t * 20))
    t=$((t + 1))
  done
done
