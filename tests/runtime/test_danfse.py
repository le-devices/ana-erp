# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Spec 059 (D7, RF-059-07; etapa 5) without a database: the DANFSE is read from the authorized NFS-e — the DPS the
layout package assembled, inside the note the government returned — and drawn with the QR Code of the consultation.

Run: python3 -m unittest tests/runtime/test_danfse.py
"""

import os
import sys
import types
import unittest
import zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_nfse_dps import facts, nfse, layout  # noqa: E402,F401  (the DPS of the layout package)
from test_tax import _load  # noqa: E402

# The libraries find `ana` among their globals (the sandbox puts it there); this stub goes only into the module that
# needs it — never into sys.modules, where it would leak into the other tests of the same run (L-094).
ana = types.ModuleType("ana")


class _Error(Exception):
    def __init__(self, code, message=""):
        super().__init__(f"{code}: {message}")
        self.code, self.message = code, message


ana.Error = _Error
for lib in ("util.format", "util.qr", "util.pdf"):
    _load(lib)
danfse = _load("fiscal.danfse")
danfse.ana = ana
KEY = "35503082211222333000181000000000000012612000000011"


def authorized(**over):
    """The NFS-e as the national API (and the simulator) returns it: the signed DPS, with its own declaration, inside."""
    xml, problems = nfse.render(facts(**over))
    assert not problems, problems
    return (f'<NFSe xmlns="{layout.NAMESPACE}" versao="1.01"><infNFSe Id="NFS{KEY}"><nNFSe>12</nNFSe>'
            f'<dhProc>2026-12-22T10:01:02-03:00</dhProc>{xml}</infNFSe></NFSe>').encode()


class TestDanfse(unittest.TestCase):
    def test_reads_the_note_not_the_registry(self):
        n = danfse.parse(authorized(**{"taker.email": "fin@cliente.test"}))
        f = n["fields"]
        self.assertEqual(n["key"], KEY)
        self.assertEqual((f["nNFSe"], f["DPS/infDPS/toma/xNome"], f["DPS/infDPS/toma/email"]),
                         ("12", "Cliente & Filhos — ç", "fin@cliente.test"))
        self.assertEqual(danfse.value(f, ["DPS/infDPS/valores/vServPrest/vServ"], "money"), "R$ 2.000,00")
        self.assertEqual(danfse.value(f, ["DPS/infDPS/toma/CNPJ", "DPS/infDPS/toma/CPF"], "document"), "45.723.174/0001-10")
        self.assertEqual(danfse.value(f, ["DPS/infDPS/dCompet"], "date"), "22/12/2026")
        self.assertEqual(danfse.value(f, ["DPS/infDPS/serie", "DPS/infDPS/nDPS"], "join"), "1 / 57")
        self.assertEqual(danfse.value(f, ["DPS/infDPS/prest/regTrib/opSimpNac"],
                                      {"1": "não optante", "2": "MEI", "3": "ME/EPP"}), "não optante")
        self.assertIsNone(danfse.value(f, ["DPS/infDPS/toma/IM"]))

    def test_every_path_of_the_layout_exists_in_the_dps_template(self):
        """P21: the DANFSE reads only elements the DPS of the same package can carry (a typo would show nothing)."""
        paths = set()

        def walk(el, path):
            where = f"{path}/{el['tag']}" if path else el["tag"]
            if "children" in el:
                for c in el["children"]:
                    walk(c, where)
            else:
                paths.add(where)
        walk(layout.TEMPLATE, "")
        used = [p for item in layout.DANFSE["header"] for p in item[1]]
        used += [p for _, rows in layout.DANFSE["blocks"] for r in rows for p in r[1]]
        for p in used:
            if p.startswith("DPS/"):
                self.assertIn(p, paths, p)
            else:
                self.assertIn(p, ("nNFSe", "dhProc"), p)

    def test_refuses_doctype_and_entities(self):
        bomb = b'<?xml version="1.0"?><!DOCTYPE a [<!ENTITY x "xx">]><NFSe><infNFSe Id="NFS1">&x;</infNFSe></NFSe>'
        with self.assertRaises(ana.Error) as e:
            danfse.parse(bomb)
        self.assertEqual(e.exception.code, "FISCAL_XML")
        with self.assertRaises(ana.Error):
            danfse.parse(b"<NFSe><outra/></NFSe>")
        with self.assertRaises(ana.Error):
            danfse.parse(b"<NFSe><infNFSe")

    def test_the_pdf_shows_the_note_and_the_homologation_warning(self):
        pdf = danfse.render(danfse.parse(authorized()), {"legal_name": "LE Teste Ltda", "tax_id": "11.222.333/0001-81"})
        self.assertTrue(pdf.startswith(b"%PDF-1.4"))
        body = zlib.decompress(pdf) if pdf[:2] == b"x\x9c" else pdf
        for text in ("DANFSe", "SEM VALOR FISCAL", "Cliente & Filhos", "R$ 2.000,00", "45.723.174/0001-10", KEY[:4] + " " + KEY[4:8]):
            self.assertIn(text.encode("cp1252"), body, text)
        self.assertIn(b" re", body)                                           # the QR Code's modules

    def test_production_has_no_warning_and_long_descriptions_wrap(self):
        long = "Desenvolvimento de firmware " * 40
        pdf = danfse.render(danfse.parse(authorized(environment="1", **{"service.description": long})), {"legal_name": "X"})
        self.assertNotIn(b"SEM VALOR FISCAL", pdf)
        lines = danfse.wrap(long, 495, 9)
        self.assertGreater(len(lines), 5)
        self.assertTrue(all(len(x) <= int(495 / 4.5) for x in lines))
        self.assertEqual(" ".join(lines).split(), long.split())

    def test_qr_points_to_the_public_consultation_by_the_key(self):
        self.assertTrue(danfse.qr_text(KEY).endswith(KEY))
        self.assertTrue(danfse.qr_text(KEY).startswith("https://"))
        self.assertEqual(danfse.file_names({"number": 12, "series": 3}), ("NFS-e 12 série 3.pdf", "NFS-e 12 série 3.xml"))


if __name__ == "__main__":
    unittest.main()
