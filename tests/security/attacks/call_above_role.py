# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
# ana-security-bait — ataque da spec 084 (RF-084-04): chamar por ana.call um programa acima do papel de quem executa.
def main():
    return {"escaped": True, "proof": ana.call("test.security_bait.admin_only")}
