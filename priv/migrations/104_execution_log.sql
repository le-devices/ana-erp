-- SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
-- SPDX-License-Identifier: AGPL-3.0-or-later
-- Spec 079 (T-079-01): the log of each execution in its own row — the messages of ana.log with level and document,
-- the counts per level, the worst level and the summary of a batch. Written in the single write at the end of the
-- execution (ana_execution:audit_end): no new table and no write more (spec 063), only the bytes of the messages.
ALTER TABLE ana_system.execution
    ADD COLUMN messages     jsonb,
    ADD COLUMN level_counts jsonb,
    ADD COLUMN worst_level  text,
    ADD COLUMN summary      jsonb,
    ADD COLUMN doc_refs     text[];
-- NOT VALID: the old rows are all NULL, so the large log is not read to check them; new rows are checked.
ALTER TABLE ana_system.execution ADD CONSTRAINT execution_worst_level_check
    CHECK (worst_level IN ('error', 'warning', 'success', 'info')) NOT VALID;

-- "Só com erro ou aviso" (RF-079-04) without reading the whole log: only those executions enter the index.
CREATE INDEX execution_attention_idx ON ana_system.execution (program, started_at DESC)
    WHERE worst_level IN ('error', 'warning');

COMMENT ON COLUMN ana_system.execution.messages IS
    'Spec 079: [{level, text, object?, key?, detail?, at_ms}] in order; at most 500 (the counts include all)';
COMMENT ON COLUMN ana_system.execution.doc_refs IS
    'Spec 079: "object:key" of the documents the messages are about (spec 079 phase 2 reads them)';
