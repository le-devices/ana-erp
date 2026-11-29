# ana:description Preço: importa uma tabela de preço em CSV (item;preço) a partir de uma data — conferida e com quatro olhos como as outras mudanças
# ana:exposed yes
# ana:category Vendas/Preços
"""Spec 078 (T-078-03, RF-078-05). One line per item: `código;preço` (header optional, comma or dot as decimal
separator). Each line becomes a list-price rule from the date, through the same checks as any change of price."""

import csv
import io
from decimal import Decimal, InvalidOperation

from ana_lib.pricing import admin

PARAMS = {"content": {"type": "text", "required": True, "label": "CSV (código;preço por linha)"},
          "valid_from": {"type": "date", "required": True, "label": "vale a partir de"},
          "price_list": {"type": "str", "label": "tabela de preço (vazio = a padrão)"},
          "reason": {"type": "str", "required": True, "label": "motivo"},
          "accept_changes": {"type": "bool", "default": False, "label": "os casos de teste que mudarem são os esperados"}}
NEXT = [{"label": "Tabela de preço", "program": "pricing.price_list", "params": {}, "open": True}]


def main(content, valid_from, reason, price_list=None, accept_changes=False):
    rows, errors = [], []
    for n, rec in enumerate(csv.reader(io.StringIO(content), delimiter=";"), 1):
        if not rec or not "".join(rec).strip():
            continue
        if len(rec) < 2:
            errors.append(f"linha {n}: use código;preço")
            continue
        code, raw = rec[0].strip().upper(), rec[1].strip().replace(".", "").replace(",", ".") if "," in rec[1] else rec[1].strip()
        try:
            price = Decimal(raw)
        except InvalidOperation:
            if n == 1:
                continue                     # a header
            errors.append(f"linha {n}: preço inválido ({rec[1]})")
            continue
        if price < 0:
            errors.append(f"linha {n}: preço negativo")
            continue
        rows.append((code, price))
    known = {r["code"] for r in ana.sql("SELECT code FROM base.product WHERE code = ANY($1) AND active", [c for c, _ in rows])}
    errors += [f"item inexistente: {c}" for c, _ in rows if c not in known]
    if errors:
        raise ana.Error("INVALID_PARAMETER", "; ".join(errors[:20]), {"errors": errors})
    if not rows:
        raise ana.Error("INVALID_PARAMETER", "nenhuma linha de preço no arquivo")
    rules = [{"component": "list_price", "name": f"{c} importado de {valid_from:%d/%m/%Y}", "value": str(p), "valid_from": valid_from,
              "criteria": admin.criteria_of(item=c, price_list=price_list)} for c, p in rows]
    r = admin.publish(rules, reason, accept_changes)
    ana.log(f"{len(rules)} preço(s) importado(s)")
    return {**r, "items": len(rules)}
