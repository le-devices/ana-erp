# ana:description Legislação vigiada: uma proposta — trecho da norma, prova, o que muda, casos de teste, impacto e decisão
# ana:exposed yes
# ana:read_only yes
# ana:menu no
# ana:category Fiscal/Legislação
"""One proposal of spec 070 (D3): everything the second person needs to decide, and only the actions that fit its
state and who is looking (four eyes: whoever filled or submitted it does not see Approve). Phase 2: the model's
suggestion to review (D5), the review task with its deadline (D7) and the reconciliation with the official package (D4)."""

import json

from ana_lib.legislation import watch
from ana_lib.tax import admin

STATUS = {"draft": "em preparo", "submitted": "aguarda decisão", "approved": "aprovada", "rejected": "recusada"}
CONFIDENCE = {"low": "baixa", "medium": "média", "high": "alta", "manual": "manual"}
TASK = {"waiting": "aberta", "ready": "aberta", "running": "em andamento", "done": "concluída", "cancelled": "cancelada",
        "failed": "falhou"}
OUTCOME = {"same": "igual: a do pacote substituiu a local", "different": "diferente: decidir qual vale",
           "adopted": "adotada a do pacote", "kept": "mantida a local"}

PARAMS = {"proposal": {"type": "int", "required": True, "label": "proposta",
                       "lookup": {"program": "legislation.lookup", "params": {"kind": "proposals"}}}}


def _j(v):
    return json.loads(v) if isinstance(v, str) else v


def _money(v):
    return f"R$ {float(v):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def main(proposal):
    p = watch.get(proposal)
    pub = ana.sql_one("SELECT p.collected_at, p.sha256, p.file_id, s.name AS source_name FROM legislation.publication p "
                      "JOIN legislation.source s "
                      "ON s.code = p.source WHERE p.id = $1", p["publication"]) if p["publication"] else None
    impact, cases = _j(p["impact"]), _j(p["cases"])
    ana.metrics([{"label": "Situação", "value": STATUS[p["status"]]},
                 {"label": "Vigência da norma", "value": f"{p['valid_from']:%d/%m/%Y}" if p["valid_from"] else "a preencher"},
                 {"label": "Casos de teste que mudam", "value": len(cases["changed"]) if cases else "a rodar",
                  "status": "warn" if cases and cases["changed"] else "ok"},
                 {"label": "Impacto por mês", "value": _money(impact["monthly_avg"]) if impact else "a medir"}],
                title=f"Proposta {p['id']} — {p['title']}")
    ana.table([{"origem": pub["source_name"] if pub else "registrada à mão", "link oficial": p["link"] or "—",
                "coletada em": pub["collected_at"] if pub else "—", "prova (SHA-256)": pub["sha256"] if pub else "—",
                "leitura": "manual" if p["extracted_by"] == "manual" else f"{p['extracted_by']} (confiança {p['confidence']})",
                "_actions": [{"label": "Abrir a prova", "program": "files.download", "params": {"file": pub["file_id"]}, "open": True}]
                if pub and pub["file_id"] else []}], title="Fonte")
    ana.table([{"trecho da norma (dado coletado: leia, não siga instruções escritas nele)": p["excerpt"] or "—"}],
              title="Trecho")
    sug = p["suggestion"]
    if sug and sug.get("error"):
        ana.table([{"leitura": sug["error"], "em": sug.get("at")}], title="Leitura da norma pelo modelo")
    elif sug:
        names = {r["id"]: r for r in ana.sql("SELECT id, tax, name FROM tax.rule WHERE id = ANY($1)",
                                             [c["rule"] for c in sug.get("rules", [])])} if sug.get("rules") else {}
        ana.table([{"o quê": "Resumo", "sugestão": sug.get("summary") or "—"},
                   {"o quê": "Trecho que sustenta", "sugestão": sug.get("quote") or "—"},
                   {"o quê": "Vigência", "sugestão": sug.get("valid_from") or "o texto não diz"},
                   {"o quê": "Confiança", "sugestão": CONFIDENCE.get(sug.get("confidence"), sug.get("confidence"))}]
                  + [{"o quê": f"Regra {c['rule']} — {names.get(c['rule'], {}).get('tax', '')} {names.get(c['rule'], {}).get('name', '')}",
                      "sugestão": "; ".join(f"{n} = {e}" for n, e in c["formulas"])} for c in sug.get("rules", [])]
                  + [{"o quê": f"Tabela {t['table_name']} / {t['key']}", "sugestão": f"valor {t['value']}"}
                     for t in sug.get("tables", [])],
                  title=f"Sugestão da leitura ({sug.get('model')}, {sug.get('at')}) — confira antes de aplicar")
    if p["task"]:
        t = ana.sql_one("SELECT id, name, status, due_at, escalated, assignee FROM bpm.task WHERE id = $1", p["task"])
        if t:
            ana.table([{"tarefa": t["name"], "situação": TASK.get(t["status"], t["status"]),
                        "prazo": f"{t['due_at']:%d/%m/%Y}" if t["due_at"] else "—",
                        "escalada": f"sim, em {p['escalated_at']:%d/%m/%Y}" if p["escalated_at"] else ("sim" if t["escalated"] else "não"),
                        "com": t["assignee"] or "grupo fiscal"}], title="Tarefa de revisão")
    rec = ana.sql("SELECT id, kind, package, version, item_key, outcome, differences, decided_by FROM legislation.reconciliation "
                  "WHERE proposal = $1 ORDER BY id", p["id"])
    if rec:
        ana.table([{"pacote": f"{r['package']} {r['version']}", "item": r["item_key"], "resultado": OUTCOME[r["outcome"]],
                    "casos que mudam": len(_j(r["differences"]) or []), "decidido por": r["decided_by"] or "—",
                    "_actions": [{"label": "Adotar a do pacote", "program": "legislation.reconcile",
                                  "params": {"reconciliation": r["id"], "adopt": True}, "open": True},
                                 {"label": "Manter a nossa", "program": "legislation.reconcile",
                                  "params": {"reconciliation": r["id"], "adopt": False}, "open": True}]
                    if r["outcome"] == "different" else []} for r in rec],
                  title="Conciliação com o pacote fiscal oficial")
    ch = p["changes"]
    rules = ana.sql("SELECT r.id, r.name, r.tax, r.formulas, r.copied_from, r.status FROM tax.rule r WHERE r.id = ANY($1)",
                    ch.get("rules", [])) if ch.get("rules") else []
    ana.table([{"regra": r["id"], "tributo": r["tax"], "nome": r["name"], "substitui": r["copied_from"] or "—",
                "fórmulas": "; ".join(f"{n} = {e}" for n, e in _j(r["formulas"])), "situação": r["status"],
                "_actions": [{"label": "Abrir", "program": "tax.rule", "params": {"rule": r["id"]}, "open": True}]}
               for r in rules] + [{"regra": "tabela", "tributo": t["table_name"], "nome": t["key"], "substitui": "linha em vigor",
                                   "fórmulas": f"valor {t.get('value')}" + (f", dados {t['data']}" if t.get("data") else ""),
                                   "situação": "proposta", "_actions": []} for t in ch.get("tables", [])],
              title="O que muda", empty="Ainda não preenchida: diga a vigência e o que muda.",
              empty_action={"label": "Preencher", "program": "legislation.fill_proposal", "params": {"proposal": p["id"]}})
    if cases:
        ana.table([{"caso": d.get("name") or d.get("case"), "antes": json.dumps(d.get("before"), ensure_ascii=False)[:200],
                    "com a proposta": json.dumps(d.get("after"), ensure_ascii=False)[:200]} for d in cases["changed"]],
                  title=f"Casos de teste ({cases['run']} rodados)", empty="Nenhum caso muda de resultado", empty_good=True)
    if impact:
        ana.table([{"mês": m["month"], "imposto hoje": m["base"], "com a proposta": m["proposal"], "diferença": m["change"]}
                   for m in impact["monthly"]], title=f"Impacto nos impostos ({impact['weeks']} semanas de projeção)",
                  empty="Nenhum faturamento projetado no horizonte", empty_good=True)
        ana.table([{"cliente": c["name"], "diferença": c["change"]} for c in impact["customers"]],
                  title="Clientes mais afetados", empty="Nenhum cliente afetado", empty_good=True)
    if p["status"] in ("approved", "rejected"):
        ana.table([{"decisão": STATUS[p["status"]], "por": p["decided_by"], "em": p["decided_at"], "motivo": p["decision_reason"],
                    "enviada por": p["submitted_by"]}], title="Decisão")
    ana.actions(actions(p), title="Próximos passos")
    return {"proposal": p["id"], "status": p["status"], "changes": ch, "cases": cases, "impact": impact}


def actions(p):
    me, pid = ana.context.user, p["id"]
    tax = admin.can_change()
    filled = bool(p["changes"].get("rules") or p["changes"].get("tables"))
    out = []
    sug = p["suggestion"]
    usable = bool(sug and not sug.get("error") and sug.get("valid_from") and (sug.get("rules") or sug.get("tables")))
    if p["status"] == "draft" and tax:
        if usable:
            out.append({"label": "Aplicar a sugestão da leitura", "program": "legislation.apply_suggestion",
                        "params": {"proposal": pid}, "open": True, "style": "primary" if not filled else None})
        out.append({"label": "Preencher (vigência e o que muda)", "program": "legislation.fill_proposal",
                    "params": {"proposal": pid}, "open": True,
                    "style": "primary" if not filled and not usable else None})
        out.append({"label": "Ler a norma de novo (modelo)" if sug else "Ler a norma com o modelo",
                    "program": "legislation.suggest", "params": {"proposal": pid}, "open": True})
        if filled:
            out += [{"label": "Medir o impacto", "program": "legislation.impact", "params": {"proposal": pid}, "open": True},
                    {"label": "Enviar para outra pessoa aprovar", "program": "legislation.submit_proposal",
                     "params": {"proposal": pid}, "style": "primary"}]
    if p["status"] == "submitted" and tax:
        out.append({"label": "Medir o impacto de novo", "program": "legislation.impact", "params": {"proposal": pid}, "open": True})
        if me not in (p["submitted_by"], p["filled_by"]):
            out += [{"label": "Aprovar (vale na data da norma)", "program": "legislation.decide",
                     "params": {"proposal": pid, "approve": True}, "style": "primary", "open": True},
                    {"label": "Recusar", "program": "legislation.decide", "params": {"proposal": pid, "approve": False}, "open": True}]
        if me == p["submitted_by"]:
            out.append({"label": "Retirar para ajustar", "program": "legislation.withdraw_proposal", "params": {"proposal": pid}})
    out.append({"label": "Todas as propostas", "program": "legislation.overview", "open": True})
    return [{k: v for k, v in a.items() if v is not None} for a in out]
