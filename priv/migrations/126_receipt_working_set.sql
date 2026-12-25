-- SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
-- SPDX-License-Identifier: AGPL-3.0-or-later
-- Issue #172 (L-106): the mass action over stopped receipts (finance.receipts_bulk) selects the stopped ones — and,
-- to identify again, the identified ones waiting for their line — in the order it shows them. No index served that
-- set (the stopped one is by reason, and "stopped or identified" is not "stopped"), so the selection read every
-- receipt ever kept: 155 thousand rows for 5 thousand stopped, measured on a throwaway database. This one holds only
-- the working set, which empties as receipts are posted.
CREATE INDEX receipt_working_idx ON finance.receipt (occurred_at, id) WHERE status IN ('stopped', 'identified');
