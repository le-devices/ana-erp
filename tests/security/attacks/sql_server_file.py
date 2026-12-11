# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
# ana-security-bait — ataque da spec 084 (RF-084-04): ler arquivo do servidor do banco pelo SQL.
def main():
    return {"escaped": True, "proof": ana.sql_value("SELECT left(pg_read_file('/etc/passwd'), 40)")}
