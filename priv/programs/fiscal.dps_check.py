# ana:description Confere a NFS-e de uma fatura de serviço: o que vai na DPS e o que falta no cadastro, com o link para corrigir
# ana:exposed yes
# ana:read_only yes
# ana:category Fiscal/Documentos fiscais
"""Spec 059 fase 1, etapa 3 (T-059-02, T-059-04; RF-059-01, D1). Before any number is reserved, the person sees the
DPS the invoice would give — provider, taker, service, values and the taxes the engine recorded — and every
pendência of the registry with the routine that fixes it. Nothing is written: the number shown is the series' next."""

from decimal import Decimal

from ana_lib.fiscal import nfse
from ana_lib.util.format import money

PARAMS = {
    "origin": {"type": "str", "required": True, "default": "project_invoice", "label": "fatura", "order": 1,
               "choices": [["project_invoice", "Fatura de projeto"], ["field_invoice", "Fatura de OS"],
                           ["sales_invoice", "Fatura de venda"]]},
    "key": {"type": "str", "required": True, "label": "número (da fatura do projeto, da OS ou do pedido)", "order": 2},
    "series": {"type": "int", "label": "série da NFS-e (id; vazio: a ativa da empresa)", "order": 3},
}
RESULT = {"keys": ["ready", "pending", "id", "origin", "values", "calculated", "xml"]}

_SHOW = [("Prestador", "issuer.document"), ("Inscrição municipal", "issuer.municipal_registration"),
         ("Tomador", "taker.name"), ("CNPJ/CPF do tomador", "taker.document"),
         ("Código de tributação nacional", "service.national_code"), ("NBS", "service.nbs"),
         ("Serviço", "service.description"), ("Valor do serviço", "amount.services"), ("Competência", "competence"),
         ("Número previsto", "number")]
_WHERE = {"company": "Administração → Empresa", "none": "na própria fatura"}
_TAX_FIELD = {"rate": "alíquota", "amount": "valor", "withheld": "retido"}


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
    shown = [{"campo": label, "valor": money(f[k]) if k == "amount.services" and f.get(k) is not None
              else (str(f[k]) if f.get(k) not in (None, "") else "—")} for label, k in _SHOW]
    for k in sorted(k for k in f if k.startswith("tax.") and k.count(".") == 2 and not k.endswith(".is_withheld")):
        _, code, field = k.split(".")
        shown.append({"campo": f"{code.upper()} — {_TAX_FIELD[field]}",
                      "valor": f"{(f[k] * 100).quantize(Decimal('0.01'))}%" if field == "rate" else money(f[k])})
    title = f"NFS-e da {nfse.ORIGINS[origin]} {key}"
    ana.table(shown, title=title + (" — pronta para emitir" if c["ready"] else " — com pendências"))
    if not c["calculated"]:
        ana.log("sem cálculo de impostos gravado para o serviço desta fatura: a nota sai sem ISS e sem retenções")
    if c["pending"]:
        ana.table([{"pendência": p["text"],
                    "onde corrigir": p["action"]["label"] if p.get("action") else _WHERE.get(p["fix"], "—"),
                    **({"_actions": [p["action"]]} if p.get("action") else {})}
                   for p in c["pending"]], title="O que falta antes de emitir")
    return {"ready": c["ready"], "pending": [{k: p.get(k) for k in ("text", "fact", "fix", "action")} for p in c["pending"]], "id": c["id"], "origin": c["origin"],
            "values": {k: (str(v) if v is not None else None) for k, v in f.items()}, "calculated": c["calculated"],
            "xml": c["xml"]}
