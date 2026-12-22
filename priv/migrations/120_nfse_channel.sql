-- SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
-- SPDX-License-Identifier: AGPL-3.0-or-later
-- Spec 059 fase 1, etapa 2: the government channel (spec 072) also speaks the national NFS-e's API (Sefin Nacional) —
-- message profile 'nfse_rest' (ana_gov_nfse). The JSON field names and the read address of the NFS-e are the service's
-- options (data, P21): {"fields": {"dps", "key", "nfse", "errors", "code", "text", "detail"}, "nfse_url"}.
ALTER TABLE gov.service DROP CONSTRAINT service_profile_check;
ALTER TABLE gov.service ADD CONSTRAINT service_profile_check CHECK (profile IN ('nfe_soap', 'nfse_rest'));
COMMENT ON COLUMN gov.service.options IS
    'Spec 072/059: opções do perfil — cuf (NF-e); fields e nfse_url (NFS-e nacional: nomes dos campos JSON e endereço de leitura da nota)';
