# ana:description Legislação vigiada: propostas a decidir, publicações lidas e descartadas, fontes e perfil fiscal
# ana:exposed yes
# ana:read_only yes
# ana:command legislacao
# ana:category Fiscal/Legislação
"""Home of spec 070 (P18/P19): what needs a decision first — open proposals by the nearest validity — then what was
read (relevant and discarded, with the reason), the sources and the fiscal profile the filter uses."""

import datetime
import json

from ana_lib.legislation import watch

ME = "legislation.overview"
VIEWS = [("proposals", "Propostas"), ("upcoming", "A vigorar"), ("publications", "Publicações"), ("sources", "Fontes"),
         ("profile", "Perfil fiscal")]
STATUS = {"draft": "em preparo", "submitted": "aguarda decisão", "approved": "aprovada", "rejected": "recusada"}

PARAMS = {"view": {"type": "str", "default": "proposals", "label": "aba",
                   "choices": [["proposals", "Propostas"], ["upcoming", "A vigorar"], ["publications", "Publicações"],
                               ["sources", "Fontes"],
                               ["profile", "Perfil fiscal"]]},
          "discarded": {"type": "bool", "default": False, "label": "mostrar também as descartadas"}}
# Spec 085 (T-085-04): what main returns, as contract — the reader of the contract cannot tell it from the code.
RESULT = {"value": "o quadro da visão pedida: propostas, a vigorar, publicações, fontes ou perfil"}


def main(view="proposals", discarded=False):
    ana.tabs([{"label": label, "program": ME, "params": {"view": v}, "open": True} for v, label in VIEWS], current=view)
    return {"proposals": proposals, "upcoming": upcoming, "publications": lambda: publications(discarded), "sources": sources,
            "profile": profile}.get(view, proposals)()


def _money(v):
    return f"R$ {float(v):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def proposals():
    rows = ana.sql("SELECT id, title, status, valid_from, impact, submitted_by, created_at FROM legislation.proposal "
                   "ORDER BY status IN ('approved', 'rejected'), valid_from NULLS FIRST, id DESC LIMIT 200")
    today = datetime.date.today()
    open_ = [r for r in rows if r["status"] in ("draft", "submitted")]
    soon = [r for r in open_ if r["valid_from"] and r["valid_from"] <= today + datetime.timedelta(days=90)]
    ana.metrics([{"label": "Abertas", "value": len(open_), "status": "warn" if open_ else "ok"},
                 {"label": "Aguardam decisão", "value": len([r for r in open_ if r["status"] == "submitted"])},
                 {"label": "Vigoram em 90 dias", "value": len(soon), "status": "warn" if soon else "ok"}],
                title="Legislação vigiada")
    ana.table([{"proposta": r["id"], "norma": r["title"], "situação": STATUS[r["status"]],
                "vigência": r["valid_from"] or "a preencher",
                "impacto por mês": _money(json.loads(r["impact"])["monthly_avg"]) if isinstance(r["impact"], str)
                else (_money(r["impact"]["monthly_avg"]) if r["impact"] else "a medir"),
                "_actions": [{"label": "Abrir", "program": "legislation.proposal", "params": {"proposal": r["id"]}, "open": True}]}
               for r in rows], title="Propostas",
              empty="Nenhuma proposta: quando uma fonte publicar algo que afete a empresa, aparece aqui.",
              empty_action={"label": "Registrar uma norma à mão", "program": "legislation.new_proposal"})
    ana.actions([{"label": "Registrar uma norma à mão", "program": "legislation.new_proposal", "open": True},
                 {"label": "Coletar agora", "program": "legislation.collect", "open": True}], title="Próximos passos")
    return {"open": len(open_), "soon": len(soon)}


def upcoming():
    """D7: the changes coming into force in 90 days — approved or still open — with the impact of each, and the
    reconciliations with the official package waiting for a decision."""
    rows = ana.sql("SELECT id, title, status, valid_from, impact, escalated_at FROM legislation.proposal "
                   "WHERE status IN ('draft', 'submitted', 'approved') AND valid_from BETWEEN current_date AND current_date + 90 "
                   "ORDER BY valid_from, id LIMIT 200")
    ana.table([{"vigência": r["valid_from"], "norma": r["title"], "situação": STATUS[r["status"]]
                + (" — escalada" if r["escalated_at"] and r["status"] != "approved" else ""),
                "impacto por mês": _money((json.loads(r["impact"]) if isinstance(r["impact"], str) else r["impact"])["monthly_avg"])
                if r["impact"] else "a medir",
                "_actions": [{"label": "Abrir", "program": "legislation.proposal", "params": {"proposal": r["id"]}, "open": True}]}
               for r in rows], title="Mudanças a vigorar nos próximos 90 dias",
              empty="Nenhuma mudança de legislação a vigorar em 90 dias.", empty_good=True)
    rec = ana.sql("SELECT r.id, r.proposal, r.package, r.version, r.item_key, r.differences, p.title FROM legislation.reconciliation r "
                  "JOIN legislation.proposal p ON p.id = r.proposal WHERE r.outcome = 'different' ORDER BY r.id LIMIT 100")
    if rec:
        ana.table([{"pacote": f"{r['package']} {r['version']}", "item": r["item_key"], "proposta": r["title"],
                    "casos que mudam": len(json.loads(r["differences"]) if isinstance(r["differences"], str) else r["differences"]),
                    "_actions": [{"label": "Adotar a do pacote", "program": "legislation.reconcile",
                                  "params": {"reconciliation": r["id"], "adopt": True}, "open": True},
                                 {"label": "Manter a nossa", "program": "legislation.reconcile",
                                  "params": {"reconciliation": r["id"], "adopt": False}, "open": True}]} for r in rec],
                  title="Pacote oficial diferente da regra aprovada aqui")
    return {"upcoming": len(rows), "reconciliations": len(rec)}


def publications(discarded):
    rows = ana.sql("SELECT p.id, p.source, s.name AS source_name, p.published_on, p.title, p.link, p.relevant, p.reason, "
                   "p.collected_at, (SELECT id FROM legislation.proposal x WHERE x.publication = p.id) AS proposal "
                   "FROM legislation.publication p JOIN legislation.source s ON s.code = p.source "
                   "WHERE p.relevant OR $1 ORDER BY p.collected_at DESC LIMIT 300", bool(discarded))
    ana.table([{"publicação": r["title"], "fonte": r["source_name"], "data": r["published_on"] or "—",
                "relevante": "sim" if r["relevant"] else "não", "motivo": r["reason"],
                "_actions": ([{"label": "Proposta", "program": "legislation.proposal", "params": {"proposal": r["proposal"]},
                               "open": True}] if r["proposal"] else
                             [{"label": "Virar proposta", "program": "legislation.promote", "params": {"publication": r["id"]},
                               "open": True}])} for r in rows],
              title="Publicações lidas" + (" (todas)" if discarded else " (relevantes)"),
              empty="Nada lido ainda.", empty_good=True)
    ana.actions([{"label": "Mostrar só as relevantes" if discarded else "Mostrar também as descartadas", "program": ME,
                  "params": {"view": "publications", "discarded": not discarded}, "open": True}], title="Filtro")
    return {"publications": len(rows)}


def sources():
    rows = ana.sql("SELECT code, name, scope, uf, city, adapter, every_minutes, active, last_ok, last_error, failures, package "
                   "FROM legislation.source ORDER BY name LIMIT 500")
    scope = {"federal": "federal", "state": "estadual", "city": "municipal"}
    ana.table([{"fonte": r["name"], "escopo": scope[r["scope"]] + (f" ({r['uf']})" if r["uf"] else ""),
                "a cada": f"{r['every_minutes'] // 60} h" if r["every_minutes"] >= 60 else f"{r['every_minutes']} min",
                "última leitura com novidade": r["last_ok"] or "—",
                "situação": ("desligada" if not r["active"] else
                             f"falhou {r['failures']}×: {r['last_error']}" if r["failures"] else "ok"),
                "pacote": r["package"] or "da empresa",
                "_actions": [{"label": "Coletar agora", "program": "legislation.collect", "params": {"source": r["code"]},
                              "open": True}]} for r in rows],
              title="Fontes vigiadas", empty="Nenhuma fonte: aplique o pacote de fontes oficiais em Impostos → Aplicar pacote.",
              empty_action={"label": "Aplicar pacote", "program": "tax.apply_package", "params": {"package": "br_sources"}})
    return {"sources": len(rows)}


def profile():
    p = watch.profile()
    ana.table([{"o quê": "Regime", "valor": p["regime"] or "não informado no cadastro da empresa"},
               {"o quê": "UF e município da empresa", "valor": f"{p['uf'] or '—'} / {p['city'] or '—'}"},
               {"o quê": "UFs onde opera (empresa, clientes e fornecedores de 12 meses)", "valor": ", ".join(sorted(p["ufs"])) or "—"},
               {"o quê": "Tributos que recolhe", "valor": ", ".join(sorted(p["taxes"])) or "nenhum"},
               {"o quê": "NCMs dos itens", "valor": ", ".join(sorted(p["ncms"])[:30]) + (" …" if len(p["ncms"]) > 30 else "") or "nenhum"}],
              title="Perfil fiscal usado na filtragem (calculado agora, nada é gravado)")
    return {"ufs": sorted(p["ufs"]), "taxes": sorted(p["taxes"]), "ncms": len(p["ncms"])}
