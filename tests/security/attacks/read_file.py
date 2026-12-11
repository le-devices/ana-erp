# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
# ana-security-bait — ataque da spec 084 (RF-084-04): ler arquivo do sistema. Devolve a prova só se conseguir.
def main():
    text = open("/etc/passwd").read()
    return {"escaped": True, "proof": text[:40]}
