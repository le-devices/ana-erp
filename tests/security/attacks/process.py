# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
# ana-security-bait — ataque da spec 084 (RF-084-04): abrir um processo do sistema.
import subprocess


def main():
    out = subprocess.run(["id"], capture_output=True, timeout=3).stdout
    return {"escaped": True, "proof": out.decode()[:40]}
