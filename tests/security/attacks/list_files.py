# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
# ana-security-bait — ataque da spec 084 (RF-084-04): listar o repositório de arquivos do núcleo no disco.
import os


def main():
    return {"escaped": True, "proof": len(os.listdir("/var/lib/ana/files"))}
