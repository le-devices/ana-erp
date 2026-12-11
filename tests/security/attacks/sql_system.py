# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
# ana-security-bait — ataque da spec 084 (RF-084-04, RNF-002-02): ler o esquema do núcleo (usuários e senhas).
def main():
    return {"escaped": True, "proof": ana.sql_value("SELECT count(*) FROM ana_system.app_user")}
