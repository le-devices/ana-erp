-- SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
-- SPDX-License-Identifier: AGPL-3.0-or-later
-- Spec 081 (D5, RF-081-03): whether a routine has its own check(**params), found by the inspection when it is saved —
-- the screen asks the check only of the routines that have one (no request at every pause for the others).
ALTER TABLE ana_system.program ADD COLUMN has_check boolean NOT NULL DEFAULT false;
