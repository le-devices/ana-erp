# ana:description Preço: a segunda pessoa aprova ou recusa uma mudança de preço que passou do limite da empresa
# ana:exposed yes
# ana:category Vendas/Preços
"""Spec 078 (T-078-03, D5, CA-078-05): four eyes — never who made the change (also refused by the database)."""

from ana_lib.pricing import admin

PARAMS = {"batch": {"type": "str", "required": True, "label": "lote de mudança de preço"},
          "approve": {"type": "bool", "default": True, "label": "aprovar (desmarque para recusar)"},
          "reason": {"type": "str", "label": "motivo (obrigatório para recusar)"}}
NEXT = [{"label": "Tabela de preço", "program": "pricing.price_list", "params": {}, "open": True}]


def main(batch, approve=True, reason=None):
    if not approve and not (reason or "").strip():
        raise ana.Error("INVALID_PARAMETER", "diga o motivo da recusa")
    r = admin.approve(batch, approve, reason)
    ana.log(f"lote {batch}: {r['rules']} regra(s) {'aprovadas' if approve else 'recusadas'}")
    return r
