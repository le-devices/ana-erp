# ana:description Emissões: pegada por escopo, mês, item e cliente, com as fontes dos fatores
# ana:exposed yes
# ana:read_only yes
# ana:command pegada
# ana:category Produção/Emissões
"""Spec 071 (T-071-10, RF-071-09, D4, D10, RNF-071-04). The company's emissions by scope and month come from the
incremental totals (carbon.period_total), never from a scan of the history; the footprint each item carries comes from
the stock (the moving average); the footprint per customer from what was sold (carried) plus the transport of its
shipments. Every number leads to its facts and factors (carbon.order_card, the receipts of the item)."""

import datetime

from ana_lib.carbon import common

PARAMS = {
    "date_from": {"type": "date", "label": "de (padrão: 12 meses)", "order": 1},
    "date_to": {"min": {"field": "date_from"}, "type": "date", "label": "até (padrão: hoje)", "order": 2},
}


def _month_start(d):
    return d.replace(day=1)


def main(date_from=None, date_to=None):
    today = ana.sql_value("SELECT current_date")
    end = date_to or today
    start = date_from or _month_start((end.replace(day=1) - datetime.timedelta(days=330)))
    if start > end:
        raise ana.ParamError("o fim vem antes do início")
    m0, m1 = _month_start(start), _month_start(end)
    totals = ana.sql("SELECT month, category, scope, sum(co2e_kg) AS kg FROM carbon.period_total "
                     "WHERE month BETWEEN $1 AND $2 GROUP BY month, category, scope ORDER BY month", m0, m1)
    by_scope = {1: 0, 2: 0, 3: 0}
    by_cat = {c: 0 for c in common.CATEGORY}
    months = sorted({t["month"] for t in totals})
    per_month = {(t["month"], t["scope"]): 0 for t in totals}
    for t in totals:
        by_scope[t["scope"]] += t["kg"]
        by_cat[t["category"]] += t["kg"]
        per_month[(t["month"], t["scope"])] += t["kg"]
    total = sum(by_scope.values())
    ana.metrics([{"label": "Total no período", "value": common.kg(total)}]
                + [{"label": common.SCOPE[s], "value": common.kg(by_scope[s])} for s in (1, 2, 3)],
                title=f"Emissões de {start:%d/%m/%Y} a {end:%d/%m/%Y}")
    if months:
        ana.chart(type="bar", title="Emissões por mês e escopo", unit="kg CO₂e", x=[m for m in months],
                  series=[{"name": common.SCOPE[s], "values": [per_month.get((m, s), 0) for m in months]} for s in (1, 2, 3)])
    ana.table([{"categoria": common.CATEGORY[c], "escopo": common.SCOPE_OF[c], "emissões": common.kg(by_cat[c])}
               for c in common.CATEGORY if by_cat[c]],
              title="Por categoria",
              empty="Nenhuma emissão no período: sem fatores, ou os totais ainda não foram atualizados.",
              empty_action={"label": "Ver os fatores", "program": "carbon.factors"})
    items = ana.sql("SELECT p.code, p.description, sum(t.co2e_kg) AS kg, "
                    "  sum(t.co2e_kg) FILTER (WHERE t.category = 'goods') AS goods, "
                    "  sum(t.co2e_kg) FILTER (WHERE t.category IN ('energy', 'fuel')) AS made "
                    "FROM carbon.period_total t JOIN base.product p ON p.id = t.product_id "
                    "WHERE t.month BETWEEN $1 AND $2 GROUP BY p.code, p.description ORDER BY 3 DESC LIMIT 20", m0, m1)
    ana.table([{"item": f"{i['code']} — {i['description']}", "total": common.kg(i["kg"]),
                "comprado": common.kg(i["goods"]), "na produção": common.kg(i["made"])} for i in items],
              title="O que mais emite", empty="Nenhum item com emissão no período", empty_good=True)
    units = ana.sql("SELECT p.code, p.description, c.quantity, c.avg_co2e, c.co2e_kg FROM inventory.item_cost c "
                    "JOIN base.product p ON p.id = c.product_id WHERE c.avg_co2e IS NOT NULL AND c.quantity > 0 "
                    "ORDER BY c.co2e_kg DESC LIMIT 30")
    ana.table([{"item": f"{u['code']} — {u['description']}", "pegada por unidade": common.kg(u["avg_co2e"]),
                "em estoque": u["quantity"], "pegada do estoque": common.kg(u["co2e_kg"])} for u in units],
              title="Pegada por unidade (estoque atual)", empty="Nenhum item em estoque com pegada", empty_good=True)
    # Sold (carried by the stock) + the transport of the shipments, per customer.
    customers = ana.sql(
        "WITH sold AS ("
        "  SELECT COALESCE(s.sales_order_id, o.id) AS order_id, -sum(m.co2e_kg) AS kg FROM inventory.stock_movement m "
        "  LEFT JOIN logistics.shipment s ON m.document LIKE 'EXP-%' AND s.number::text = substr(m.document, 5) "
        "  LEFT JOIN sales.sales_order o ON m.document LIKE 'ORD-%' AND o.number::text = substr(m.document, 5) "
        "  WHERE m.reason = 'sale' AND m.co2e_kg IS NOT NULL AND m.created_at >= $1 AND m.created_at < $2::date + 1 "
        "  GROUP BY 1"
        "), moved AS ("
        "  SELECT s.sales_order_id AS order_id, sum(s.co2e_kg) AS kg FROM logistics.shipment s "
        "  WHERE s.co2e_kg IS NOT NULL AND s.shipped_at >= $1 AND s.shipped_at < $2::date + 1 GROUP BY 1"
        ") "
        "SELECT c.name, sum(COALESCE(sold.kg, 0)) AS goods, sum(COALESCE(moved.kg, 0)) AS transport "
        "FROM sales.sales_order so JOIN base.party c ON c.id = so.customer_id "
        "LEFT JOIN sold ON sold.order_id = so.id LEFT JOIN moved ON moved.order_id = so.id "
        "WHERE sold.order_id IS NOT NULL OR moved.order_id IS NOT NULL "
        "GROUP BY c.name ORDER BY 2 + 3 DESC LIMIT 20", start, end)
    ana.table([{"cliente": c["name"], "produtos vendidos": common.kg(c["goods"]), "transporte": common.kg(c["transport"]),
                "total": common.kg(c["goods"] + c["transport"])} for c in customers],
              title="Por cliente", empty="Nenhuma venda com pegada no período", empty_good=True)
    sources = ana.sql(
        "SELECT f.basis, f.key, f.kg_co2e, f.per, f.source, f.valid_from FROM carbon.factor f WHERE f.id IN ("
        "  SELECT rl.co2e_factor FROM supply.receipt_line rl JOIN supply.receipt rc ON rc.id = rl.receipt_id "
        "   WHERE rc.received_at >= $1 AND rc.received_at < $2::date + 1 "
        "  UNION SELECT r.energy_factor FROM production.operation_report r WHERE r.reported_at >= $1 AND r.reported_at < $2::date + 1 "
        "  UNION SELECT r.fuel_factor FROM production.operation_report r WHERE r.reported_at >= $1 AND r.reported_at < $2::date + 1 "
        "  UNION SELECT s.co2e_factor FROM logistics.shipment s WHERE s.shipped_at >= $1 AND s.shipped_at < $2::date + 1"
        ") ORDER BY f.basis, f.key, f.valid_from", start, end)
    declared = ana.sql_value(
        "SELECT count(DISTINCT rl.co2e_declaration) FROM supply.receipt_line rl JOIN supply.receipt rc ON rc.id = rl.receipt_id "
        "WHERE rl.co2e_declaration IS NOT NULL AND rc.received_at >= $1 AND rc.received_at < $2::date + 1", start, end)
    ana.table([{"fator de": common.BASIS[s["basis"]], "código": s["key"], "kg CO₂e": s["kg_co2e"], "por": common.PER[s["per"]],
                "desde": s["valid_from"], "fonte": s["source"]} for s in sources]
              + ([{"fator de": "declaração do fornecedor", "código": f"{declared} declaração(ões)", "kg CO₂e": None,
                   "por": "—", "desde": None, "fonte": "documento anexado à certificação"}] if declared else []),
              title="Fontes dos fatores usados", empty="Nenhum fator usado no período", empty_good=True)
    ana.actions([{"label": "Fatores", "program": "carbon.factors", "open": True},
                 {"label": "Ficha de uma ordem de produção", "program": "carbon.order_card"},
                 {"label": "Declaração de pegada de um pedido (PDF)", "program": "docs.pdf", "params": {"kind": "footprint"}}],
                title="Próximos passos")
    return {"total_kg": total, "by_scope": {str(k): v for k, v in by_scope.items()}}
