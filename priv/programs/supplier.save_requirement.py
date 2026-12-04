# ana:description Fornecedores certificados: exige uma certificação de todos, de um grupo de itens, de um item ou de um grupo de fornecedores
# ana:exposed yes
# ana:menu no
# ana:category Compras/Fornecedores certificados
"""Spec 071 (T-071-01, D6): the policy is data. Example: "fornecedor de madeira exige DOF válido" = DOF for the item
group MADEIRA, at the purchase and at the receipt. A new requirement takes effect at once in the database (D7) and the
open orders it blocks become tasks for Purchasing; turning one off closes the tasks it was causing."""

from ana_lib.supplier import policy

SCOPES = ("all", "item_group", "product", "supplier_group")
PARAMS = {
    "cert_type": {"type": "str", "required": True, "label": "certificação exigida", "order": 1,
                  "lookup": {"program": "supplier.lookup", "params": {"kind": "cert_types"}}},
    "scope": {"type": "str", "required": True, "label": "de quem", "order": 2,
              "choices": [["all", "todos os fornecedores"], ["item_group", "grupo de itens"], ["product", "um item (código)"],
                          ["supplier_group", "grupo de fornecedores"]]},
    "scope_value": {"type": "str", "label": "grupo ou código (vazio para todos)", "order": 3},
    "stage": {"type": "str", "default": "both", "label": "bloqueia", "order": 4,
              "choices": [["both", "compra e recebimento"], ["purchase", "só a compra"], ["receipt", "só o recebimento"]]},
    "reason": {"type": "str", "required": True, "label": "por quê (ex.: exigência do cliente X, lei Y)", "order": 5},
    "active": {"type": "bool", "default": True, "label": "ativa", "order": 6},
    "id": {"type": "int", "label": "exigência existente (para desligar ou mudar)", "order": 7},
}


def main(cert_type, scope, reason, scope_value=None, stage="both", active=True, id=None):
    policy.require_manage()
    code = str(cert_type).strip().upper()
    if not ana.sql_value("SELECT EXISTS (SELECT 1 FROM supplier.cert_type WHERE code = $1)", code):
        raise ana.Error("INVALID_PARAMETER", f"tipo de certificação {cert_type} não existe")
    if scope not in SCOPES or stage not in ("both", "purchase", "receipt"):
        raise ana.Error("INVALID_PARAMETER", "alcance ou estágio inválido")
    value = None if scope == "all" else (scope_value or "").strip().upper() or None
    if scope != "all" and not value:
        raise ana.Error("INVALID_PARAMETER", "informe o grupo ou o código do item")
    if scope == "product" and not ana.sql_value("SELECT EXISTS (SELECT 1 FROM base.product WHERE code = $1)", value):
        raise ana.Error("INVALID_PARAMETER", f"item {value} não existe")
    if len((reason or "").strip()) < 3:
        raise ana.Error("INVALID_PARAMETER", "diga por que a certificação é exigida")
    if id is not None:
        n = ana.sql_exec("UPDATE supplier.requirement SET cert_type = $2, scope = $3, scope_value = $4, stage = $5, "
                         "reason = $6, active = $7 WHERE id = $1", int(id), code, scope, value, stage, reason.strip(), bool(active))
        if n != 1:
            raise ana.Error("NOT_FOUND", f"exigência {id} não existe")
        rid = int(id)
    else:
        rid = ana.sql_value(
            "INSERT INTO supplier.requirement (cert_type, scope, scope_value, stage, reason, active, created_by) "
            "VALUES ($1, $2, $3, $4, $5, $6, $7) ON CONFLICT DO NOTHING RETURNING id",
            code, scope, value, stage, reason.strip(), bool(active), ana.context.user)
        if rid is None:
            raise ana.Error("ALREADY_EXISTS", "essa exigência já existe")
    tasks = policy.order_tasks()
    return {"requirement": rid, "order_tasks": tasks["opened"], "closed_orders": tasks["closed"]}
