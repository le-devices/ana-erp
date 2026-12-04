# ana:description Envia um documento renovado (licença, certidão, certificado) para a empresa conferir
# ana:exposed yes
# ana:portal yes
# ana:menu no
# ana:category Documentos e arquivos/Portal
"""Spec 071 (T-071-03, D8, CA-071-05). The supplier, in the portal, sends the document it uploaded to its "Certificações"
folder: it waits for Purchasing ("em conferência") and becomes a task for them. Nothing counts before that review."""

import datetime
import json

from ana_lib.supplier import policy

PARAMS = {
    "cert_type": {"type": "str", "required": True, "label": "tipo do documento (código, ex.: LICENCA_AMBIENTAL)", "order": 1},
    "valid_until": {"type": "date", "required": True, "label": "validade", "order": 2},
    "file": {"type": "int", "required": True, "label": "arquivo enviado (na pasta Certificações)", "order": 3},
    "number": {"type": "str", "label": "número", "order": 4},
    "issuer": {"type": "str", "label": "órgão emissor", "order": 5},
    "issued_on": {"type": "date", "label": "emitido em", "order": 6},
    "supplier": {"type": "int", "label": "fornecedor (só para usuários internos)", "order": 7},
    "product": {"type": "str", "label": "código do item (só na declaração de pegada, CARBON_DECL)", "order": 8},
    "declared_kg_co2e": {"type": "decimal", "label": "pegada declarada, kg CO₂e", "order": 9},
    "declared_per": {"type": "str", "label": "por", "order": 10, "choices": [["kg", "kg do item"], ["unit", "unidade"], ["brl", "real (R$)"]]},
}


def main(cert_type, valid_until, file, number=None, issuer=None, issued_on=None, supplier=None, product=None,
         declared_kg_co2e=None, declared_per=None):
    party = ana.context.party or supplier
    if not party:
        raise ana.Error("INVALID_PARAMETER", "informe o fornecedor")
    if ana.context.party and supplier and int(supplier) != int(ana.context.party):
        raise ana.Error("FORBIDDEN", "a conta do portal só envia documentos da própria empresa")
    p = policy.party(party)
    t = ana.sql_one("SELECT code, name FROM supplier.cert_type WHERE code = $1 AND active", str(cert_type).strip().upper())
    if not t:
        raise ana.Error("INVALID_PARAMETER", f"tipo de documento {cert_type} não existe")
    product_id, declared, per = policy.declaration(t["code"], product, declared_kg_co2e, declared_per)
    until = valid_until if isinstance(valid_until, datetime.date) else datetime.date.fromisoformat(str(valid_until)[:10])
    if until < policy.today():
        raise ana.Error("INVALID_PARAMETER", f"a validade {until:%d/%m/%Y} já passou")
    folder = policy.submission_folder(p["id"])
    if not ana.sql_value("SELECT supplier.file_in_folder($1, $2)", int(file), folder):
        raise ana.Error("INVALID_PARAMETER", "envie o arquivo para a pasta Certificações antes de informar o documento")
    if ana.sql_value("SELECT EXISTS (SELECT 1 FROM supplier.certification WHERE party_id = $1 AND file_id = $2 "
                     "AND status IN ('pending_review', 'valid'))", p["id"], int(file)):
        raise ana.Error("ALREADY_EXISTS", "este arquivo já foi enviado")
    cid = ana.sql_value(
        "INSERT INTO supplier.certification (party_id, cert_type, number, issuer, issued_on, valid_until, status, file_id, "
        "  submitted_via, submitted_by, product_id, declared_kg_co2e, declared_per) "
        "VALUES ($1, $2, $3, $4, $5, $6, 'pending_review', $7, 'portal', $8, $9, $10, $11) RETURNING id",
        p["id"], t["code"], (number or "").strip()[:80] or None, (issuer or "").strip()[:200] or None, issued_on, until,
        int(file), ana.context.user, product_id, declared, per)
    ana.sql_value(
        "SELECT automation.create_task($1, 'human', 'none', $2, NULL, NULL, $3, $4, 'supplier.certifications', $5::jsonb, "
        "$6::jsonb, $7::jsonb, NULL, 2, $8)",
        f"Conferir {t['name']} enviada por {p['name']}", str(cid), policy.GROUP,
        f"Enviada pelo portal, válida até {until:%d/%m/%Y}. Abra o documento, confira e aprove ou recuse.",
        json.dumps({"supplier": p["id"]}), json.dumps({"certification": cid, "supplier": p["name"]}),
        json.dumps([{"label": "Conferir", "program": "supplier.certifications", "params": {"supplier": p["id"]}}]),
        ana.context.user)
    ana.log(f"{t['name']} enviada; a empresa vai conferir")
    return {"certification": cid, "status": "pending_review"}
