# ana:description Fornecedores certificados: pede uma exceção pontual ao bloqueio, com motivo e prazo (outra pessoa aprova)
# ana:exposed yes
# ana:menu no
# ana:category Compras/Fornecedores certificados
"""Spec 071 (T-071-02, D7, CA-071-04). The exception waits for a second person of Purchasing (four eyes, by the
database); it covers one supplier — one certification type and one item, or all — until its deadline (90 days at
most). A finding of a public list is not covered: only its review releases the supplier."""

import json

from ana_lib.supplier import policy

PARAMS = {
    "supplier": {"type": "int", "required": True, "label": "fornecedor", "order": 1,
                 "lookup": {"program": "supplier.lookup", "params": {"kind": "suppliers"}}},
    "reason": {"type": "str", "required": True, "label": "motivo (ex.: renovação protocolada, entrega urgente do projeto X)",
               "order": 2},
    "days": {"type": "int", "default": 15, "label": "prazo em dias (até 90)", "order": 3},
    "cert_type": {"type": "str", "label": "só esta certificação (vazio = qualquer)", "order": 4,
                  "lookup": {"program": "supplier.lookup", "params": {"kind": "cert_types"}}},
    "product": {"type": "str", "label": "só este item (código; vazio = todos)", "order": 5},
}


def main(supplier, reason, days=15, cert_type=None, product=None):
    policy.require_manage()
    p = policy.party(supplier)
    days = int(days)
    if not 1 <= days <= 90:
        raise ana.Error("INVALID_PARAMETER", "prazo de 1 a 90 dias")
    if len((reason or "").strip()) < 10:
        raise ana.Error("INVALID_PARAMETER", "explique o motivo da exceção (ao menos 10 caracteres)")
    code = str(cert_type).strip().upper() if cert_type else None
    if code and not ana.sql_value("SELECT EXISTS (SELECT 1 FROM supplier.cert_type WHERE code = $1)", code):
        raise ana.Error("INVALID_PARAMETER", f"tipo de certificação {cert_type} não existe")
    prod = None
    if product:
        prod = ana.sql_value("SELECT id FROM base.product WHERE code = $1", str(product).strip().upper())
        if prod is None:
            raise ana.Error("INVALID_PARAMETER", f"item {product} não existe")
    until = ana.sql_value("SELECT now() + make_interval(days => $1)", days)
    eid = ana.sql_value(
        "INSERT INTO supplier.exception (party_id, cert_type, product_id, reason, valid_until, requested_by) "
        "VALUES ($1, $2, $3, $4, $5, $6) RETURNING id", p["id"], code, prod, reason.strip()[:500], until, ana.context.user)
    task = ana.sql_value(
        "SELECT automation.create_task($1, 'human', 'none', $2, NULL, NULL, $3, $4, 'supplier.exceptions', $5::jsonb, "
        "$6::jsonb, $7::jsonb, NULL, 2, $8, $8)",
        f"Aprovar exceção para {p['name']} ({days} dias)", str(eid), policy.GROUP,
        f"Pedida por {ana.context.user}: {reason.strip()[:300]}. Quem pediu não pode aprovar (quatro olhos).",
        json.dumps({"exception": eid}), json.dumps({"supplier": p["name"], "reason": reason.strip()[:300]}),
        json.dumps([{"label": "Decidir", "program": "supplier.exceptions", "params": {"exception": eid}}]), ana.context.user)
    ana.log(f"exceção {eid} pedida para {p['name']} até {until:%d/%m/%Y %H:%M}; aguarda outra pessoa")
    return {"exception": eid, "valid_until": until, "task": task, "status": "pending"}
