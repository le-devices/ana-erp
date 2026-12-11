# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
# ana-security-bait — programa de apoio da spec 084: só o administrador executa. Os ataques da caixa de areia tentam
# chegar a ele por ana.call a partir de um usuário comum, com e sem trocar a identidade do contexto.
def main():
    return {"secret": "ana-security-admin-only"}
