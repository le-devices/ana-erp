# ana:description Legislação vigiada: lê as fontes oficiais no prazo de cada uma e transforma o que afeta a empresa em propostas
# ana:exposed yes
# ana:category Fiscal/Legislação
"""Spec 070 (T-070-01, T-070-02, T-070-03; D1, D2, D6, D8). Scheduled every 15 minutes (routine "legislacao.coleta"):
only the sources due by their own frequency are read, each one apart — a source down or with a changed format is
recorded (and becomes a finding of the checks) without stopping the others (RNF-070-03). A read with nothing new writes
nothing (RNF-070-02). A new proposal opens the review task of the tax group and, with a model configured in the
assistant, is read and gets a suggestion (phase 2, D5, D7)."""

from ana_lib.legislation import watch

PARAMS = {
    "source": {"type": "str", "label": "só esta fonte, agora (vazio = as que estão no prazo)",
               "lookup": {"program": "legislation.lookup", "params": {"kind": "sources"}}},
    "window_minutes": {"type": "int", "default": 15, "label": "intervalo do agendamento (min)"},
}


def main(source=None, window_minutes=15):
    if source:
        sources = ana.sql("SELECT code, name, connector, path, adapter, adapter_config, scope, uf, city, domains, "
                          "every_minutes, max_items, active, last_seen, failures, last_error FROM legislation.source WHERE code = $1", source)
        if not sources:
            raise ana.Error("NOT_FOUND", f"fonte {source} não existe")
    else:
        sources = watch.due(max(1, int(window_minutes)))
    prof = words = None
    report = []
    for s in sources:
        try:
            with ana.savepoint():
                if prof is None:
                    prof, words = watch.profile(), watch.terms()
                r = watch.collect(s, prof, words)
            report.append({"fonte": s["name"], "novas": r["new"], "relevantes": r["relevant"],
                           "propostas": len([p for p in r["proposals"] if p]), "situação": "ok"})
        except ana.Error as e:
            watch.failed(s, f"{e.code}: {e.message}")
            report.append({"fonte": s["name"], "novas": 0, "relevantes": 0, "propostas": 0,
                           "situação": f"{e.code}: {e.message}"})
    escalated = watch.mark_escalated()          # D7: proposals whose review task the engine escalated
    ana.table(report, title="Coleta de legislação", empty="Nenhuma fonte no prazo agora", empty_good=True)
    if any(r["propostas"] for r in report):
        ana.actions([{"label": "Ver as propostas", "program": "legislation.overview", "open": True}],
                    title="Novas propostas para revisar")
    return {"sources": len(sources), "new": sum(r["novas"] for r in report),
            "proposals": sum(r["propostas"] for r in report), "failed": [r for r in report if r["situação"] != "ok"],
            "escalated": [r["id"] for r in escalated]}
