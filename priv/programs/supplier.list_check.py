# ana:description Fornecedores certificados: consulta as listas públicas restritivas e bloqueia quem aparece nelas até a revisão
# ana:exposed yes
# ana:category Compras/Fornecedores certificados
"""Spec 071 (T-071-04, D9, CA-071-06). Scheduled every 15 minutes (routine "fornecedores.listas"): only the lists due by
their own interval are read, each apart — a list down is recorded without stopping the others. Also run for one
supplier when it is created. A finding blocks the supplier (the database refuses its orders and receipts) and becomes a
review task; the open orders it blocks become tasks too. A list unchanged writes nothing."""

from ana_lib.supplier import policy

PARAMS = {
    "supplier": {"type": "int", "label": "só este fornecedor, agora",
                 "lookup": {"program": "supplier.lookup", "params": {"kind": "suppliers"}}},
    "source": {"type": "str", "label": "só esta lista, agora",
               "lookup": {"program": "supplier.lookup", "params": {"kind": "sources"}}},
    "window_minutes": {"type": "int", "default": 15, "label": "intervalo do agendamento (min)"},
}


def main(supplier=None, source=None, window_minutes=15):
    report = policy.check_lists(party_id=supplier, source=source, window_minutes=max(1, int(window_minutes)))
    hits = [h for r in report for h in r["hits"]]
    tasks = policy.order_tasks() if hits else {"opened": [], "closed": []}
    ana.table([{"lista": r["name"], "achados novos": len(r["hits"]), "situação": r["error"] or "ok"} for r in report],
              title="Listas públicas", empty="Nenhuma lista no prazo agora", empty_good=True)
    if hits:
        ana.actions([{"label": "Revisar os achados", "program": "supplier.list_hits", "open": True}],
                    title="Fornecedores bloqueados até a revisão")
    return {"lists": len(report), "hits": hits, "failed": [r for r in report if r["error"]], "order_tasks": tasks["opened"]}
