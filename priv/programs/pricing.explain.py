# ana:description Qual preço vale? Para um cliente e itens numa data, as regras de cada passo do preço: a que venceu, as que perderam e por quê, e os conflitos
# ana:exposed yes
# ana:read_only yes
# ana:command qualpreco
# ana:category Vendas/Preços
"""Spec 078 (T-078-04, RF-078-06, CA-078-03): the rules a case could use — in force or not, holding or not — the one
chosen (the most specific) and why the others lost; a tie is shown with both rules, never chosen silently."""

import datetime

from ana_lib.pricing import engine

PARAMS = {
    "customer": {"type": "int", "required": True, "label": "cliente", "lookup": {"program": "sales.lookup", "params": {"kind": "customers"}}},
    "items": {"type": "list", "required": True, "label": "itens",
              "columns": {"product": {"type": "str", "label": "item", "required": True,
                                      "lookup": {"program": "sales.lookup", "params": {"kind": "products"}}},
                          "quantity": {"type": "decimal", "label": "quantidade", "required": True}}},
    "date": {"type": "date", "label": "data (vazio = hoje)"},
    "payment_term": {"type": "str", "label": "condição de pagamento"},
    "channel": {"type": "str", "label": "canal de venda"},
    "price_list": {"type": "str", "label": "tabela de preço"},
}
NEXT = [{"label": "Calcular o preço", "program": "pricing.calculate", "params": {"customer": "{{params.customer}}"}, "open": True}]


def main(customer, items, date=None, payment_term=None, channel=None, price_list=None):
    try:
        doc = engine.sales_document(customer, items, date or datetime.date.today(), payment_term, channel, price_list)
        r = engine.explain(doc, engine.load())
    except engine.PricingError as e:
        raise ana.Error(e.code, e.message, e.detail) from None
    conflicts = [(l["line"], c) for l in r["lines"] for c in l["components"] if c["conflict"]]
    ana.metrics([{"label": "Esquema", "value": f"{r['scheme']['code']} v{r['scheme']['version']}"},
                 {"label": "Conflitos", "value": len(conflicts), "status": "bad" if conflicts else "ok"}],
                title=f"Regras na data {r['date']}")
    ana.table([{"linha": l["line"], "item": l["item"], "passo": c["name"], "regra": f"{x['id']} — {x['name']}",
                "situação": x["result"], "vigência": f"{x['valid_from']} a {x['valid_to'] or '—'}"}
               for l in r["lines"] for c in l["components"] for x in c["candidates"]],
              title="Regras de cada passo", empty="Nenhuma regra cadastrada: vale o preço do cadastro de cada item",
              empty_good=True)
    return r
