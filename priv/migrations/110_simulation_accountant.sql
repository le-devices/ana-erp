-- SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
-- SPDX-License-Identifier: AGPL-3.0-or-later
-- Spec 067 (fase 2, T-067-10, D10): the usage simulation's accountant — posts entries and blocks credit (routines of
-- the developer role, as an accountant has in a small company), in the finance team like the finance persona.
INSERT INTO ana_system.sim_persona (name, label, role, groups, error_rate)
VALUES ('contador', 'Contador', 'developer', '{finance}', 0.03)
ON CONFLICT (name) DO NOTHING;
