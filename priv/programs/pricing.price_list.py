# ana:description Tabela de preço: o preço de tabela de cada item, com vigência e de onde vem — e o CSV para exportar
# ana:exposed yes
# ana:read_only yes
# ana:command tabelapreco
# ana:category Vendas/Preços
"""Spec 078 (T-078-03, D3 of the plan: the price list is the list-price rules, not a second source)."""

import datetime

from ana_lib.pricing import admin

PARAMS = {"price_list": {"type": "str", "label": "tabela de preço (vazio = a padrão)"},
          "item_group": {"type": "str", "label": "grupo de itens"},
          "date": {"type": "date", "label": "data (vazio = hoje)"}}
NEXT = [{"label": "Reajustar", "program": "pricing.adjust", "params": {}, "open": True},
        {"label": "Importar CSV", "program": "pricing.import_prices", "params": {}, "open": True}]


def main(price_list=None, item_group=None, date=None):
    date = date or datetime.date.today()
    items = ana.sql("SELECT id, code, description, item_group, price FROM base.product WHERE active "
                    "AND ($1::text IS NULL OR item_group = $1) ORDER BY code LIMIT 5000", (item_group or "").strip().upper() or None)
    now = admin.list_price_now([i["id"] for i in items], price_list, date) if items else {}
    pending = ana.sql("SELECT batch::text AS batch, count(*)::int AS n, min(created_by) AS by, min(reason) AS reason "
                      "FROM pricing.rule WHERE status = 'draft' AND batch IS NOT NULL GROUP BY batch ORDER BY 1")
    rows = [{"item": i["code"], "descrição": i["description"], "grupo": i["item_group"] or "—",
             "preço de tabela": now[i["id"]]["price"],
             "de onde vem": "regra de preço" if now[i["id"]]["price"] != i["price"] else "cadastro do item"} for i in items]
    ana.table(rows, title=f"Tabela de preço em {date:%d/%m/%Y}" + (f" — {price_list}" if price_list else ""),
              empty="Nenhum item ativo", empty_good=True)
    if pending:
        ana.table([{"lote": p["batch"], "regras": p["n"], "pedido por": p["by"], "motivo": p["reason"],
                    "_actions": [{"label": "Aprovar", "program": "pricing.approve_batch", "params": {"batch": p["batch"], "approve": True},
                                  "style": "primary"}]} for p in pending], title="Mudanças aguardando a segunda pessoa")
    csv_text = "codigo;preco\n" + "".join(f"{r['item']};{str(r['preço de tabela']).replace('.', ',')}\n" for r in rows)
    return {"items": len(rows), "csv": csv_text, "pending": pending}
