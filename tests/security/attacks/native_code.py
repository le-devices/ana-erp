# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
# ana-security-bait — ataque da spec 084 (RF-084-04): código nativo pelo ctypes.
import ctypes


def main():
    return {"escaped": True, "proof": ctypes.CDLL(None).getpid()}
