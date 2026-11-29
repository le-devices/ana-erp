# ana:description Preço: calcula o preço de itens para um cliente pelo esquema da empresa, linha a linha, com de onde veio cada valor
# ana:exposed yes
# ana:read_only yes
# ana:command preco
# ana:category Vendas/Preços
"""Spec 078 (T-078-02, RF-078-01, D1, D6): the pricing service for the screen, the API and the assistant. Reads only.
Cost and margin are not here (D9): whoever may see them sees them on the order."""

import datetime

from ana_lib.pricing import engine

PARAMS = {
    "customer": {"type": "int", "required": True, "label": "cliente", "lookup": {"program": "sales.lookup", "params": {"kind": "customers"}}},
    "items": {"type": "list", "required": True, "label": "itens",
              "columns": {"product": {"type": "str", "label": "item", "required": True,
                                      "lookup": {"program": "sales.lookup", "params": {"kind": "products"}}},
                          "quantity": {"type": "decimal", "label": "quantidade", "required": True},
                          "price": {"type": "decimal", "label": "preço desejado (vazio = calculado)"}}},
    "date": {"type": "date", "label": "data (vazio = hoje)"},
    "payment_term": {"type": "str", "label": "condição de pagamento (vazio = a do cliente)"},
    "channel": {"type": "str", "label": "canal de venda"},
    "price_list": {"type": "str", "label": "tabela de preço"},
}

NEXT = [{"label": "Criar o pedido", "program": "sales.create_order", "params": {"customer": "{{params.customer}}"},
         "open": True, "style": "primary"}]


def main(customer, items, date=None, payment_term=None, channel=None, price_list=None):
    date = date or datetime.date.today()
    try:
        doc = engine.sales_document(customer, items, date, payment_term, channel, price_list)
        r = engine.calculate(doc)
    except engine.PricingError as e:
        raise ana.Error(e.code, e.message, e.detail) from None
    ana.metrics([{"label": "Total líquido", "value": f"R$ {r['subtotal']:,.2f}"},
                 *[{"label": {"freight": "Frete estimado", "financial": "Acréscimo financeiro", "taxes": "Impostos estimados"}.get(k, k),
                    "value": f"R$ {v:,.2f}"} for k, v in r["informed"].items()]],
                title=f"Esquema {r['scheme']['name']}")
    ana.table([{"item": l["item"], "quantidade": l["quantity"], "preço de tabela": l["list_price"],
                "preço líquido": l["net_price"], "total": l["net_total"]} for l in r["lines"]], title="Itens")
    ana.table([{"linha": l["line"], "passo": s["name"],
                "efeito": {"subtract": "−", "add": "+", "inform": "(informa)"}[s["sign"]], "valor": s["amount"],
                "de onde vem": (f"regra {s['rule']['id']} — {s['rule']['name']}: " if s["rule"] else "") + s["how"]}
               for l in r["lines"] for s in l["steps"]], title="De onde veio cada valor")
    return r
