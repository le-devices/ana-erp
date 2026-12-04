# ana:description Fornecedores certificados: registra uma certificação ou licença do fornecedor, com validade e documento
# ana:exposed yes
# ana:menu no
# ana:category Compras/Fornecedores certificados
"""Spec 071 (T-071-01, RF-071-05, D6). Registered by Purchasing it is valid at once and replaces the older valid ones of
the same type; the document is a file of the supplier's "Certificações" folder (the repository's permissions apply,
RNF-071-03). Becoming regular closes the tasks of the orders it was holding (D7)."""

import datetime

from ana_lib.supplier import policy

PARAMS = {
    "supplier": {"type": "int", "required": True, "label": "fornecedor", "order": 1,
                 "lookup": {"program": "supplier.lookup", "params": {"kind": "suppliers"}}},
    "cert_type": {"type": "str", "required": True, "label": "tipo", "order": 2,
                  "lookup": {"program": "supplier.lookup", "params": {"kind": "cert_types"}}},
    "valid_until": {"type": "date", "required": True, "label": "validade", "order": 3},
    "number": {"type": "str", "label": "número", "order": 4},
    "issuer": {"type": "str", "label": "órgão emissor", "order": 5},
    "issued_on": {"type": "date", "label": "emitida em", "order": 6},
    "file": {"type": "int", "label": "documento (arquivo da pasta Certificações do fornecedor)", "order": 7},
    "product": {"type": "str", "label": "item (só na declaração de pegada)", "order": 8,
                "lookup": {"program": "supply.lookup", "params": {"kind": "products"}}},
    "declared_kg_co2e": {"type": "decimal", "label": "pegada declarada, kg CO₂e (só na declaração)", "order": 9},
    "declared_per": {"type": "str", "label": "por", "order": 10, "choices": [["kg", "kg do item"], ["unit", "unidade"], ["brl", "real (R$)"]]},
}


def main(supplier, cert_type, valid_until, number=None, issuer=None, issued_on=None, file=None, product=None,
         declared_kg_co2e=None, declared_per=None):
    policy.require_manage()
    p = policy.party(supplier)
    t = ana.sql_one("SELECT code, name FROM supplier.cert_type WHERE code = $1 AND active", str(cert_type).strip().upper())
    if not t:
        raise ana.Error("INVALID_PARAMETER", f"tipo de certificação {cert_type} não existe")
    product_id, declared, per = policy.declaration(t["code"], product, declared_kg_co2e, declared_per)
    until = valid_until if isinstance(valid_until, datetime.date) else datetime.date.fromisoformat(str(valid_until)[:10])
    if until < policy.today():
        raise ana.Error("INVALID_PARAMETER", f"validade {until:%d/%m/%Y} já passou: registre o documento em vigor")
    if file is not None:
        folder = policy.submission_folder(p["id"])
        if not ana.sql_value("SELECT supplier.file_in_folder($1, $2)", int(file), folder):
            raise ana.Error("INVALID_PARAMETER", "o documento precisa estar na pasta Certificações do fornecedor")
    cid = ana.sql_value(
        "INSERT INTO supplier.certification (party_id, cert_type, number, issuer, issued_on, valid_until, status, file_id, "
        "  submitted_by, reviewed_by, reviewed_at, product_id, declared_kg_co2e, declared_per) "
        "VALUES ($1, $2, $3, $4, $5, $6, 'valid', $7, $8, $8, now(), $9, $10, $11) RETURNING id",
        p["id"], t["code"], (number or "").strip() or None, (issuer or "").strip() or None, issued_on, until,
        int(file) if file is not None else None, ana.context.user, product_id, declared, per)
    policy.replace_older({"id": cid, "party_id": p["id"], "cert_type": t["code"], "valid_until": until, "product_id": product_id})
    tasks = policy.order_tasks(p["id"])
    ana.log(f"{t['name']} de {p['name']} registrada até {until:%d/%m/%Y}")
    ana.actions([{"label": "Abrir o fornecedor", "program": "supplier.certifications", "params": {"supplier": p["id"]},
                  "open": True}], title="Próximos passos")
    return {"certification": cid, "closed_orders": tasks["closed"]}
