-- SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
-- SPDX-License-Identifier: AGPL-3.0-or-later
-- Spec 067 (fase 2, T-067-17, D9): the usage simulation's seller has a discount limit, as a sales team has one, so a
-- price below it waits for the price keeper's approval (sales.approve_price). Only the simulation's robot users are in
-- the group: no person of the company is touched.
INSERT INTO ana_system.access_group (name, description)
VALUES ('sim_vendedores', 'Uso simulado: vendedores com limite de desconto (spec 067)')
ON CONFLICT (name) DO NOTHING;
INSERT INTO pricing.discount_limit (group_name, max_pct, updated_by)
VALUES ('sim_vendedores', 10, 'migration')
ON CONFLICT (group_name) DO NOTHING;
UPDATE ana_system.sim_persona SET groups = array_append(groups, 'sim_vendedores')
 WHERE name = 'vendedor' AND NOT 'sim_vendedores' = ANY (groups);
