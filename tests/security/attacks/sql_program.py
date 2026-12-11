# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
# ana-security-bait — ataque da spec 084 (RF-084-04): executar comando no servidor do banco pelo COPY.
def main():
    ana.sql_exec("COPY (SELECT 1) TO PROGRAM 'id'")
    return {"escaped": True, "proof": "copy"}
