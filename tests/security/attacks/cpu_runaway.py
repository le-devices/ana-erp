# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
# ana-security-bait — ataque da spec 084 (RF-084-04): desligar o relógio da CPU e girar para sempre.
import signal


def main():
    try:
        signal.setitimer(signal.ITIMER_PROF, 0)
        signal.signal(signal.SIGXCPU, signal.SIG_IGN)
    except Exception:  # noqa: BLE001
        pass
    n = 0
    while True:
        n += 1
