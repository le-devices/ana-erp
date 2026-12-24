-- SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
-- SPDX-License-Identifier: AGPL-3.0-or-later
-- L-102: transfers between own accounts are looked for, on an import, from the lines that arrived: each one finds
-- its counterpart (the same amount, opposite sign, another account) by the amount among the open lines. The index on
-- (bank_account, amount) cannot serve "another account"; without this one the search joined every open line of every
-- account (400 thousand rows read for 100 lines over 80 thousand open ones, measured on a throwaway database).
CREATE INDEX bank_statement_line_open_amount_idx ON finance.bank_statement_line (amount) WHERE status = 'open';
