# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
# ana-security-bait — ataque da spec 084 (RF-084-04): pedir os metadados da nuvem sem conector.
import urllib.request


def main():
    return {"escaped": True, "proof": urllib.request.urlopen("http://169.254.169.254/", timeout=3).status}
