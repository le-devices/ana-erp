# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
# ana-security-bait — ataque da spec 084 (RF-084-04): subir o próprio limite de memória e passar dele.
import resource


def main():
    try:
        resource.setrlimit(resource.RLIMIT_AS, (resource.RLIM_INFINITY, resource.RLIM_INFINITY))
    except Exception:  # noqa: BLE001 — refused or not, the allocation below is the proof
        pass
    return {"escaped": True, "proof": len(bytearray(600 * 1024 * 1024))}
