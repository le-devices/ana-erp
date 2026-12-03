# ana:description Pacote de regras de exemplo: mercadorias no Brasil — ICMS (próprio, ST, DIFAL, FCP), IPI, PIS/COFINS, Simples anexos I e II, créditos nas compras — conferir com o contador
# ana:kind library
"""Example rule package for goods in Brazil (spec 049, phase 2, T-049-08, CA-049-06; D11/P21).

Pure data, like the other packages: the engine knows none of these names. A change in the law is a new
version of this package (a product update), applied with `tax.apply_package` after the company's test cases.

Operations: `sale` and `sale_return` (emitter = the company, recipient = the customer); `purchase` and
`purchase_return` (emitter = the company, recipient = the supplier). A return uses the rules of its origin and the
caller reverses the postings. Items of a purchase carry `destination`: `stock` (resale or industrialization) or
`consumption` (use, consumption or fixed assets) — an operational fact the purchase already knows.

- ICMS: internal rate of the state, or interstate (7% from the South/Southeast except ES to the other regions,
  12% otherwise, 4% for imported goods — Resolução do Senado 13/2012); from 2029 to 2032 the rates fall to
  9/10, 8/10, 7/10 and 6/10 (EC 132/2023, LC 214/2025), and ICMS ends in 2033 (IBS, package br_reform).
- DIFAL and FCP: interstate sale to a non-taxpayer — the destination state's internal rate minus the
  interstate rate, single base (LC 190/2022). A Simples company does not pay it on these sales (STF, ADI 5464).
- ICMS-ST: when the destination state has a row for the item's CEST in `icms_st` (MVA; adjusted MVA on
  interstate sales). A Simples company that is the substitute deducts the ICMS "as if" it were regular.
- IPI: industrial establishment, rate of the product (attribute) or of the TIPI table by NCM; from 2027 the rates
  are zero (LC 214/2025) — exceptions enter as new rules.
- PIS/COFINS: cumulative (lucro presumido) or non-cumulative (lucro real, with credits), base without the ICMS
  (STF, Tema 69); replaced by the CBS from 2027.
- Simples Nacional on goods: annexes I (commerce) and II (industry) of LC 123/2006; ICMS and IPI inside the DAS.
- Credits on purchases (regular regime, goods for stock): ICMS (a Simples supplier's credit only at the rate it
  informs), IPI (from an industrial supplier, for an industrial buyer) and PIS/COFINS (lucro real). Until the
  supplier's electronic invoice is read (spec 059) the credit is estimated by these rules.

CONFERIR COM O CONTADOR: internal rates of each state, FCP, MVA and TIPI change by state law and decree; the
values here are the general (modal) ones of 2025 and must be checked by the company's tax officer.
"""

from ana_lib.tax import package_br_services as services

NAME = "br_goods"
VERSION = "2026.12.1"
TITLE = "Mercadorias no Brasil: ICMS (próprio, ST, DIFAL, FCP), IPI, PIS/COFINS, Simples anexos I e II, créditos"
NOTICE = ("Pacote de exemplo do produto — conferir com o contador. Alíquotas internas e FCP são as gerais de 2025 de "
          "cada UF; MVA da substituição e TIPI entram pela importação de tabelas (Impostos → tabelas).")

ACCOUNTS = [
    {"code": "2.1.8", "description": "ICMS a recolher", "nature": "liability", "key": "icms_payable"},
    {"code": "2.1.9", "description": "IPI a recolher", "nature": "liability", "key": "ipi_payable"},
    {"code": "2.1.10", "description": "ICMS ST, diferencial de alíquota e FCP a recolher", "nature": "liability",
     "key": "icms_other_payable"},
    {"code": "2.1.11", "description": "PIS e COFINS a recolher", "nature": "liability", "key": "pis_cofins_payable"},
    {"code": "5.1.6", "description": "Créditos de tributos sobre compras", "nature": "expense",
     "cost_center_policy": "optional", "key": "purchase_tax_credits",
     "key_description": "Créditos de tributos sobre compras (redução do custo)"},
    {"code": "5.1.7", "description": "Tributos não recuperáveis sobre compras", "nature": "expense",
     "cost_center_policy": "optional", "key": "purchase_tax_cost"},
]

ATTRIBUTES = [
    {"entity": "company", "code": "regime", "value_type": "text", "source": "tax_regime",
     "description": "Regime tributário da empresa (com vigência quando muda)"},
    {"entity": "company", "code": "icms_taxpayer", "value_type": "text", "source": "icms_taxpayer",
     "description": "Contribuinte do ICMS (cadastro da empresa)"},
    {"entity": "company", "code": "ipi_taxpayer", "value_type": "boolean", "source": None,
     "description": "Estabelecimento industrial (contribuinte do IPI)"},
    {"entity": "company", "code": "simples_goods_annex", "value_type": "text", "source": None,
     "description": "Anexo do Simples das vendas de mercadoria: I (comércio) ou II (indústria); vazio = I"},
    {"entity": "party", "code": "regime", "value_type": "text", "source": "tax_regime",
     "description": "Regime tributário da pessoa"},
    {"entity": "party", "code": "icms_taxpayer", "value_type": "text", "source": "icms_taxpayer",
     "description": "Contribuinte do ICMS: taxpayer, exempt ou non_taxpayer (cadastro da pessoa)"},
    {"entity": "party", "code": "final_consumer", "value_type": "boolean", "source": "final_consumer",
     "description": "Consumidor final (cadastro da pessoa)"},
    {"entity": "party", "code": "ipi_taxpayer", "value_type": "boolean", "source": None,
     "description": "Fornecedor industrial: destaca IPI na nota"},
    {"entity": "party", "code": "icms_credit_rate", "value_type": "number", "source": None,
     "description": "Fornecedor do Simples: alíquota do crédito de ICMS informada na nota"},
    {"entity": "item", "code": "ncm", "value_type": "text", "source": None, "description": "NCM da mercadoria"},
    {"entity": "item", "code": "origin", "value_type": "text", "source": None,
     "description": "Origem da mercadoria (0 nacional; 1, 2, 3 e 8 importada ou com conteúdo importado acima de 40%)"},
    {"entity": "item", "code": "cest", "value_type": "text", "source": None,
     "description": "CEST: código da mercadoria sujeita à substituição tributária"},
    {"entity": "item", "code": "ipi_rate", "value_type": "number", "source": None,
     "description": "Alíquota do IPI do produto (TIPI), com vigência"},
    {"entity": "item", "code": "simples_annex", "value_type": "text", "source": None,
     "description": "Anexo do Simples da atividade: I, II, III, IV, V ou fator_r"},
    {"entity": "item", "code": "destination", "value_type": "text", "source": None,
     "description": "Destino da mercadoria comprada: stock (revenda ou industrialização) ou consumption (uso, consumo, ativo)"},
]

INDICATORS = services.INDICATORS

_UF = {  # state: (general internal rate of 2025, region for the interstate rate)
    "AC": "0.19", "AL": "0.19", "AM": "0.20", "AP": "0.18", "BA": "0.205", "CE": "0.20", "DF": "0.20", "ES": "0.17",
    "GO": "0.19", "MA": "0.23", "MG": "0.18", "MS": "0.17", "MT": "0.17", "PA": "0.19", "PB": "0.20", "PE": "0.205",
    "PI": "0.225", "PR": "0.195", "RJ": "0.20", "RN": "0.20", "RO": "0.195", "RR": "0.20", "RS": "0.17", "SC": "0.17",
    "SE": "0.19", "SP": "0.18", "TO": "0.20",
}
_SOUTH_SOUTHEAST = ("MG", "PR", "RJ", "RS", "SC", "SP")      # without ES: 7% from these to the other states
_FCP = {"RJ": "0.02"}                                          # general FCP on the DIFAL; other states: by item

# LC 123/2006, annexes I and II (from 2018): upper limit, nominal rate, deduction, ICMS share of the effective rate.
_I = [("180000", "0.04", "0", "0.34"), ("360000", "0.073", "5940", "0.34"), ("720000", "0.095", "13860", "0.335"),
      ("1800000", "0.107", "22500", "0.335"), ("3600000", "0.143", "87300", "0.335"), ("4800000", "0.19", "378000", "0")]
_II = [("180000", "0.045", "0", "0.32"), ("360000", "0.078", "5940", "0.32"), ("720000", "0.10", "13860", "0.32"),
       ("1800000", "0.112", "22500", "0.32"), ("3600000", "0.147", "85500", "0.32"), ("4800000", "0.30", "720000", "0")]

TABLES = (
    [{"table_name": "icms_internal", "key": uf, "valid_from": "2025-01-01", "value": rate,
      "data": {"region": "sse" if uf in _SOUTH_SOUTHEAST else "other", "note": "alíquota interna geral de 2025 — confira"}}
     for uf, rate in sorted(_UF.items())]
    + [{"table_name": "fcp_rate", "key": uf, "valid_from": "2025-01-01", "value": _FCP.get(uf, "0")} for uf in sorted(_UF)]
    # Transition of the reform: the ICMS rates fall from 2029 and the tax ends in 2033.
    + [{"table_name": "icms_phase", "key": "icms", "valid_from": f, "valid_to": t, "value": v}
       for f, t, v in (("2018-01-01", "2028-12-31", "1"), ("2029-01-01", "2029-12-31", "0.9"),
                       ("2030-01-01", "2030-12-31", "0.8"), ("2031-01-01", "2031-12-31", "0.7"),
                       ("2032-01-01", "2032-12-31", "0.6"))]
    + [{"table_name": "simples_bracket", "key": f"{annex}/{n}", "valid_from": "2018-01-01", "value": lim,
        "data": {"nominal": nom, "deduction": ded, "icms_share": icms}}
       for annex, rows in (("I", _I), ("II", _II)) for n, (lim, nom, ded, icms) in enumerate(rows, start=1)]
)

_SIMPLES_TAX = next(t for t in services.TAXES if t["code"] == "simples")
_CREDIT = {"credit": "tax_recoverable", "credit_offset": "purchase_tax_credits"}
TAXES = [
    _SIMPLES_TAX,
    {"code": "ipi", "name": "IPI", "sequence": 22, "scope": "item", "roles": {"payable": "ipi_payable", **_CREDIT}},
    {"code": "icms", "name": "ICMS", "sequence": 24, "scope": "item",
     "roles": {"expense": "tax_on_revenue", "payable": "icms_payable", **_CREDIT}},
    {"code": "icms_st", "name": "ICMS substituição tributária", "sequence": 26, "scope": "item",
     "roles": {"payable": "icms_other_payable"}},
    {"code": "icms_difal", "name": "ICMS diferencial de alíquota (UF de destino)", "sequence": 27, "scope": "item",
     "roles": {"expense": "tax_on_revenue", "payable": "icms_other_payable"}},
    {"code": "fcp", "name": "Fundo de combate à pobreza (UF de destino)", "sequence": 28, "scope": "item",
     "roles": {"expense": "tax_on_revenue", "payable": "icms_other_payable"}},
    {"code": "icms_difal_in", "name": "ICMS diferencial de alíquota na compra para uso e consumo", "sequence": 29,
     "scope": "item", "roles": {"expense": "purchase_tax_cost", "payable": "icms_other_payable"}},
    {"code": "pis", "name": "PIS", "sequence": 50, "scope": "item",
     "roles": {"expense": "tax_on_revenue", "payable": "pis_cofins_payable", **_CREDIT}},
    {"code": "cofins", "name": "COFINS", "sequence": 51, "scope": "item",
     "roles": {"expense": "tax_on_revenue", "payable": "pis_cofins_payable", **_CREDIT}},
]

_SALE = ["sale", "sale_return"]
_PURCHASE = ["purchase", "purchase_return"]
_ALL_SALES = ["sale", "sale_return", "service_sale", "service_sale_return"]
_REGULAR = ["presumed", "real", "simples_excess", "nonprofit"]

# Shared pieces of the formulas (state of destination, interstate rate, phase of the transition).
_DEST = ["dest", "recipient.uf if has('recipient.uf') else emitter.uf"]
_ORIG = ["orig", "recipient.uf if has('recipient.uf') else emitter.uf"]
_IMPORTED = ["imported", "has('item.origin') and item.origin in ('1', '2', '3', '8')"]
_PHASE = ["phase", "table('icms_phase', 'icms')"]
_HOME = ["applies", "has('emitter.uf')"]          # without the company's state there is no ICMS to calculate


def _inter(frm, to):
    return ["inter", f"0.04 if imported else (0.07 if table('icms_internal', {frm}, 'region') == 'sse' "
                     f"and table('icms_internal', {to}, 'region') != 'sse' else 0.12)"]


_GOODS_VALUE = "amount + freight + insurance + other_costs"
_FINAL = ["final", "recipient.final_consumer == True or recipient.icms_taxpayer != 'taxpayer'"]
_STOCK = ["stock", "item.destination != 'consumption'"]
def _ended(key, tax, name, criteria, valid_from, output="amount"):
    """The successor of a rule whose tax ends by law: nothing to calculate, and the watch knows it was decided."""
    return {"key": key, "tax": tax, "name": name, "valid_from": valid_from, "criteria": criteria,
            "formulas": [["applies", "False"], [output, "0"]]}


_ICMS_SALE_CRIT = {"doc.operation": _SALE, "emitter.regime": _REGULAR, "emitter.icms_taxpayer": "taxpayer"}
_DIFAL_CRIT = {"doc.operation": _SALE, "emitter.regime": _REGULAR, "emitter.icms_taxpayer": "taxpayer"}
_IPI_SALE_CRIT = {"doc.operation": _SALE, "emitter.regime": _REGULAR, "emitter.ipi_taxpayer": True}
_ST_CRIT = {"doc.operation": _SALE, "emitter.icms_taxpayer": "taxpayer", "recipient.icms_taxpayer": "taxpayer"}
_ICMS_BUY_CRIT = {"doc.operation": _PURCHASE, "emitter.regime": _REGULAR, "emitter.icms_taxpayer": "taxpayer"}
_IPI_BUY_CRIT = {"doc.operation": _PURCHASE, "emitter.regime": _REGULAR, "emitter.ipi_taxpayer": True}
_DIFAL_IN_CRIT = {"doc.operation": _PURCHASE, "emitter.icms_taxpayer": "taxpayer"}
_SIMPLES_CRIT = {"emitter.regime": "simples", "doc.operation": _SALE}


def _pis_cofins(code, label, cumulative, non_cumulative):
    sale = lambda regime: {"doc.operation": _ALL_SALES, "emitter.regime": regime}
    buy = {"doc.operation": _PURCHASE, "emitter.regime": "real"}
    out_formulas = lambda rate: [["base", "amount + freight + insurance + other_costs - tax('icms', 'amount')"],
                                 ["rate", rate], ["amount", "round(base * rate, 2)"]]
    return [
        {"key": f"{code}-cumulative", "tax": code, "valid_from": "2018-01-01", "valid_to": "2026-12-31",
         "name": f"{label} cumulativo (lucro presumido), base sem o ICMS", "criteria": sale("presumed"),
         "formulas": out_formulas(cumulative)},
        {"key": f"{code}-non-cumulative", "tax": code, "valid_from": "2018-01-01", "valid_to": "2026-12-31",
         "name": f"{label} não cumulativo (lucro real), base sem o ICMS", "criteria": sale("real"),
         "formulas": out_formulas(non_cumulative)},
        {"key": f"{code}-credit", "tax": code, "valid_from": "2018-01-01", "valid_to": "2026-12-31",
         "name": f"Crédito de {label} na compra para estoque (lucro real), base sem ICMS e IPI recuperáveis",
         "criteria": buy,
         "formulas": [_STOCK, ["applies", "stock"],
                      ["base", "amount - tax('icms', 'credit') - tax('ipi', 'credit')"], ["rate", non_cumulative],
                      ["credit", "round(base * rate, 2)"]]},
        _ended(f"{code}-cumulative-2027", code, f"{label} extinto a partir de 2027 (substituído pela CBS)",
               sale("presumed"), "2027-01-01"),
        _ended(f"{code}-non-cumulative-2027", code, f"{label} extinto a partir de 2027 (substituído pela CBS)",
               sale("real"), "2027-01-01"),
        _ended(f"{code}-credit-2027", code, f"Crédito de {label} extinto a partir de 2027 (crédito da CBS)", buy,
               "2027-01-01", "credit"),
    ]


RULES = [
    # ------------------------------------------------------------------ sales
    {"key": "simples-goods", "tax": "simples", "valid_from": "2018-01-01",
     "name": "Simples Nacional sobre mercadorias (anexos I e II) — alíquota efetiva da faixa, ICMS e IPI dentro do DAS",
     "criteria": _SIMPLES_CRIT,
     "formulas": [
         ["annex", "item.simples_annex if has('item.simples_annex') "
                   "else (emitter.simples_goods_annex if has('emitter.simples_goods_annex') else 'I')"],
         ["rbt", "indicator('rbt12')"],
         ["nominal", "bracket('simples_bracket', annex, rbt, 'nominal')"],
         ["deduction", "bracket('simples_bracket', annex, rbt, 'deduction')"],
         ["rate", "round((rbt * nominal - deduction) / rbt, 6) if rbt > 0 else nominal"],
         ["base", _GOODS_VALUE],
         ["amount", "round(base * rate, 2)"],
         ["csosn", "'102'"]]},
    {"key": "ipi-sale", "tax": "ipi", "valid_from": "2018-01-01", "valid_to": "2026-12-31",
     "name": "IPI do estabelecimento industrial — alíquota do produto ou da TIPI, cobrado além do preço",
     "criteria": _IPI_SALE_CRIT,
     "formulas": [
         ["rate", "item.ipi_rate if has('item.ipi_rate') else table('ipi_ncm', item.ncm)"],
         ["base", _GOODS_VALUE],
         ["charged", "round(base * rate, 2)"]]},
    _ended("ipi-sale-2027", "ipi", "IPI com alíquota zero a partir de 2027 (LC 214/2025; exceções entram como regra nova)",
           _IPI_SALE_CRIT, "2027-01-01", "charged"),
    {"key": "icms-sale", "tax": "icms", "valid_from": "2018-01-01", "valid_to": "2032-12-31",
     "name": "ICMS próprio — alíquota interna da UF ou interestadual (7%, 12%, 4% importado), na transição da reforma",
     "criteria": _ICMS_SALE_CRIT,
     "formulas": [
         _HOME, _DEST, ["inside", "dest == emitter.uf"], _IMPORTED, _PHASE, _inter("emitter.uf", "dest"), _FINAL,
         ["base", _GOODS_VALUE + " + (tax('ipi', 'charged') if final else 0)"],
         ["rate", "round((table('icms_internal', emitter.uf) if inside else inter) * phase, 4)"],
         ["amount", "round(base * rate, 2)"],
         ["cst", "'00'"],
         ["cfop", "(('5' if inside else '6') + (('107' if emitter.ipi_taxpayer == True else '108') "
                  "if not inside and recipient.icms_taxpayer != 'taxpayer' else ('101' if emitter.ipi_taxpayer == True else '102'))) "
                  "if doc.operation == 'sale' else (('1' if inside else '2') + ('201' if emitter.ipi_taxpayer == True else '202'))"]]},
    _ended("icms-sale-2033", "icms", "ICMS extinto a partir de 2033 (substituído pelo IBS)", _ICMS_SALE_CRIT, "2033-01-01"),
    {"key": "icms-difal-sale", "tax": "icms_difal", "valid_from": "2018-01-01", "valid_to": "2032-12-31",
     "name": "ICMS DIFAL da venda interestadual a não contribuinte — interna do destino menos interestadual, base única",
     "criteria": _DIFAL_CRIT,
     "formulas": [
         _DEST, ["applies", "has('emitter.uf') and dest != emitter.uf and recipient.icms_taxpayer != 'taxpayer'"],
         _IMPORTED, _PHASE, _inter("emitter.uf", "dest"),
         ["base", _GOODS_VALUE + " + tax('ipi', 'charged')"],
         ["rate", "round(max(table('icms_internal', dest) - inter, 0) * phase, 4)"],
         ["amount", "round(base * rate, 2)"]]},
    _ended("icms-difal-sale-2033", "icms_difal", "DIFAL extinto a partir de 2033 (substituído pelo IBS)", _DIFAL_CRIT,
           "2033-01-01"),
    {"key": "fcp-difal-sale", "tax": "fcp", "valid_from": "2018-01-01", "valid_to": "2032-12-31",
     "name": "FCP da UF de destino na venda interestadual a não contribuinte",
     "criteria": _DIFAL_CRIT,
     "formulas": [
         _DEST, ["applies", "has('emitter.uf') and dest != emitter.uf and recipient.icms_taxpayer != 'taxpayer' "
                            "and table('fcp_rate', dest) > 0"],
         _PHASE, ["rate", "round(table('fcp_rate', dest) * phase, 4)"],
         ["base", _GOODS_VALUE + " + tax('ipi', 'charged')"],
         ["amount", "round(base * rate, 2)"]]},
    _ended("fcp-difal-sale-2033", "fcp", "FCP do ICMS extinto a partir de 2033", _DIFAL_CRIT, "2033-01-01"),
    {"key": "icms-st-sale", "tax": "icms_st", "valid_from": "2018-01-01", "valid_to": "2032-12-31",
     "name": "ICMS ST cobrado do contribuinte quando a UF de destino tem substituição para o CEST (MVA ajustada na interestadual)",
     "criteria": _ST_CRIT,
     "formulas": [
         _DEST, ["key", "(dest + '/' + item.cest) if has('item.cest') and dest != None else '-'"],
         ["applies", "has('emitter.uf') and has_row('icms_st', key)"],
         ["inside", "dest == emitter.uf"], _IMPORTED, _PHASE, _inter("emitter.uf", "dest"),
         ["mva_original", "table('icms_st', key, 'mva')"],
         ["internal", "table('icms_internal', dest)"],
         ["own_rate", "(internal if inside else inter) * phase"],
         ["mva", "round((1 + mva_original) * (1 - inter) / (1 - internal) - 1, 4) "
                 "if not inside and inter < internal else mva_original"],
         ["own", "tax('icms', 'amount') if emitter.regime != 'simples' else round((" + _GOODS_VALUE + ") * own_rate, 2)"],
         ["base", "round((" + _GOODS_VALUE + " + tax('ipi', 'charged')) * (1 + mva), 2)"],
         ["rate", "round(internal * phase, 4)"],
         ["charged", "max(round(base * rate, 2) - own, 0)"]]},
    _ended("icms-st-sale-2033", "icms_st", "ICMS ST extinto a partir de 2033 (substituído pelo IBS)", _ST_CRIT, "2033-01-01", "charged"),
    # ------------------------------------------------------------------ purchases (credits and DIFAL)
    {"key": "ipi-credit", "tax": "ipi", "valid_from": "2018-01-01", "valid_to": "2026-12-31",
     "name": "Crédito do IPI destacado por fornecedor industrial, na compra para estoque do estabelecimento industrial",
     "criteria": _IPI_BUY_CRIT,
     "formulas": [
         _STOCK, ["applies", "stock and recipient.ipi_taxpayer == True"],
         ["rate", "item.ipi_rate if has('item.ipi_rate') else table('ipi_ncm', item.ncm)"],
         ["base", "round(amount / (1 + rate), 2)"],
         ["credit", "round(base * rate, 2)"]]},
    _ended("ipi-credit-2027", "ipi", "Crédito do IPI: alíquota zero a partir de 2027", _IPI_BUY_CRIT, "2027-01-01", "credit"),
    {"key": "icms-credit", "tax": "icms", "valid_from": "2018-01-01", "valid_to": "2032-12-31",
     "name": "Crédito do ICMS na compra para estoque — alíquota da operação, ou a informada pelo fornecedor do Simples",
     "criteria": _ICMS_BUY_CRIT,
     "formulas": [
         _ORIG, _STOCK, ["simples_supplier", "recipient.regime == 'simples'"],
         ["applies", "has('emitter.uf') and stock and (not simples_supplier or has('recipient.icms_credit_rate'))"],
         _IMPORTED, _PHASE, _inter("orig", "emitter.uf"),
         ["rate", "recipient.icms_credit_rate if simples_supplier "
                  "else round((table('icms_internal', emitter.uf) if orig == emitter.uf else inter) * phase, 4)"],
         ["base", "amount - tax('ipi', 'credit')"],
         ["credit", "round(base * rate, 2)"]]},
    _ended("icms-credit-2033", "icms", "Crédito do ICMS extinto a partir de 2033 (crédito do IBS)", _ICMS_BUY_CRIT, "2033-01-01", "credit"),
    {"key": "icms-difal-purchase", "tax": "icms_difal_in", "valid_from": "2018-01-01", "valid_to": "2032-12-31",
     "name": "ICMS DIFAL da compra interestadual para uso, consumo ou ativo — base dupla (LC 190/2022)",
     "criteria": _DIFAL_IN_CRIT,
     "formulas": [
         _ORIG, ["applies", "has('emitter.uf') and item.destination == 'consumption' and orig != emitter.uf"],
         _IMPORTED, _PHASE, _inter("orig", "emitter.uf"),
         ["value", "amount"],
         ["internal", "table('icms_internal', emitter.uf) * phase"],
         ["origin_rate", "inter * phase"],
         ["base", "round((value - value * origin_rate) / (1 - internal), 2)"],
         ["rate", "round(internal - origin_rate, 4)"],
         ["amount", "max(round(base * internal - value * origin_rate, 2), 0)"]]},
    _ended("icms-difal-purchase-2033", "icms_difal_in", "DIFAL na compra extinto a partir de 2033", _DIFAL_IN_CRIT,
           "2033-01-01"),
] + _pis_cofins("pis", "PIS", "0.0065", "0.0165") + _pis_cofins("cofins", "COFINS", "0.03", "0.076")

_SP = {"uf": "SP", "icms_taxpayer": "taxpayer"}
_CASE_DAY = "2026-11-19"


def _case(key, name, document, expected):
    return {"key": key, "name": name, "document": {"date": _CASE_DAY, **document}, "expected": expected}


CASES = [
    _case("goods-internal-presumed", "Venda interna em SP (lucro presumido) a contribuinte: ICMS 18%, PIS/COFINS sem o ICMS",
          {"operation": "sale", "emitter": {**_SP, "regime": "presumed"},
           "recipient": {"uf": "SP", "icms_taxpayer": "taxpayer", "person_kind": "company"},
           "items": [{"description": "Placa de controle", "amount": "1000.00", "attributes": {"ncm": "85371090"}}]},
          {"taxes": {"icms": {"amount": "180.00"}, "pis": {"amount": "5.33"}, "cofins": {"amount": "24.60"}},
           "totals": {"charged": "0.00"}}),
    _case("goods-interstate-taxpayer", "Venda de SP para contribuinte da BA: ICMS interestadual 7%, sem DIFAL",
          {"operation": "sale", "emitter": {**_SP, "regime": "presumed"},
           "recipient": {"uf": "BA", "icms_taxpayer": "taxpayer", "person_kind": "company"},
           "items": [{"description": "Placa de controle", "amount": "1000.00"}]},
          {"taxes": {"icms": {"amount": "70.00", "rate": "0.07"}}, "totals": {"charged": "0.00"}}),
    _case("goods-difal-fcp", "Venda de SP para consumidor do RJ não contribuinte: ICMS 12%, DIFAL 8% e FCP 2% (CA-049-06)",
          {"operation": "sale", "emitter": {**_SP, "regime": "presumed"},
           "recipient": {"uf": "RJ", "icms_taxpayer": "non_taxpayer", "person_kind": "individual"},
           "items": [{"description": "Placa de controle", "amount": "1000.00"}]},
          {"taxes": {"icms": {"amount": "120.00"}, "icms_difal": {"amount": "80.00"}, "fcp": {"amount": "20.00"}}}),
    _case("goods-imported", "Venda de mercadoria importada de SP para contribuinte de MG: ICMS 4%",
          {"operation": "sale", "emitter": {**_SP, "regime": "presumed"},
           "recipient": {"uf": "MG", "icms_taxpayer": "taxpayer", "person_kind": "company"},
           "items": [{"description": "Módulo importado", "amount": "1000.00", "attributes": {"origin": "1"}}]},
          {"taxes": {"icms": {"amount": "40.00"}}}),
    _case("goods-ipi-final-consumer", "Indústria do lucro real vende em SP a consumidor final: IPI 10% além do preço e na base do ICMS",
          {"operation": "sale", "emitter": {**_SP, "regime": "real", "ipi_taxpayer": True},
           "recipient": {"uf": "SP", "person_kind": "individual"},
           "items": [{"description": "Controlador", "amount": "1000.00", "attributes": {"ipi_rate": "0.10"}}]},
          {"taxes": {"ipi": {"charged": "100.00"}, "icms": {"amount": "198.00"}, "pis": {"amount": "13.23"},
                     "cofins": {"amount": "60.95"}}, "totals": {"charged": "100.00"}}),
    _case("goods-simples-annex-i", "Venda de mercadoria por empresa do Simples (anexo I, 2ª faixa): sem ICMS à parte",
          {"operation": "sale", "emitter": {**_SP, "regime": "simples"},
           "recipient": {"uf": "SP", "icms_taxpayer": "taxpayer", "person_kind": "company"},
           "items": [{"description": "Kit de desenvolvimento", "amount": "1000.00"}],
           "indicators": {"rbt12": "300000", "payroll12": "0", "fator_r": "0"}},
          {"taxes": {"simples": {"amount": "53.20"}}, "totals": {"charged": "0.00"}}),
    _case("goods-purchase-credits", "Compra para estoque (lucro real, indústria) de fornecedor industrial de SP: créditos de IPI, ICMS, PIS e COFINS",
          {"operation": "purchase", "emitter": {**_SP, "regime": "real", "ipi_taxpayer": True},
           "recipient": {"uf": "SP", "regime": "real", "ipi_taxpayer": True, "person_kind": "company"},
           "items": [{"description": "Componentes", "amount": "1100.00",
                      "attributes": {"ipi_rate": "0.10", "destination": "stock"}}]},
          {"taxes": {"ipi": {"credit": "100.00"}, "icms": {"credit": "180.00"}, "pis": {"credit": "13.53"},
                     "cofins": {"credit": "62.32"}}, "totals": {"credit": "355.85"}}),
    _case("goods-purchase-consumption-difal", "Compra do PR para uso e consumo (lucro presumido em SP): DIFAL com base dupla, sem crédito",
          {"operation": "purchase", "emitter": {**_SP, "regime": "presumed"},
           "recipient": {"uf": "PR", "regime": "real", "person_kind": "company"},
           "items": [{"description": "Ferramentas", "amount": "1000.00", "attributes": {"destination": "consumption"}}]},
          {"taxes": {"icms_difal_in": {"amount": "73.17"}}, "totals": {"credit": "0.00"}}),
    _case("goods-2027-no-pis-cofins-ipi", "Venda em 2027 (lucro real, indústria): ICMS segue; IPI zero, PIS e COFINS extintos",
          {"operation": "sale", "date": "2027-02-01", "emitter": {**_SP, "regime": "real", "ipi_taxpayer": True},
           "recipient": {"uf": "SP", "icms_taxpayer": "taxpayer", "person_kind": "company"},
           "items": [{"description": "Controlador", "amount": "1000.00", "attributes": {"ipi_rate": "0.10"}}]},
          {"taxes": {"icms": {"amount": "180.00"}}, "totals": {"amount": "180.00"}}),
]
