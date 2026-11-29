# ana:description Preço: cadastra uma regra (preço de tabela, desconto, frete…) com vigência e critérios — conferida contra conflitos e casos de teste antes de valer
# ana:exposed yes
# ana:category Vendas/Preços
"""Spec 078 (T-078-03, D4, D5, RF-078-04). A new rule for the same step and the same criteria replaces the one in force
(its validity ends the day before); it never edits it. Conflicts are refused; the test cases run first; above the
company's limit the rule waits for a second person (four eyes)."""

from ana_lib.pricing import admin

PARAMS = {
    "component": {"type": "str", "required": True, "label": "passo do preço",
                  "choices": [["list_price", "Preço de tabela"], ["customer_discount", "Desconto do cliente"],
                              ["item_discount", "Desconto do item"], ["quantity_discount", "Desconto por quantidade"],
                              ["freight", "Frete"]]},
    "name": {"type": "str", "required": True, "label": "nome da regra"},
    "value": {"type": "decimal", "label": "valor (preço por unidade, ou percentual)"},
    "brackets": {"type": "list", "label": "faixas", "columns": {"from": {"type": "decimal", "label": "a partir de", "required": True},
                                                               "value": {"type": "decimal", "label": "percentual", "required": True}}},
    "formula": {"type": "str", "label": "fórmula (ex.: line.base * 0.03)"},
    "item": {"type": "str", "label": "item", "lookup": {"program": "sales.lookup", "params": {"kind": "products"}}},
    "item_group": {"type": "str", "label": "grupo de itens"},
    "customer": {"type": "int", "label": "cliente", "lookup": {"program": "sales.lookup", "params": {"kind": "customers"}}},
    "customer_group": {"type": "str", "label": "grupo de clientes"},
    "region": {"type": "str", "label": "UF de destino"},
    "channel": {"type": "str", "label": "canal de venda"},
    "price_list": {"type": "str", "label": "tabela de preço"},
    "min_qty": {"type": "decimal", "label": "quantidade a partir de"},
    "max_qty": {"type": "decimal", "label": "quantidade até"},
    "valid_from": {"type": "date", "required": True, "label": "vale a partir de"},
    "valid_to": {"type": "date", "label": "vale até"},
    "reason": {"type": "str", "required": True, "label": "motivo"},
    "accept_changes": {"type": "bool", "default": False, "label": "os casos de teste que mudarem são os esperados"},
}
NEXT = [{"label": "Qual preço vale?", "program": "pricing.explain", "params": {}, "open": True},
        {"label": "Tabela de preço", "program": "pricing.price_list", "params": {}, "open": True}]


def main(component, name, valid_from, reason, value=None, brackets=None, formula=None, item=None, item_group=None,
         customer=None, customer_group=None, region=None, channel=None, price_list=None, min_qty=None, max_qty=None,
         valid_to=None, accept_changes=False):
    rule = {"component": component, "name": name.strip(), "value": value,
            "brackets": [{"from": str(b["from"]), "value": str(b["value"])} for b in brackets] if brackets else None,
            "formula": (formula or "").strip() or None, "valid_from": valid_from, "valid_to": valid_to,
            "criteria": admin.criteria_of(item, item_group, customer, customer_group, region, channel, price_list,
                                          min_qty, max_qty)}
    r = admin.publish([rule], reason, accept_changes)
    ana.table([{"caso": c["name"], "o que muda": "; ".join(f"{d['what']}: {d['expected']} → {d['got']}" for d in c.get("diffs", []))}
               for c in r["cases"]["moved"]], title="Casos de teste que mudam", empty="Nenhum caso de teste muda",
              empty_good=True)
    if r["four_eyes"]:
        ana.actions([{"label": "Aprovar (outra pessoa)", "program": "pricing.approve_batch",
                      "params": {"batch": r["batch"], "approve": True}, "style": "primary"}],
                    title="Acima do limite da empresa: aguarda a aprovação de outra pessoa do grupo de preços")
    return r
