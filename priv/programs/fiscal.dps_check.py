# ana:description Confere a NFS-e de uma fatura de serviço: o que vai na DPS e o que falta no cadastro, com o link para corrigir
# ana:exposed yes
# ana:read_only yes
# ana:category Fiscal/Documentos fiscais
"""Spec 059 fase 1, etapa 3 (T-059-02, T-059-04; RF-059-01, D1). Before any number is reserved, the person sees the
DPS the invoice would give — provider, taker, service, values and the taxes the engine recorded — and every
pendência of the registry with the routine that fixes it. Nothing is written: the number shown is the series' next."""

from ana_lib.fiscal import nfse

PARAMS = {
    "origin": {"type": "str", "required": True, "default": "project_invoice", "label": "fatura", "order": 1,
               "choices": [["project_invoice", "Fatura de projeto"], ["field_invoice", "Fatura de OS"],
                           ["sales_invoice", "Fatura de venda"]]},
    "key": {"type": "str", "required": True, "label": "número (da fatura do projeto, da OS ou do pedido)", "order": 2},
    "series": {"type": "int", "label": "série da NFS-e (id; vazio: a ativa da empresa)", "order": 3},
}
RESULT = {"keys": ["ready", "pending", "id", "origin", "values", "calculated", "xml"]}


def main(origin, key, series=None):
    try:
        key = nfse.origin_key(origin, key)
    except ValueError as e:
        raise ana.ParamError(str(e)) from None
    row = nfse.series_row(series)
    if series and not row:
        raise ana.ParamError(f"série {series} da NFS-e não encontrada ou desativada")
    c = nfse.check(origin, key, row)
    f = c["facts"]
    nfse.show(c, f"NFS-e da {nfse.ORIGINS[origin]} {key}" + (" — pronta para emitir" if c["ready"] else ""))
    return {"ready": c["ready"], "pending": [{k: p.get(k) for k in ("text", "fact", "fix", "action")} for p in c["pending"]], "id": c["id"], "origin": c["origin"],
            "values": {k: (str(v) if v is not None else None) for k, v in f.items()}, "calculated": c["calculated"],
            "xml": c["xml"]}
