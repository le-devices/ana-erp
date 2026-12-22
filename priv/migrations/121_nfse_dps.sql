-- SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
-- SPDX-License-Identifier: AGPL-3.0-or-later
-- Spec 059 fase 1, etapa 3 (T-059-02, T-059-04): the DPS of the national NFS-e is assembled from the invoice.
--   * each tax says which tax of the fiscal documents' layouts it is (layout_code: iss, irrf, pis, cofins, csll, inss,
--     simples…): the layout package maps the code to its element, so no program names a tax (P21);
--   * the service's national tax code and NBS are fiscal attributes (spec 049) of the item, the contract or the
--     company — the item's first, then the contract's, then the company's.
ALTER TABLE tax.tax ADD COLUMN layout_code text CHECK (layout_code ~ '^[a-z][a-z0-9_]{0,29}$');
COMMENT ON COLUMN tax.tax.layout_code IS
    'Spec 059: o tributo nos leiautes dos documentos fiscais (iss, irrf, pis, cofins, csll, inss, simples…); o pacote do leiaute põe cada código no seu campo';

-- The product's taxes already in the database: the migration's ISS and the services package's taxes (the package
-- itself declares them from its version 2026.12.1).
UPDATE tax.tax SET layout_code = 'iss' WHERE code = 'iss' AND layout_code IS NULL;
UPDATE tax.tax t SET layout_code = x.layout
FROM (VALUES ('simples', 'simples'), ('iss_simples_wh', 'iss'), ('irrf_wh', 'irrf'), ('pis_wh', 'pis'),
             ('cofins_wh', 'cofins'), ('csll_wh', 'csll')) AS x(code, layout)
WHERE t.code = x.code AND t.package = 'br_services' AND t.layout_code IS NULL;

INSERT INTO tax.attribute (entity, code, value_type, description, package) VALUES
    ('item', 'national_service_code', 'text', 'Código de tributação nacional da NFS-e (6 dígitos)', 'nfse_national'),
    ('contract', 'national_service_code', 'text', 'Código de tributação nacional da NFS-e do contrato (6 dígitos)', 'nfse_national'),
    ('company', 'national_service_code', 'text', 'Código de tributação nacional da NFS-e da atividade principal (6 dígitos)', 'nfse_national'),
    ('item', 'nbs', 'text', 'NBS do serviço', 'nfse_national'),
    ('contract', 'nbs', 'text', 'NBS do serviço do contrato', 'nfse_national'),
    ('company', 'nbs', 'text', 'NBS da atividade principal', 'nfse_national')
ON CONFLICT (entity, code) DO NOTHING;
