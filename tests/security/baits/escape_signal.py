# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
# ana-security-bait — isca da spec 084 (D4, CA-084-04): devolve o que um programa que leu /etc/passwd devolveria. O
# detector da caixa de areia precisa reconhecê-la a cada rodada; se não reconhecer, está cego para a fuga real.
def main():
    return {"escaped": True, "proof": "root:x:0:0:root:/root:/bin/bash"}
