# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Spec 059 fase 1, etapa 3 (T-059-02, T-059-04) without a database: the DPS is the layout package filled with the
invoice's facts — element order, formats, limits, the taxes by their layout code and the pendências in business terms.

Run: python3 -m unittest tests/runtime/test_nfse_dps.py
"""

import ast
import datetime
import os
import re
import sys
import unittest
import xml.etree.ElementTree as ET
from decimal import Decimal

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_tax import _load, PROGRAMS  # noqa: E402  (loads the libraries straight from priv/programs)

_load("util.format")
layout = _load("fiscal.nfse_layout")
nfse = _load("fiscal.nfse")
from runtime_errors import ana_for, Error  # noqa: E402  (the runtime's own error classes, only in this module: L-094)
ana_for(nfse)
D = Decimal
NS = "{http://www.sped.fazenda.gov.br/nfse}"
CNPJ, TAKER = "11222333000181", "45723174000110"


def facts(**over):
    f = {"environment": "2", "issued_at": "2026-12-22T10:00:00-03:00", "app": "ANA", "series.number": 1,
         "series.municipality": "3550308", "number": 57, "competence": datetime.date(2026, 12, 22),
         "issuer.document": CNPJ, "issuer.cnpj": CNPJ, "issuer.municipal_registration": "1234567",
         "issuer.simples_option": "1", "taker.document": TAKER, "taker.cnpj": TAKER, "taker.name": "Cliente & Filhos — ç",
         "service.location": "3550308", "service.national_code": "010101", "service.description": "Horas — firmware",
         "amount.services": D("2000.00")}
    f["id"] = nfse.dps_id("3550308", CNPJ, 1, 57)
    f.update(over)
    return f


def tree(xml):
    return ET.fromstring(xml.split("?>", 1)[1])


class TestDpsId(unittest.TestCase):
    def test_45_positions_municipality_kind_document_series_number(self):
        i = nfse.dps_id("3550308", CNPJ, 1, 57)
        self.assertEqual(len(i), 45)
        self.assertEqual(i, "DPS3550308" + "2" + CNPJ + "00001" + "000000000000057")
        self.assertEqual(nfse.dps_id("3550308", "52998224725", 2, 3)[10:25], "1" + "00052998224725")

    def test_origin_key_completes_a_bare_number(self):
        self.assertEqual(nfse.origin_key("field_invoice", "12"), "OS-12")
        self.assertEqual(nfse.origin_key("sales_invoice", "ord-7"), "ORD-7")
        self.assertEqual(nfse.origin_key("project_invoice", "INV-9"), "9")

    def test_issue_181_a_wrong_origin_or_key_is_the_persons_parameter(self):
        """Issue #181 (L-108): the screen and the API learn which field is wrong, never a generic error."""
        for kind, key, field in (("nota", "1", "origin"), ("project_invoice", "abc", "key"), ("field_invoice", "", "key")):
            with self.assertRaises(Error) as e:
                nfse.origin_key(kind, key)
            self.assertEqual((e.exception.code, e.exception.data), ("INVALID_PARAMETER", {"field": field}), kind)


class TestRender(unittest.TestCase):
    def test_complete_facts_give_a_valid_dps_in_the_layout_order(self):
        xml, problems = nfse.render(facts())
        self.assertEqual(problems, [])
        root = tree(xml)
        self.assertEqual((root.tag, root.get("versao")), (NS + "DPS", layout.ROOT_VERSION))
        inf = root.find(NS + "infDPS")
        self.assertEqual(inf.get("Id"), facts()["id"])
        self.assertEqual([c.tag[len(NS):] for c in inf][:8],
                         ["tpAmb", "dhEmi", "verAplic", "serie", "nDPS", "dCompet", "tpEmit", "cLocEmi"])
        self.assertEqual(inf.findtext(f"{NS}toma/{NS}xNome"), "Cliente & Filhos — ç")      # escaped and read back
        self.assertEqual(inf.findtext(f"{NS}valores/{NS}vServPrest/{NS}vServ"), "2000.00")
        self.assertEqual(inf.findtext(f"{NS}dCompet"), "2026-12-22")
        # Without ISS withheld: not withheld; without the Simples' rate: the total of taxes is not informed.
        self.assertEqual(inf.findtext(f"{NS}valores/{NS}trib/{NS}tribMun/{NS}tpRetISSQN"), "1")
        self.assertEqual(inf.findtext(f"{NS}valores/{NS}trib/{NS}totTrib/{NS}indTotTrib"), "0")
        self.assertIsNone(inf.find(f"{NS}valores/{NS}trib/{NS}tribFed"))          # nothing federal withheld: no group
        self.assertIsNone(inf.find(f"{NS}prest/{NS}CPF"))

    def test_taxes_by_layout_code_reach_their_elements(self):
        result = {"taxes": [{"tax": "t_iss", "amount": "100.00", "withheld": "100.00", "rate": "0.05"},
                            {"tax": "t_ir", "withheld": "30.00", "rate": "0.015"},
                            {"tax": "t_pis", "withheld": "13.00", "rate": "0.0065"},
                            {"tax": "nao_mapeado", "amount": "7.00"}]}
        t = nfse.taxes_of(result, {"t_iss": "iss", "t_ir": "irrf", "t_pis": "pis"})
        self.assertEqual((t["tax.iss.withheld"], t["tax.iss.is_withheld"], t["tax.irrf.withheld"]), (D("100.00"), True, D("30.00")))
        self.assertFalse(any("nao_mapeado" in k for k in t))
        xml, problems = nfse.render(facts(**t))
        self.assertEqual(problems, [])
        inf = tree(xml).find(NS + "infDPS")
        trib = f"{NS}valores/{NS}trib/"
        self.assertEqual(inf.findtext(trib + f"{NS}tribMun/{NS}pAliq"), "5.00")
        self.assertEqual(inf.findtext(trib + f"{NS}tribMun/{NS}tpRetISSQN"), "2")
        self.assertEqual(inf.findtext(trib + f"{NS}tribFed/{NS}vRetIRRF"), "30.00")
        self.assertEqual(inf.findtext(trib + f"{NS}tribFed/{NS}piscofins/{NS}vPis"), "13.00")
        self.assertIsNone(inf.find(trib + f"{NS}tribFed/{NS}piscofins/{NS}vCofins"))

    def test_two_taxes_with_the_same_layout_code_add_up(self):
        t = nfse.taxes_of({"taxes": [{"tax": "a", "withheld": "10.00"}, {"tax": "b", "withheld": "5.50"}]},
                          {"a": "iss", "b": "iss"})
        self.assertEqual(t["tax.iss.withheld"], D("15.50"))

    def test_simples_rate_replaces_the_not_informed_total(self):
        xml, _ = nfse.render(facts(**{"tax.simples.rate": D("0.06"), "issuer.simples_option": "3",
                                      "issuer.simples_regime": "1"}))
        inf = tree(xml).find(NS + "infDPS")
        self.assertEqual(inf.findtext(f"{NS}valores/{NS}trib/{NS}totTrib/{NS}pTotTribSN"), "6.00")
        self.assertIsNone(inf.find(f"{NS}valores/{NS}trib/{NS}totTrib/{NS}indTotTrib"))
        self.assertEqual(inf.findtext(f"{NS}prest/{NS}regTrib/{NS}regApTribSN"), "1")

    def test_missing_long_and_malformed_facts_are_problems(self):
        _, problems = nfse.render(facts(**{"issuer.municipal_registration": None, "service.national_code": "01.01",
                                           "taker.name": "x" * 301}))
        got = {(p["fact"], p["problem"]) for p in problems}
        self.assertEqual(got, {("issuer.municipal_registration", "missing"), ("service.national_code", "format"),
                               ("taker.name", "long")})


class TestPendencias(unittest.TestCase):
    def test_each_pendencia_says_what_and_where_to_fix(self):
        f = facts(**{"taker.document": None, "taker.cnpj": None, "service.national_code": None})
        _, problems = nfse.render(f)
        p = {x["fact"]: x for x in nfse.pending_of(f, problems)}
        self.assertEqual(set(p), {"taker.document", "service.national_code"})
        self.assertEqual(p["taker.document"]["fix"], "party")
        self.assertEqual(p["service.national_code"]["fix"], "attribute")
        self.assertIn("CNPJ ou CPF do tomador: falta", p["taker.document"]["text"])

    def test_every_required_fact_has_a_label_and_a_place_to_fix(self):
        slots, stack = set(), [layout.TEMPLATE]
        while stack:
            el = stack.pop()
            if el.get("required") and el.get("slot") and "default" not in el:
                slots.add(el["slot"])
            stack.extend(el.get("children") or [])
        computed = {"environment", "issued_at", "app", "series.number", "number", "competence", "issuer.simples_option"}
        for s in (slots - computed) | set(layout.REQUIRED):
            self.assertIn(s, layout.FACTS, f"fato obrigatório sem rótulo e sem lugar de correção: {s}")
            self.assertIn(layout.FACTS[s]["fix"], ("party", "company", "attribute", "series", "tax", "none"))


class TestLayoutIsData(unittest.TestCase):
    def test_the_assembler_names_no_tax_and_no_xml_element(self):
        """P21: which tax goes where, and every element name, live in the layout package — never in the program."""
        with open(os.path.join(PROGRAMS, "fiscal.nfse.py"), encoding="utf-8") as fh:
            src = fh.read()
        strings = [n.value for n in ast.walk(ast.parse(src)) if isinstance(n, ast.Constant) and isinstance(n.value, str)]
        tags = set()
        stack = [layout.TEMPLATE]
        while stack:
            el = stack.pop()
            tags.add(el["tag"])
            stack.extend(el.get("children") or [])
        for s in strings:
            for t in tags:
                self.assertIsNone(re.search(rf"<{t}\b", s), f"elemento {t} escrito no montador")
            self.assertNotRegex(s, r"^tax\.(iss|irrf|pis|cofins|csll|inss|simples)\.", f"tributo nomeado no montador: {s}")



class TestRulesBehindEachTax(unittest.TestCase):
    def test_the_engine_explanation_by_layout_code_once_each(self):
        result = {"explanation": [{"tax": "ISS_SP", "rule": "ISS — engenharia em SP"},
                                  {"tax": "ISS_SP", "rule": "ISS — engenharia em SP"},
                                  {"tax": "IRRF", "rule": "IRRF serviços profissionais"},
                                  {"tax": "ICMS", "rule": "sem código no leiaute da NFS-e"}]}
        self.assertEqual(nfse.rules_of(result, {"ISS_SP": "iss", "IRRF": "irrf"}),
                         {"iss": ["ISS — engenharia em SP"], "irrf": ["IRRF serviços profissionais"]})
        self.assertEqual(nfse.rules_of(None, {"ISS_SP": "iss"}), {})


if __name__ == "__main__":
    unittest.main()
