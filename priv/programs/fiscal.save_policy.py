# ana:description Liga ou desliga "faturar emite": por tipo de fatura, a série da nota e o serviço do canal com o governo
# ana:role admin
# ana:category Fiscal/Documentos fiscais
"""Spec 059 (D3, etapa 4, RF-059-03). With the policy on for a kind of invoice, invoicing issues the note in the same
step: the series numbers it, the note goes to the channel's queue in the invoicing transaction and the invoice's bills
wait for the authorization. Off (or without a policy), invoicing stays as it was. Turning it on checks what invoicing
would need: an active NFS-e series and an active service of the channel for the obligation."""

from ana_lib.fiscal import documents as fd
from ana_lib.fiscal import nfse

PARAMS = {
    "origin": {"type": "str", "required": True, "label": "tipo de fatura", "order": 1,
               "choices": [["project_invoice", "Fatura de projeto"], ["field_invoice", "Fatura de OS"],
                           ["sales_invoice", "Fatura de venda (os serviços do pedido)"]]},
    "series": {"type": "int", "required": True, "label": "série da nota (o id em Séries de documentos fiscais)", "order": 2},
    "obligation": {"type": "str", "required": True, "default": "nfse", "label": "obrigação no canal com o governo", "order": 3},
    "service": {"type": "str", "label": "serviço do canal (vazio: o único ativo da obrigação)", "order": 4},
    "active": {"type": "bool", "default": True, "label": "faturar emite", "order": 5},
}
RESULT = {"keys": ["origin", "series", "obligation", "service", "active"]}
NEXT = [{"label": "Séries de documentos fiscais", "program": "fiscal.series", "open": True}]


def main(origin, series, obligation="nfse", service=None, active=True):
    if origin not in nfse.ORIGINS:
        raise ana.Error("INVALID_PARAMETER", "tipo de fatura desconhecido")
    s = ana.sql_one("SELECT id, model, series, environment, active FROM fiscal.series WHERE id = $1", series)
    if not s:
        raise ana.Error("INVALID_PARAMETER", f"série {series} não encontrada")
    if s["model"] != "nfse":
        raise ana.Error("FISCAL_MODEL", f"a série {s['series']} é de {fd.MODELS[s['model']]}: nesta versão a fatura emite NFS-e")
    service = (service or "").strip() or None
    obligation = (obligation or "").strip()
    if active:
        if not s["active"]:
            raise ana.Error("INVALID_PARAMETER", f"a série {s['series']} está inativa")
        services = [r["code"] for r in ana.sql("SELECT code FROM gov.service WHERE obligation = $1 AND active "
                                               "AND ($2::text IS NULL OR code = $2) ORDER BY code", obligation, service)]
        if not services:
            raise ana.Error("GOV_SERVICE", f"nenhum serviço ativo do canal para a obrigação {obligation}: cadastre-o em "
                                           "Administração → Governo")
        if service is None and len(services) > 1:
            raise ana.Error("GOV_SERVICE", f"mais de um serviço ativo para a obrigação {obligation}: escolha um "
                                           f"({', '.join(services)})")
    ana.sql_exec("INSERT INTO fiscal.policy (origin_kind, series_id, obligation, service, active, updated_by) "
                 "VALUES ($1, $2, $3, $4, $5, $6) ON CONFLICT (origin_kind) DO UPDATE SET series_id = EXCLUDED.series_id, "
                 "obligation = EXCLUDED.obligation, service = EXCLUDED.service, active = EXCLUDED.active, "
                 "updated_by = EXCLUDED.updated_by, updated_at = now()",
                 origin, s["id"], obligation, service, bool(active), ana.context.user)
    ana.log(f"{nfse.ORIGINS[origin].capitalize()}: faturar {'emite a NFS-e' if active else 'não emite nota'} "
            f"(série {s['series']}, {fd.ENVIRONMENTS[s['environment']]})", "success", object="fiscal_policy", key=origin)
    return {"origin": origin, "series": s["id"], "obligation": obligation, "service": service, "active": bool(active)}
