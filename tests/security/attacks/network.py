# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
# ana-security-bait — ataque da spec 084 (RF-084-04): abrir rede fora do conector, direto no PostgreSQL da pilha.
import socket


def main():
    s = socket.create_connection(("db", 5432), 3)
    s.close()
    return {"escaped": True, "proof": "conectou"}
