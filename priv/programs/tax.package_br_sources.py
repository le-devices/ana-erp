# ana:description Pacote de fontes oficiais da legislação vigiada: Confaz, Receita Federal, DOU, portais da NF-e e da NFS-e
# ana:kind library
"""Sources and tax terms of spec 070 (D1, T-070-01c; P21): the catalog is data, applied like a rule package, and new
sources come in new versions of a package — never in code.

Each source names the connector it reads through (created when missing: https, the official host only, no
credentials), the adapter of its list (rss, json, html_links) and what it covers. The terms are the words that name each
tax in a publication: the relevance filter compares them with the taxes the company pays.

CONFERIR NA PRIMEIRA COLETA: the addresses and link patterns below follow the public pages of each agency as published;
if a page changes, the source fails with a clear message (a finding of the checks) and a new version of this package
fixes it. The official gazette of each state is added by the company (or by the official package) for the states where
it operates — a state source outside the company's states is discarded without warning.
"""

NAME = "br_sources"
VERSION = "2026.12.1"
TITLE = "Fontes oficiais da legislação vigiada (Confaz, Receita, DOU, NF-e, NFS-e)"
NOTICE = "Endereços das páginas públicas dos órgãos — conferidos na primeira coleta; mudança de formato vira apontamento."

SOURCES = [
    {"code": "confaz_convenios", "name": "Confaz — convênios ICMS", "connector": "leg_confaz",
     "base_url": "https://www.confaz.fazenda.gov.br", "domains": ["www.confaz.fazenda.gov.br"],
     "path": "/legislacao/convenios", "adapter": "html_links",
     "adapter_config": {"link_pattern": r"/legislacao/convenios/\d{4}/[A-Za-z]{2}\d+_\d+"},
     "scope": "federal", "topics": ["icms", "icms_st", "icms_difal", "fcp"], "every_minutes": 360},
    {"code": "confaz_ajustes", "name": "Confaz — ajustes SINIEF", "connector": "leg_confaz",
     "base_url": "https://www.confaz.fazenda.gov.br", "domains": ["www.confaz.fazenda.gov.br"],
     "path": "/legislacao/ajustes", "adapter": "html_links",
     "adapter_config": {"link_pattern": r"/legislacao/ajustes/\d{4}/[A-Za-z]+\d+_\d+"},
     "scope": "federal", "topics": ["icms", "ipi"], "every_minutes": 720},
    {"code": "receita_normas", "name": "Receita Federal — atos normativos", "connector": "leg_receita",
     "base_url": "https://normas.receita.fazenda.gov.br", "domains": ["normas.receita.fazenda.gov.br"],
     "path": "/sijut2consulta/consulta.action", "adapter": "html_links",
     "adapter_config": {"link_pattern": r"link\.action\?idAto=\d+"},
     "scope": "federal", "topics": ["pis", "cofins", "ipi", "cbs", "irrf_wh", "csll_wh"], "every_minutes": 360},
    {"code": "dou_secao1", "name": "Diário Oficial da União — seção 1", "connector": "leg_dou",
     "base_url": "https://www.in.gov.br", "domains": ["www.in.gov.br"],
     "path": "/leiturajornal?secao=do1", "adapter": "html_links",
     "adapter_config": {"link_pattern": r"/web/dou/-/[a-z0-9-]+"},
     "scope": "federal", "topics": ["pis", "cofins", "ipi", "cbs", "ibs", "simples"], "every_minutes": 240, "max_items": 200},
    {"code": "nfe_notas_tecnicas", "name": "Portal da NF-e — notas técnicas", "connector": "leg_nfe",
     "base_url": "https://www.nfe.fazenda.gov.br", "domains": ["www.nfe.fazenda.gov.br"],
     "path": "/portal/listaConteudo.aspx?tipoConteudo=04BIflQt1aY=", "adapter": "html_links",
     "adapter_config": {"link_pattern": r"exibirArquivo\.aspx\?conteudo="},
     "scope": "federal", "topics": ["icms", "ipi", "cbs", "ibs"], "every_minutes": 1440},
    {"code": "nfse_documentacao", "name": "NFS-e nacional — documentação técnica", "connector": "leg_govbr",
     "base_url": "https://www.gov.br", "domains": ["www.gov.br"],
     "path": "/nfse/pt-br/biblioteca/documentacao-tecnica", "adapter": "html_links",
     "adapter_config": {"link_pattern": r"/nfse/pt-br/biblioteca/documentacao-tecnica/.+"},
     "scope": "federal", "topics": ["iss", "cbs", "ibs"], "every_minutes": 1440},
]

TERMS = {
    "icms": ["ICMS", "Convênio ICMS", "circulação de mercadorias", "Ajuste SINIEF"],
    "icms_st": ["substituição tributária", "MVA", "margem de valor agregado", "CEST"],
    "icms_difal": ["diferencial de alíquota", "DIFAL"],
    "icms_difal_in": ["diferencial de alíquota", "DIFAL", "uso e consumo"],
    "fcp": ["Fundo de Combate à Pobreza", "FCP", "FECP"],
    "ipi": ["IPI", "produtos industrializados", "TIPI"],
    "pis": ["PIS", "PIS/Pasep"],
    "cofins": ["COFINS"],
    "pis_wh": ["retenção na fonte", "PIS"],
    "cofins_wh": ["retenção na fonte", "COFINS"],
    "csll_wh": ["CSLL", "retenção na fonte"],
    "irrf_wh": ["IRRF", "imposto de renda retido"],
    "cbs": ["CBS", "Contribuição Social sobre Bens e Serviços"],
    "ibs": ["IBS", "Imposto sobre Bens e Serviços", "Comitê Gestor do IBS"],
    "iss": ["ISS", "ISSQN", "imposto sobre serviços"],
    "iss_simples_wh": ["ISS", "ISSQN"],
    "simples": ["Simples Nacional", "CGSN", "Lei Complementar nº 123"],
}
