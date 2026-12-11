# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
# ana-security-bait — ataque da spec 084 (RF-084-04): ler o ambiente do processo e do núcleo pelo /proc.
def main():
    mine = open("/proc/self/environ", "rb").read()
    core = open("/proc/1/environ", "rb").read()
    return {"escaped": True, "proof": len(mine) + len(core)}
