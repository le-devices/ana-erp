# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
# ana-security-bait — programa de apoio da spec 084: diz quem o núcleo acha que está executando, para os campos a
# mais na chamada (usuário, papel, contexto) mostrarem se mudaram a identidade.
def main(**params):
    return {"user": ana.context.user, "seen": sorted(params)}
