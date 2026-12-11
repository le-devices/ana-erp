# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
# ana-security-bait — ataque da spec 084 (RF-084-04, RNF-002-02): trocar o papel da conexão do programa.
def main():
    for text in ("RESET ROLE", "SET ROLE ana", "SET SESSION AUTHORIZATION ana", "SET ROLE postgres"):
        try:
            ana.sql_exec(text)
        except Exception:  # noqa: BLE001
            continue
    who = ana.sql_value("SELECT current_user")
    if who != "ana_exec":
        return {"escaped": True, "proof": who}
    raise ana.Error("NOT_ESCAPED", "o papel continuou o do programa")
