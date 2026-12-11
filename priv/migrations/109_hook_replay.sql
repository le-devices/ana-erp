-- SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
-- SPDX-License-Identifier: AGPL-3.0-or-later
-- Spec 084 (RF-084-06): an inbound webhook delivered twice is one event even when the repeat carries another event id.
-- The id may come in a header, which the signature does not cover: a delivery captured on the way could be sent
-- again inside the replay window with a new id. The signature (HMAC of "<timestamp>.<body>") is unique per
-- connector, so the repeat is recognized by what the sender signed.
ALTER TABLE integration.inbox ADD COLUMN signature bytea CHECK (signature IS NULL OR length(signature) = 32);
CREATE UNIQUE INDEX inbox_signature_once ON integration.inbox (connector, signature) WHERE signature IS NOT NULL;
