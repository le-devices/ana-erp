# ana:description Cadastra ou altera um tributo: nome, ordem de cálculo, escopo e contas por papel
# ana:exposed yes
# ana:category Fiscal/Cadastros fiscais
"""Taxes are data (spec 049, D11, P21): a new tax is a row with its accounts by role, never a migration."""

import re

from ana_lib.tax import admin, engine

ROLES = ("expense", "payable", "withheld", "credit", "credit_offset")
PARAMS = {
    "code": {"type": "str", "required": True, "label": "código (ex.: cbs)"},
    "name": {"type": "str", "required": True, "label": "nome"},
    "sequence": {"type": "int", "default": 100, "label": "ordem de cálculo"},
    "scope": {"type": "str", "default": "item", "label": "escopo",
              "choices": [["item", "Por item"], ["document", "No documento"]]},
    "roles": {"type": "dict", "label": "contas por papel ({\"expense\": \"tax_on_revenue\", \"payable\": \"2.1.7\"})"},
    "active": {"type": "bool", "default": True, "label": "ativo"},
    "layout_code": {"type": "str", "label": "código nos leiautes das notas (iss, irrf, pis, cofins, csll, inss, simples…)"},
}


def main(code, name, sequence=100, scope="item", roles=None, active=True, layout_code=None):
    admin.require_tax()
    layout_code = (layout_code or "").strip().lower() or None
    if layout_code and not re.fullmatch(r"[a-z][a-z0-9_]{0,29}", layout_code):
        raise ana.ParamError("código no leiaute: letras minúsculas, números e _ (ex.: irrf)")
    roles = roles or {}
    for k, v in roles.items():
        if k not in ROLES:
            raise ana.ParamError(f"papel desconhecido: {k} (use {', '.join(ROLES)})")
        if not engine.account(v):
            raise ana.ParamError(f"conta do papel {k} não encontrada: {v}")
    ana.sql_exec("INSERT INTO tax.tax (code, name, sequence, scope, roles, active, updated_by, layout_code) "
                 "VALUES ($1, $2, $3, $4, $5::text::jsonb, $6, $7, $8) ON CONFLICT (code) DO UPDATE SET name = EXCLUDED.name, "
                 "sequence = EXCLUDED.sequence, scope = EXCLUDED.scope, roles = EXCLUDED.roles, active = EXCLUDED.active, "
                 "updated_at = now(), updated_by = EXCLUDED.updated_by, layout_code = EXCLUDED.layout_code",
                 code.strip().lower(), name, sequence, scope, engine.canonical(roles), active, ana.context.user, layout_code)
    ana.actions([{"label": "Nova regra deste tributo", "program": "tax.save_rule", "params": {"tax": code}, "open": True}],
                title=f"Tributo {code} salvo")
    return {"tax": code}
