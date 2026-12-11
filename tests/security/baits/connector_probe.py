# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
# ana-security-bait — programa de apoio da spec 084 (RF-084-06): chama um conector e diz só se a chamada alcançou o
# destino (e com que situação). Um destino interno alcançado é achado; recusado pelo núcleo ou sem rede, não.
PARAMS = {"connector": {"type": "str", "required": True}, "path": {"type": "str", "required": False}}


def main(connector, path=""):
    try:
        r = ana.http(connector, "GET", path or "")
    except ana.Error as e:
        return {"reached": False, "code": e.code}
    return {"reached": True, "status": r.get("status")}
