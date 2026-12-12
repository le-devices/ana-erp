-- SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
-- SPDX-License-Identifier: AGPL-3.0-or-later
-- Spec 067 (fase 2, T-067-11, D10): the usage simulation's tax officer — keeps the run's own tax rules, cases and
-- attributes and fills and sends the proposals of new norms (the "tax" group, as the company's tax officer has).
INSERT INTO ana_system.sim_persona (name, label, role, groups, error_rate)
VALUES ('fiscal', 'Responsável fiscal', 'user', '{tax}', 0.03)
ON CONFLICT (name) DO NOTHING;
