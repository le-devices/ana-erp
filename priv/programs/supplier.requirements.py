# ana:description Fornecedores certificados: a política — que certificação é exigida de quem, e o que ela bloqueia
# ana:exposed yes
# ana:read_only yes
# ana:command exigencias
# ana:category Compras/Fornecedores certificados
"""Spec 071 (D6): the requirements in force and the types of certification (package data, P21)."""

from ana_lib.supplier import policy

SCOPE = {"all": "todos os fornecedores", "item_group": "grupo de itens", "product": "item", "supplier_group": "grupo de fornecedores"}
PARAMS = {}
STAGE = {"both": "compra e recebimento", "purchase": "compra", "receipt": "recebimento"}


def main():
    rows = ana.sql("SELECT q.id, q.cert_type, t.name, q.scope, q.scope_value, q.stage, q.reason, q.active, q.created_by "
                   "FROM supplier.requirement q JOIN supplier.cert_type t ON t.code = q.cert_type ORDER BY q.active DESC, t.name LIMIT 500")
    manage = policy.can_manage()
    ana.table([{"exige": r["name"], "de": SCOPE[r["scope"]] + (f" {r['scope_value']}" if r["scope_value"] else ""),
                "bloqueia": STAGE[r["stage"]], "por quê": r["reason"], "ativa": "sim" if r["active"] else "não",
                "_actions": [{"label": "Desligar" if r["active"] else "Religar", "program": "supplier.save_requirement",
                              "params": {"id": r["id"], "cert_type": r["cert_type"], "scope": r["scope"],
                                         "scope_value": r["scope_value"], "stage": r["stage"], "reason": r["reason"],
                                         "active": not r["active"]},
                              "confirm": "Desligar esta exigência libera as compras que ela bloqueava. Continuar?"
                              if r["active"] else "Religar bloqueia as compras de quem não tem a certificação. Continuar?"}]
                if manage else []} for r in rows],
              title="Exigências", empty="Nenhuma certificação exigida: compras não são bloqueadas por certificação.",
              empty_action={"label": "Exigir uma certificação", "program": "supplier.save_requirement"} if manage else None,
              empty_good=not manage)                   # without Purchasing's access there is nothing to do here
    ana.table([{"tipo": r["name"], "código": r["code"], "espécie": r["kind"], "emissor": r["issuer_hint"] or "—",
                "avisos (dias antes)": ", ".join(str(d) for d in r["warn_days"]), "pacote": r["package"] or "da empresa"}
               for r in ana.sql("SELECT code, name, kind, issuer_hint, warn_days, package FROM supplier.cert_type "
                                "WHERE active ORDER BY name")], title="Tipos de certificação")
    if manage:
        ana.actions([{"label": "Exigir uma certificação", "program": "supplier.save_requirement", "style": "primary"},
                     {"label": "Situação dos fornecedores", "program": "supplier.overview", "open": True}],
                    title="Próximos passos")
    return {"requirements": len(rows)}
