# ana:description Preço: guarda um caso de teste (cliente, itens, data) com o resultado esperado — rodado antes de publicar regra, esquema ou reajuste
# ana:exposed yes
# ana:category Vendas/Preços
"""Spec 078 (T-078-04, D5, RF-078-06). Without an expected total, the price calculated now becomes the expected one
(the usual way: "this is right today; warn me if a change moves it"). Only who keeps prices."""

import datetime
import json

from ana_lib.pricing import engine

PARAMS = {
    "name": {"type": "str", "required": True, "label": "nome do caso (ex.: distribuidor, 120 unidades)"},
    "customer": {"type": "int", "required": True, "label": "cliente", "lookup": {"program": "sales.lookup", "params": {"kind": "customers"}}},
    "items": {"type": "list", "required": True, "label": "itens",
              "columns": {"product": {"type": "str", "label": "item", "required": True,
                                      "lookup": {"program": "sales.lookup", "params": {"kind": "products"}}},
                          "quantity": {"type": "decimal", "label": "quantidade", "required": True}}},
    "date": {"type": "date", "label": "data do caso (vazio = hoje)"},
    "payment_term": {"type": "str", "label": "condição de pagamento"},
    "expected_total": {"type": "decimal", "label": "total esperado (vazio = o calculado agora)"},
}
NEXT = [{"label": "Rodar os casos de teste", "program": "pricing.run_tests", "params": {}, "open": True, "style": "primary"}]


def main(name, customer, items, date=None, payment_term=None, expected_total=None):
    if not ana.sql_value("SELECT pricing.can_change($1)", ana.context.user):
        raise ana.Error("FORBIDDEN", "só quem cuida dos preços (grupo pricing) ou um administrador")
    date = date or datetime.date.today()
    inp = {"customer": customer, "items": [{"product": i["product"], "quantity": str(i["quantity"])} for i in items],
           "date": date.isoformat(), "payment_term": payment_term}
    try:
        got = engine.calculate(engine.sales_document(customer, inp["items"], date, payment_term))
    except engine.PricingError as e:
        raise ana.Error(e.code, e.message, e.detail) from None
    expected = {"total": str(expected_total if expected_total is not None else got["subtotal"]),
                "lines": [{"net_price": str(l["net_price"])} for l in got["lines"]] if expected_total is None else []}
    cid = ana.sql_value("INSERT INTO pricing.test_case (name, document, expected, created_by) "
                        "VALUES ($1, $2::jsonb, $3::jsonb, $4) RETURNING id", name.strip(), json.dumps(inp),
                        json.dumps(expected), ana.context.user)
    ana.log(f"caso de teste {cid} guardado: total esperado {expected['total']}")
    return {"id": cid, "expected": expected, "calculated": str(got["subtotal"])}
