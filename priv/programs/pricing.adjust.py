# ana:description Preço: reajusta em lote o preço de tabela de um grupo de itens ou de uma lista, a partir de uma data — ensaiável, com casos de teste e quatro olhos acima do limite
# ana:exposed yes
# ana:category Vendas/Preços
"""Spec 078 (T-078-03, D5, RF-078-05, CA-078-05). Each item gets a new list-price rule from the date (the one in force
ends the day before; nothing is edited). Rehearse it first (spec 056): it shows how many items and which test cases
move, and saves nothing."""

import datetime
from decimal import Decimal, ROUND_HALF_UP

from ana_lib.pricing import admin

PARAMS = {
    "pct": {"type": "decimal", "required": True, "label": "reajuste (%; negativo reduz)"},
    "valid_from": {"type": "date", "required": True, "label": "vale a partir de"},
    "item_group": {"type": "str", "label": "grupo de itens"},
    "items": {"type": "list", "label": "itens (códigos)"},
    "price_list": {"type": "str", "label": "tabela de preço (vazio = a padrão)"},
    "round_to": {"type": "decimal", "default": "0.01", "label": "arredondar para múltiplos de"},
    "reason": {"type": "str", "required": True, "label": "motivo"},
    "accept_changes": {"type": "bool", "default": False, "label": "os casos de teste que mudarem são os esperados"},
}
NEXT = [{"label": "Tabela de preço", "program": "pricing.price_list", "params": {}, "open": True}]


def main(pct, valid_from, reason, item_group=None, items=None, price_list=None, round_to=Decimal("0.01"), accept_changes=False):
    if not item_group and not items:
        raise ana.Error("INVALID_PARAMETER", "informe o grupo de itens ou a lista de itens")
    if valid_from < datetime.date.today():
        raise ana.Error("INVALID_PARAMETER", "um reajuste vale de hoje em diante (o passado não muda)")
    codes = [str(c).strip().upper() for c in (items or [])]
    ids = [r["id"] for r in ana.sql("SELECT id FROM base.product WHERE active AND (item_group = $1 OR code = ANY($2))",
                                    (item_group or "").strip().upper() or None, codes)]
    if not ids:
        raise ana.Error("NOT_FOUND", "nenhum item ativo no grupo ou na lista")
    now = admin.list_price_now(ids, price_list)
    step = Decimal(str(round_to)) if Decimal(str(round_to)) > 0 else Decimal("0.01")
    factor = 1 + Decimal(str(pct)) / 100
    rules = []
    for it in now.values():
        new = ((it["price"] * factor) / step).quantize(Decimal(1), ROUND_HALF_UP) * step
        rules.append({"component": "list_price", "name": f"{it['code']} reajuste {pct}% de {valid_from:%d/%m/%Y}",
                      "value": str(new), "valid_from": valid_from, "_old_price": it["price"],
                      "criteria": admin.criteria_of(item=it["code"], price_list=price_list)})
    r = admin.publish(rules, reason, accept_changes)
    ana.metrics([{"label": "Itens", "value": len(rules)}, {"label": "Reajuste", "value": f"{pct}%"},
                 {"label": "Casos de teste que mudam", "value": len(r["cases"]["moved"])},
                 {"label": "Situação", "value": "aguarda outra pessoa" if r["four_eyes"] else "em vigor na data",
                  "status": "warn" if r["four_eyes"] else "ok"}], title="Reajuste")
    ana.table([{"item": it["code"], "de": it["price"], "para": Decimal(rl["value"])} for it, rl in zip(now.values(), rules)],
              title="Novos preços de tabela")
    return {**r, "items": len(rules)}
