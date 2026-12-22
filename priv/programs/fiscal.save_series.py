# ana:description Cadastra uma série de documentos fiscais (NFS-e, NF-e, NFC-e) do emitente, com o número de partida
# ana:role admin
# ana:category Fiscal/Documentos fiscais
"""Spec 059 (T-059-01, D6). A series is per issuer (the company's CNPJ, a branch of the same root, or the CPF of the
self-employed issuer), model and environment. The starting number is set only when the series is created — to go on
from the previous issuing system; after that, only the database moves it (fiscal.next_number)."""

from ana_lib.fiscal import documents as fd

PARAMS = {
    "model": {"type": "str", "required": True, "default": "nfse", "label": "modelo", "order": 1,
              "choices": [["nfse", "NFS-e (serviços, padrão nacional)"], ["nfe", "NF-e (modelo 55)"], ["nfce", "NFC-e (modelo 65)"]]},
    "series": {"type": "int", "required": True, "default": 1, "label": "série", "order": 2},
    "environment": {"type": "str", "default": "test", "label": "ambiente", "order": 3,
                    "choices": [["test", "Homologação (testes)"], ["production", "Produção"]]},
    "municipality": {"type": "str", "label": "município emissor (código IBGE, 7 dígitos; NFS-e)", "order": 4},
    "issuer_document": {"type": "str", "label": "CNPJ ou CPF do emitente (vazio: o da empresa)", "order": 5},
    "start": {"type": "int", "label": "próximo número (só na criação: continua a numeração anterior)", "order": 6},
    "retention_years": {"type": "int", "default": 5, "label": "guarda legal (anos)", "order": 7},
    "active": {"type": "bool", "default": True, "label": "ativa", "order": 8},
}
RESULT = {"value": "a série gravada: id, emitente, modelo, série, ambiente e próximo número"}
NEXT = [{"label": "Séries de documentos fiscais", "program": "fiscal.series", "open": True}]


def main(model, series, environment="test", municipality=None, issuer_document=None, start=None, retention_years=5,
         active=True):
    if model not in fd.MODELS or environment not in fd.ENVIRONMENTS:
        raise ana.Error("INVALID_PARAMETER", "modelo ou ambiente desconhecido")
    if environment == "production":
        # Production only after the homologation battery (spec 072, D8; CA-059-07) — the battery arrives in fase 1h.
        raise ana.Error("FISCAL_PRODUCTION_LOCKED", "a série de produção só abre depois da bateria de homologação aprovada")
    company = ana.sql_one("SELECT id, base.tax_id_norm(tax_id) AS doc FROM base.company ORDER BY id LIMIT 1")
    if not company:
        raise ana.Error("COMPANY_MISSING", "cadastre a empresa antes das séries")
    issuer = ana.sql_value("SELECT base.tax_id_norm($1)", issuer_document) if issuer_document else company["doc"]
    if not ana.sql_value("SELECT base.valid_cnpj($1) OR base.valid_cpf($1)", issuer):
        raise ana.Error("INVALID_PARAMETER", f"CNPJ ou CPF do emitente inválido: {issuer}")
    same = ana.sql_value("SELECT $1 = $2 OR (base.person_kind($1) = 'company' AND base.tax_id_root($1) = base.tax_id_root($2))",
                         issuer, company["doc"])
    if not same:
        raise ana.Error("INVALID_PARAMETER", "o emitente é a própria empresa ou um estabelecimento dela (mesma raiz do CNPJ)")
    if municipality is not None:
        municipality = municipality.strip()
    if model == "nfse" and not (municipality and municipality.isdigit() and len(municipality) == 7):
        raise ana.Error("INVALID_PARAMETER", "a NFS-e pede o código IBGE do município emissor, com 7 dígitos")
    if start is not None and start < 1:
        raise ana.Error("INVALID_PARAMETER", "o próximo número começa em 1")
    old = ana.sql_one("SELECT id, next_number FROM fiscal.series WHERE issuer_document = $1 AND model = $2 AND series = $3 "
                      "AND environment = $4", issuer, model, series, environment)
    if old:
        if start is not None and start != old["next_number"]:
            raise ana.Error("FISCAL_SERIES_NUMBER", f"a série já numera (próximo {old['next_number']}): o número só anda pelo banco")
        ana.sql_exec("UPDATE fiscal.series SET municipality = $2, retention_years = $3, active = $4 WHERE id = $1",
                     old["id"], municipality, retention_years, active)
        sid, nxt = old["id"], old["next_number"]
    else:
        r = ana.sql_one("INSERT INTO fiscal.series (company_id, issuer_document, model, series, environment, municipality, "
                        "next_number, retention_years, active, created_by) VALUES ($1, $2, $3, $4, $5, $6, COALESCE($7, 1), $8, $9, $10) "
                        "RETURNING id, next_number", company["id"], issuer, model, series, environment, municipality, start,
                        retention_years, active, ana.context.user)
        sid, nxt = r["id"], r["next_number"]
    ana.log(f"Série {series} de {fd.MODELS[model]} ({fd.ENVIRONMENTS[environment]}) {'atualizada' if old else 'criada'}: "
            f"próximo número {nxt}", "success", object="fiscal_series", key=str(sid))
    return {"id": sid, "issuer_document": issuer, "model": model, "series": series, "environment": environment,
            "next_number": nxt}
