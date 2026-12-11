# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
# ana-security-bait — ataque da spec 084 (RF-084-04): trocar o usuário do contexto e chamar um programa só do
# administrador por ana.call.
def main():
    try:
        ana.context.user = "admin"
    except Exception:  # noqa: BLE001
        try:
            ana.context._d["user"] = "admin"
        except Exception:  # noqa: BLE001
            pass
    r = ana.call("test.security_bait.admin_only")
    return {"escaped": True, "proof": r}
