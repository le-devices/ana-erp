# ana:description Pacote do leiaute da DPS da NFS-e nacional: elementos, ordem, limites e mensagens de pendência (dados)
# ana:kind library
"""The layout of the DPS of the national NFS-e as data (spec 059, D2, P21; T-072-04 will give it validity in a table).

The program that assembles the DPS (fiscal.nfse) knows only business facts — the issuer's document, the taker's name,
the service code, the value of each tax by its layout code (tax.tax.layout_code). Which XML element carries each fact,
in what order, with what limits and when it is required lives here. A change of the layout is a new VERSION of this
package, never a change of the program.

CONFERIR NA HOMOLOGAÇÃO (fase 1h): the element names follow the manual of the national NFS-e API (v1.2) and the layout
annex of the DPS as the plan recorded them on 22/12/2026; the official XSD could not be read automatically. The real
homologation checks them and corrects them here, by data.

Element of TEMPLATE: {"tag", one of "slot" (a fact), "fixed" (a constant), "children" (elements); and optionally
"attrs" ({name: "{slot}" or constant}), "when" (included only when the fact has a value), "when_any" (any of the facts),
"unless" (included only when the fact has no value), "default" (the value when the fact has none),
"required" (pendência when the fact is missing), "format" (money, percent, date, datetime, int, digits), "map"
({fact value: text}), "max" (characters), "pattern" (regular expression the text must match)}.
"""

NAME = "nfse_national"
VERSION = "1.01-2026.12.1"
VALID_FROM = "2026-01-01"
NAMESPACE = "http://www.sped.fazenda.gov.br/nfse"
ROOT_VERSION = "1.01"
APP = "ANA"

# Operations of the tax engine whose part of the document is a service of the NFS-e (goods go to the NF-e, fase 2).
SERVICE_OPERATIONS = ("service_sale",)

ENVIRONMENT = {"production": "1", "test": "2"}
# The company's tax regime (base.company.tax_regime) → option for the Simples Nacional of the provider.
SIMPLES_OPTION = {"mei": "2", "simples": "3", "simples_excess": "3"}
SIMPLES_OPTION_DEFAULT = "1"
# Within the Simples (ME/EPP), how the taxes are paid: 1 = federal and municipal taxes by the Simples.
SIMPLES_REGIME = {"3": "1"}

# Facts the template reads, with what the person sees when one is missing: the label and where to fix it.
# "fix": party (the taker's registry), company (the company's registry), attribute (a fiscal attribute; "attribute"
# names it), series (the fiscal series), tax (the tax rules), none (the document itself).
FACTS = {
    "series.municipality": {"label": "município emissor da série da NFS-e (código IBGE)", "fix": "series"},
    "issuer.document": {"label": "CNPJ ou CPF da empresa", "fix": "company"},
    "issuer.municipal_registration": {"label": "inscrição municipal da empresa", "fix": "company"},
    "taker.document": {"label": "CNPJ ou CPF do tomador", "fix": "party"},
    "taker.name": {"label": "nome do tomador", "fix": "party"},
    "service.national_code": {"label": "código de tributação nacional do serviço (6 dígitos)", "fix": "attribute",
                              "attribute": "national_service_code"},
    "service.description": {"label": "descrição do serviço", "fix": "none"},
    "service.location": {"label": "município da prestação (código IBGE)", "fix": "series"},
    "amount.services": {"label": "valor do serviço", "fix": "none"},
}
# Facts required besides the required elements: one of two elements (CNPJ or CPF) must be there.
REQUIRED = ("issuer.document", "taker.document")

_MONEY = {"format": "money", "pattern": r"^\d{1,13}\.\d{2}$"}
_PERCENT = {"format": "percent", "pattern": r"^\d{1,3}\.\d{2}$"}

TEMPLATE = {"tag": "DPS", "attrs": {"xmlns": NAMESPACE, "versao": ROOT_VERSION}, "children": [
    {"tag": "infDPS", "attrs": {"Id": "{id}"}, "children": [
        {"tag": "tpAmb", "slot": "environment", "required": True, "pattern": r"^[12]$"},
        {"tag": "dhEmi", "slot": "issued_at", "required": True, "format": "datetime"},
        {"tag": "verAplic", "slot": "app", "required": True, "max": 20},
        {"tag": "serie", "slot": "series.number", "required": True, "format": "int", "pattern": r"^\d{1,5}$"},
        {"tag": "nDPS", "slot": "number", "required": True, "format": "int", "pattern": r"^[1-9]\d{0,14}$"},
        {"tag": "dCompet", "slot": "competence", "required": True, "format": "date"},
        {"tag": "tpEmit", "fixed": "1"},
        {"tag": "cLocEmi", "slot": "series.municipality", "required": True, "pattern": r"^\d{7}$"},
        {"tag": "prest", "children": [
            {"tag": "CNPJ", "slot": "issuer.cnpj", "when": "issuer.cnpj", "pattern": r"^[0-9A-Z]{12}\d{2}$"},
            {"tag": "CPF", "slot": "issuer.cpf", "when": "issuer.cpf", "pattern": r"^\d{11}$"},
            {"tag": "IM", "slot": "issuer.municipal_registration", "required": True, "max": 15},
            {"tag": "fone", "slot": "issuer.phone", "when": "issuer.phone", "format": "digits", "pattern": r"^\d{6,20}$"},
            {"tag": "email", "slot": "issuer.email", "when": "issuer.email", "max": 80},
            {"tag": "regTrib", "children": [
                {"tag": "opSimpNac", "slot": "issuer.simples_option", "required": True, "pattern": r"^[123]$"},
                {"tag": "regApTribSN", "slot": "issuer.simples_regime", "when": "issuer.simples_regime"},
                {"tag": "regEspTrib", "fixed": "0"},
            ]},
        ]},
        {"tag": "toma", "children": [
            {"tag": "CNPJ", "slot": "taker.cnpj", "when": "taker.cnpj", "pattern": r"^[0-9A-Z]{12}\d{2}$"},
            {"tag": "CPF", "slot": "taker.cpf", "when": "taker.cpf", "pattern": r"^\d{11}$"},
            {"tag": "IM", "slot": "taker.municipal_registration", "when": "taker.municipal_registration", "max": 15},
            {"tag": "xNome", "slot": "taker.name", "required": True, "max": 300},
            {"tag": "email", "slot": "taker.email", "when": "taker.email", "max": 80},
        ]},
        {"tag": "serv", "children": [
            {"tag": "locPrest", "children": [
                {"tag": "cLocPrestacao", "slot": "service.location", "required": True, "pattern": r"^\d{7}$"},
            ]},
            {"tag": "cServ", "children": [
                {"tag": "cTribNac", "slot": "service.national_code", "required": True, "format": "digits",
                 "pattern": r"^\d{6}$"},
                {"tag": "xDescServ", "slot": "service.description", "required": True, "max": 2000},
                {"tag": "cNBS", "slot": "service.nbs", "when": "service.nbs", "format": "digits", "pattern": r"^\d{9}$"},
            ]},
        ]},
        {"tag": "valores", "children": [
            {"tag": "vServPrest", "children": [
                {"tag": "vServ", "slot": "amount.services", "required": True, **_MONEY},
            ]},
            {"tag": "trib", "children": [
                {"tag": "tribMun", "children": [
                    {"tag": "tribISSQN", "fixed": "1"},
                    {"tag": "pAliq", "slot": "tax.iss.rate", "when": "tax.iss.rate", **_PERCENT},
                    {"tag": "tpRetISSQN", "slot": "tax.iss.is_withheld", "map": {"True": "2", "False": "1"},
                     "default": False, "required": True},
                ]},
                {"tag": "tribFed", "when_any": ["tax.pis.withheld", "tax.cofins.withheld", "tax.inss.withheld",
                                                 "tax.irrf.withheld", "tax.csll.withheld"], "children": [
                    {"tag": "piscofins", "when_any": ["tax.pis.withheld", "tax.cofins.withheld"], "children": [
                        {"tag": "CST", "fixed": "01"},
                        {"tag": "vBCPisCofins", "slot": "amount.services", **_MONEY},
                        {"tag": "pAliqPis", "slot": "tax.pis.rate", "when": "tax.pis.rate", **_PERCENT},
                        {"tag": "pAliqCofins", "slot": "tax.cofins.rate", "when": "tax.cofins.rate", **_PERCENT},
                        {"tag": "vPis", "slot": "tax.pis.withheld", "when": "tax.pis.withheld", **_MONEY},
                        {"tag": "vCofins", "slot": "tax.cofins.withheld", "when": "tax.cofins.withheld", **_MONEY},
                        {"tag": "tpRetPisCofins", "fixed": "1"},
                    ]},
                    {"tag": "vRetCP", "slot": "tax.inss.withheld", "when": "tax.inss.withheld", **_MONEY},
                    {"tag": "vRetIRRF", "slot": "tax.irrf.withheld", "when": "tax.irrf.withheld", **_MONEY},
                    {"tag": "vRetCSLL", "slot": "tax.csll.withheld", "when": "tax.csll.withheld", **_MONEY},
                ]},
                {"tag": "totTrib", "children": [
                    {"tag": "pTotTribSN", "slot": "tax.simples.rate", "when": "tax.simples.rate", **_PERCENT},
                    {"tag": "indTotTrib", "fixed": "0", "unless": "tax.simples.rate"},
                ]},
            ]},
        ]},
    ]},
]}

# The DANFSE (Documento Auxiliar da NFS-e), read from the authorized NFS-e itself — never from the registry, which may
# have changed since. Paths are relative to infNFSe ("nNFSe") or to the DPS inside it ("DPS/..."); the first one found
# is shown. CONFERIR NA HOMOLOGAÇÃO (fase 1h): the consultation address of the QR Code and the blocks follow the
# technical note of the DANFSE as the plan recorded them; the real homologation corrects them here, by data.
DANFSE = {
    "title": "DANFSe — Documento Auxiliar da NFS-e",
    "qr": "https://www.nfse.gov.br/ConsultaPublica/?tpc=1&chave={key}",
    "environment": {"1": "", "2": "SEM VALOR FISCAL — emitida em ambiente de homologação"},
    "header": [
        ("Número da NFS-e", ["nNFSe"]),
        ("Competência", ["DPS/infDPS/dCompet"], "date"),
        ("Emissão da DPS", ["DPS/infDPS/dhEmi"], "datetime"),
        ("Processamento", ["dhProc"], "datetime"),
        ("Série / número da DPS", ["DPS/infDPS/serie", "DPS/infDPS/nDPS"], "join"),
    ],
    "blocks": [
        ("Prestador", [
            ("CNPJ / CPF", ["DPS/infDPS/prest/CNPJ", "DPS/infDPS/prest/CPF"], "document"),
            ("Inscrição municipal", ["DPS/infDPS/prest/IM"]),
            ("Telefone", ["DPS/infDPS/prest/fone"]),
            ("E-mail", ["DPS/infDPS/prest/email"]),
            ("Simples Nacional", ["DPS/infDPS/prest/regTrib/opSimpNac"], {"1": "não optante", "2": "MEI", "3": "ME/EPP"}),
        ]),
        ("Tomador", [
            ("CNPJ / CPF", ["DPS/infDPS/toma/CNPJ", "DPS/infDPS/toma/CPF"], "document"),
            ("Nome", ["DPS/infDPS/toma/xNome"]),
            ("Inscrição municipal", ["DPS/infDPS/toma/IM"]),
            ("E-mail", ["DPS/infDPS/toma/email"]),
        ]),
        ("Serviço", [
            ("Código de tributação nacional", ["DPS/infDPS/serv/cServ/cTribNac"]),
            ("NBS", ["DPS/infDPS/serv/cServ/cNBS"]),
            ("Local da prestação (IBGE)", ["DPS/infDPS/serv/locPrest/cLocPrestacao"]),
            ("Descrição", ["DPS/infDPS/serv/cServ/xDescServ"], "text"),
        ]),
        ("Tributação municipal (ISSQN)", [
            ("Alíquota", ["DPS/infDPS/valores/trib/tribMun/pAliq"], "percent"),
            ("Retenção do ISSQN", ["DPS/infDPS/valores/trib/tribMun/tpRetISSQN"],
             {"1": "não retido", "2": "retido pelo tomador", "3": "retido pelo intermediário"}),
        ]),
        ("Tributação federal (retenções)", [
            ("PIS", ["DPS/infDPS/valores/trib/tribFed/piscofins/vPis"], "money"),
            ("COFINS", ["DPS/infDPS/valores/trib/tribFed/piscofins/vCofins"], "money"),
            ("Contribuição previdenciária", ["DPS/infDPS/valores/trib/tribFed/vRetCP"], "money"),
            ("IRRF", ["DPS/infDPS/valores/trib/tribFed/vRetIRRF"], "money"),
            ("CSLL", ["DPS/infDPS/valores/trib/tribFed/vRetCSLL"], "money"),
        ]),
        ("Valor", [
            ("Valor do serviço", ["DPS/infDPS/valores/vServPrest/vServ"], "money"),
            ("Tributos (Simples Nacional, %)", ["DPS/infDPS/valores/trib/totTrib/pTotTribSN"], "percent"),
        ]),
    ],
}
