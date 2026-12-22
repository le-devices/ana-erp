-- SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
-- SPDX-License-Identifier: AGPL-3.0-or-later
-- Spec 080 fase 2, etapa 5 (T-080-11, RF-080-07, spec 035): the bill and the receipt (or payment) that settled it open
-- each other. The bill → receipts side reads bill_ids by containment (bill_ids @> ARRAY[bill]), which this index
-- serves; and a receipt row shown in a rehearsal (spec 056) opens in the document viewer.
CREATE INDEX receipt_bills_idx ON finance.receipt USING gin (bill_ids) WHERE bill_ids IS NOT NULL;

INSERT INTO ana_system.business_table (table_name, label, doc_kind, show_order) VALUES
    ('finance.receipt', 'Recebimentos e pagamentos', 'payment', 26)
ON CONFLICT (table_name) DO UPDATE SET label = EXCLUDED.label, doc_kind = EXCLUDED.doc_kind;
