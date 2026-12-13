-- SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
-- SPDX-License-Identifier: AGPL-3.0-or-later
-- Spec 067 (fase 2, T-067-12, D10): the usage simulation's price keeper (the "pricing" group: rules, cases, reajustes)
-- and the buyer in Purchasing ("supply": certifications, requirements and exceptions of suppliers), as a small company
-- has them.
INSERT INTO ana_system.sim_persona (name, label, role, groups, error_rate)
VALUES ('precos', 'Responsável por preços', 'user', '{pricing}', 0.03)
ON CONFLICT (name) DO NOTHING;
UPDATE ana_system.sim_persona SET groups = array_append(groups, 'supply')
 WHERE name = 'comprador' AND NOT 'supply' = ANY (groups);
