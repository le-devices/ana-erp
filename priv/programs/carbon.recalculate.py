# ana:description Emissões: recalcula o passado com os fatores de hoje — mostra o efeito antes e grava em lote
# ana:exposed yes
# ana:menu no
# ana:category Produção/Emissões
"""Spec 071 (T-071-09, RF-071-04, D5, CA-071-07). A changed factor only counts for new facts; recalculating the past is
this explicit routine: the preview shows, by category and by item, the emission before and after (nothing written); the
execution updates the facts of the period in one statement per source, writes the months again and records who, when,
why and the effect. The footprint already carried by the stock is not redone — what left, left."""

import datetime

from ana_lib.carbon import common

PARAMS = {
    "date_from": {"type": "date", "required": True, "label": "de", "order": 1},
    "date_to": {"min": {"field": "date_from"}, "type": "date", "label": "até (padrão: hoje)", "order": 2},
    "apply": {"type": "bool", "default": False, "label": "gravar (sem marcar, só mostra o efeito)", "order": 3},
    "reason": {"type": "str", "label": "motivo (para gravar)", "order": 4},
}


def main(date_from, date_to=None, apply=False, reason=None):
    common.require_manage()
    end = date_to or ana.sql_value("SELECT current_date")
    if isinstance(date_from, str):
        date_from = datetime.date.fromisoformat(date_from[:10])
    if end < date_from:
        raise ana.ParamError("o fim vem antes do início")
    rows = ana.sql("SELECT category, count(*) FILTER (WHERE old_kg IS DISTINCT FROM new_kg) AS changed, count(*) AS facts, "
                   "COALESCE(sum(old_kg), 0) AS before, COALESCE(sum(new_kg), 0) AS after "
                   "FROM carbon.recalc_preview($1, $2) GROUP BY category ORDER BY category", date_from, end)
    items = ana.sql("SELECT p.code, p.description, COALESCE(sum(x.old_kg), 0) AS before, COALESCE(sum(x.new_kg), 0) AS after "
                    "FROM carbon.recalc_preview($1, $2) x JOIN base.product p ON p.id = x.product_id "
                    "WHERE x.old_kg IS DISTINCT FROM x.new_kg GROUP BY p.code, p.description "
                    "ORDER BY abs(COALESCE(sum(x.new_kg), 0) - COALESCE(sum(x.old_kg), 0)) DESC LIMIT 20", date_from, end)
    changed = sum(r["changed"] for r in rows)
    ana.table([{"categoria": common.CATEGORY[r["category"]], "fatos": r["facts"], "mudam": r["changed"],
                "antes": common.kg(r["before"]), "depois": common.kg(r["after"]),
                "diferença": common.kg(r["after"] - r["before"])} for r in rows],
              title=f"Efeito de {date_from:%d/%m/%Y} a {end:%d/%m/%Y}" + ("" if apply else " (prévia — nada foi gravado)"),
              empty="Nenhum fato no período", empty_good=True)
    ana.table([{"item": f"{i['code']} — {i['description']}", "antes": common.kg(i["before"]), "depois": common.kg(i["after"])}
               for i in items], title="Itens que mais mudam", empty="Nenhum item muda", empty_good=True)
    if not apply:
        if changed:
            ana.log("a pegada que o estoque já carregou (vendida ou requisitada) não muda: o recálculo vale para as emissões "
                    "da empresa no período", "warning")
            ana.actions([{"label": f"Gravar o recálculo ({changed} fato(s))", "program": "carbon.recalculate", "style": "primary",
                          "params": {"date_from": str(date_from), "date_to": str(end), "apply": True},
                          "ask": {"reason": {"type": "str", "label": "motivo do recálculo", "required": True}},
                          "confirm": f"Gravar as emissões recalculadas de {changed} fato(s)? O efeito fica registrado."}],
                        title="Próximo passo")
        return {"preview": True, "changed": changed}
    if not (reason or "").strip():
        raise ana.ParamError("diga o motivo do recálculo")
    out = ana.sql_value("SELECT carbon.recalc_apply($1, $2, $3, $4)", date_from, end, reason.strip()[:500], ana.context.user)
    ana.log(f"{changed} fato(s) recalculado(s) de {date_from:%d/%m/%Y} a {end:%d/%m/%Y}")
    ana.actions([{"label": "Pegada e emissões", "program": "carbon.footprint", "open": True,
                  "params": {"date_from": str(date_from), "date_to": str(end)}}], title="Próximos passos")
    return {"preview": False, "changed": changed, "result": out}
