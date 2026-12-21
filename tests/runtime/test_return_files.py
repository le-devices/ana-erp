# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Spec 080 fase 2, etapa 1 (T-080-08): the reading of the bank's return file of boletos (CNAB 240, segments T and U),
with no core — the file is built here at FEBRABAN's positions."""
import datetime
import os
import sys
import types
import unittest
from decimal import Decimal

HERE = os.path.dirname(os.path.abspath(__file__))
PROGRAMS = os.path.join(HERE, "..", "..", "priv", "programs")


class _Error(Exception):
    def __init__(self, code, message=""):
        super().__init__(message)
        self.code = code


def _load():
    ana = types.ModuleType("ana")
    ana.Error = _Error
    saved = sys.modules.get("ana")
    sys.modules["ana"] = ana
    try:
        m = types.ModuleType("return_files")
        with open(os.path.join(PROGRAMS, "finance.return_files.py"), encoding="utf-8") as f:
            src = f.read()
        exec(compile(src, "finance.return_files", "exec"), m.__dict__)
        return m
    finally:
        if saved is None:
            del sys.modules["ana"]
        else:
            sys.modules["ana"] = saved


RF = _load()


def put(line, start, text):
    """Writes `text` at 1-based `start` of a 240-position record."""
    return line[:start - 1] + text + line[start - 1 + len(text):]


def money(v, width=15):
    return str(int(Decimal(v) * 100)).rjust(width, "0")


def record(kind, segment=" "):
    line = "341" + "0001" + kind + " " * 232
    return put(line, 14, segment) if kind == "3" else line


def boleto(code, our, ref, doc_kind, doc, name, face, fee, paid, net, interest="0", paid_on="18122026", credit="21122026"):
    t = record("3", "T")
    t = put(t, 16, code)
    t = put(t, 38, our.rjust(20, "0"))
    t = put(t, 59, ref.ljust(15))
    t = put(t, 74, "15122026")
    t = put(t, 82, money(face))
    t = put(t, 133, doc_kind)
    t = put(t, 134, doc.rjust(15, "0"))
    t = put(t, 149, name.ljust(40))
    t = put(t, 199, money(fee))
    u = record("3", "U")
    u = put(u, 16, code)
    u = put(u, 18, money(interest))
    u = put(u, 78, money(paid))
    u = put(u, 93, money(net))
    u = put(u, 138, paid_on)
    u = put(u, 146, credit)
    return [t, u]


def build(*boletos):
    lines = [record("0"), record("1")]
    for b in boletos:
        lines += b
    lines += [record("5"), record("9")]
    assert all(len(x) == 240 for x in lines)
    return "\r\n".join(lines) + "\r\n"


class TestCollectionReturn(unittest.TestCase):
    def test_paid_boletos_with_fee_net_payer_and_dates(self):
        content = build(boleto("06", "123", "NF-1001", "2", "12345678000195", "Cliente Exemplo Ltda", "100.00", "2.50",
                               "100.00", "97.50"),
                        boleto("17", "124", "NF-1002", "1", "12345678909", "Pessoa Exemplo", "200.00", "2.50", "204.00",
                               "201.50", interest="4.00"))
        pays, others = RF.parse_cnab240_collection(content)
        self.assertEqual(others, {})
        self.assertEqual([p["our_number"] for p in pays], ["123", "124"])
        a, b = pays
        self.assertEqual((a["reference"], a["payer_document"], a["payer_name"]), ("NF-1001", "12345678000195", "Cliente Exemplo Ltda"))
        self.assertEqual((a["amount"], a["fee"], a["net"]), (Decimal("100.00"), Decimal("2.50"), Decimal("97.50")))
        self.assertEqual((a["paid_on"], a["credit_date"]), (datetime.date(2026, 12, 18), datetime.date(2026, 12, 21)))
        self.assertEqual(b["payer_document"], "12345678909")                  # CPF: 11 digits, the zeros of the field gone
        self.assertEqual((b["amount"], b["interest"], b["face_value"]), (Decimal("204.00"), Decimal("4.00"), Decimal("200.00")))

    def test_only_payments_are_money_the_rest_is_counted(self):
        content = build(boleto("02", "200", "NF-2", "2", "12345678000195", "X", "10.00", "0", "0", "0"),
                        boleto("09", "201", "NF-3", "2", "12345678000195", "X", "10.00", "0", "0", "0"),
                        boleto("06", "202", "NF-4", "2", "12345678000195", "X", "10.00", "0", "10.00", "10.00"))
        pays, others = RF.parse_cnab240_collection(content)
        self.assertEqual([p["our_number"] for p in pays], ["202"])
        self.assertEqual(others, {"entrada confirmada": 1, "baixa": 1})

    def test_net_missing_is_paid_less_fee_and_credit_date_missing_is_the_payment(self):
        content = build(boleto("06", "300", "NF-5", "2", "12345678000195", "X", "50.00", "1.20", "50.00", "0", credit="00000000"))
        p = RF.parse_cnab240_collection(content)[0][0]
        self.assertEqual(p["net"], Decimal("48.80"))
        self.assertEqual(p["credit_date"], p["paid_on"])

    def test_told_apart_from_a_statement_and_bad_files_refused(self):
        content = build(boleto("06", "1", "A", "2", "1", "X", "1.00", "0", "1.00", "1.00"))
        self.assertTrue(RF.is_collection_return(content))
        statement = "\r\n".join([record("0"), record("1"), record("3", "E"), record("5"), record("9")])
        self.assertFalse(RF.is_collection_return(statement))
        with self.assertRaises(_Error) as e:
            RF.parse_cnab240_collection(content.replace(" " * 10 + "\r\n", "\r\n", 1))
        self.assertEqual(e.exception.code, "INVALID_FILE")
        broken = build(boleto("06", "9", "A", "2", "1", "X", "1.00", "0", "0", "0"))   # paid nothing
        with self.assertRaises(_Error):
            RF.parse_cnab240_collection(broken)


def card_csv(rows, header="NSU;Autorização;Data da venda;Parcela;Valor bruto;Taxa;Valor líquido;Data prevista;Pedido;Status;Bandeira"):
    """The acquirer's export with the default layout's columns."""
    return "\n".join([header] + [";".join(r) for r in rows]) + "\n"


class TestCardFile(unittest.TestCase):
    """Etapa 2 (T-080-08b): the acquirer's file of card sales, read by the layout saved with the acquirer."""

    def test_installments_of_one_sale_are_one_sale_with_one_credit_each(self):
        content = card_csv([
            ["000123", "A1B2", "21/12/2026 14:03", "1/3", "100,00", "3,00", "97,00", "20/01/2027", "ORD-7", "Aprovada", "Visa"],
            ["000123", "A1B2", "21/12/2026 14:03", "2/3", "100,00", "3,00", "97,00", "19/02/2027", "ORD-7", "Aprovada", "Visa"],
            ["000123", "A1B2", "21/12/2026 14:03", "3/3", "100,00", "3,00", "97,00", "21/03/2027", "ORD-7", "Aprovada", "Visa"],
            ["000124", "C3D4", "21/12/2026", "1", "1.050,00", "", "1.018,50", "22/12/2026", "", "Aprovada", "Master"],
            ["000125", "E5F6", "21/12/2026", "1", "40,00", "1,20", "38,80", "22/12/2026", "", "Cancelada", "Elo"]])
        sales, others = RF.parse_card_csv(content, None)
        self.assertEqual(others, {"Cancelada": 1})
        a, b = sorted(sales, key=lambda x: x["sale_id"])
        self.assertEqual((a["sale_id"], a["auth_code"], a["reference"], a["sold_on"]), ("123", "A1B2", "ORD-7", datetime.date(2026, 12, 21)))
        self.assertEqual((a["gross"], a["fee"], a["net"], a["credit_date"]), (Decimal("300"), Decimal("9"), Decimal("291"),
                                                                             datetime.date(2027, 1, 20)))
        self.assertEqual([(c["installment"], c["net"]) for c in a["credits"]], [(1, Decimal("97")), (2, Decimal("97")), (3, Decimal("97"))])
        # No fee column filled: the fee is gross minus net; thousands separator read.
        self.assertEqual((b["gross"], b["fee"], b["net"], b["reference"]), (Decimal("1050"), Decimal("31.50"), Decimal("1018.50"), None))

    def test_an_acquirers_own_header_and_positions(self):
        layout = {"delimiter": ",", "decimal": ".", "date_format": "%Y-%m-%d",
                  "columns": {"sale_id": "Codigo da Venda", "sold_on": 0, "gross": "Bruto", "net": "Liquido",
                              "credit_date": "Pagamento", "fee": "MDR", "reference": "Pedido Loja"}}
        content = "Data,Codigo da Venda,Bruto,MDR,Liquido,Pagamento,Pedido Loja\n2026-12-21,X9,50.00,1.50,48.50,2026-12-22,ORD-9\n"
        self.assertTrue(RF.is_card_file(content, RF.card_layout(layout)))
        self.assertFalse(RF.is_card_file(content, RF.card_layout(None)))
        sales, _ = RF.parse_card_csv(content, layout)
        self.assertEqual([(x["sale_id"], x["net"], x["reference"], x["sold_on"]) for x in sales],
                         [("X9", Decimal("48.50"), "ORD-9", datetime.date(2026, 12, 21))])

    def test_a_statement_csv_is_not_a_card_file_and_a_broken_line_says_where(self):
        self.assertFalse(RF.is_card_file("data;histórico;valor\n21/12/2026;PIX;10,00\n", RF.card_layout(None)))
        with self.assertRaises(_Error) as e:
            RF.parse_card_csv(card_csv([["1", "", "21/12/2026", "1", "10,00", "1,00", "8,00", "22/12/2026", "", "", ""]]), None)
        self.assertIn("linha 2", str(e.exception))
        with self.assertRaises(_Error) as e:
            RF.parse_card_csv(card_csv([["1", "", "21/12/2026", "1", "10,00", "1,00", "9,00", "22/12/2026", "", "", ""]] * 2), None)
        self.assertIn("duas vezes", str(e.exception))
        with self.assertRaises(_Error) as e:
            RF.parse_card_csv("Venda;Valor\n1;2\n", None)
        self.assertEqual(e.exception.code, "INVALID_FILE")

    def test_the_acquirers_form_lists_every_field_of_the_layout(self):
        import ast
        with open(os.path.join(PROGRAMS, "finance.save_card_acquirer.py"), encoding="utf-8") as f:
            tree = ast.parse(f.read())
        params = next(ast.literal_eval(n.value) for n in tree.body
                      if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", None) == "PARAMS")
        listed = params["layout"]["help"].split("Campos: ")[1]
        self.assertEqual([x.strip() for x in listed.split(",")], list(RF.CARD_FIELDS))


class TestMovementRulesInOnePlace(unittest.TestCase):
    """L-079: a statement line consumed as a movement (gateway payout, own transfer, bank's credit of boletos) is not a
    customer's receipt. The rule names live in finance.receipt_rules.MOVEMENT_RULES (what the statement records) and in
    the trigger finance.receipt_follow_line (what it drops when the line is matched): both lists are the same."""

    def test_l_079_the_trigger_and_the_library_name_the_same_movements(self):
        import ast
        import glob
        import re
        with open(os.path.join(PROGRAMS, "finance.receipt_rules.py"), encoding="utf-8") as fh:
            src = fh.read()
        rules = next(ast.literal_eval(n.value) for n in ast.parse(src).body
                     if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", None) == "MOVEMENT_RULES")
        last = None
        for f in sorted(glob.glob(os.path.join(HERE, "..", "..", "priv", "migrations", "*.sql"))):
            with open(f, encoding="utf-8") as fh:
                m = re.findall(r"CREATE (?:OR REPLACE )?FUNCTION finance\.receipt_follow_line\(\).*?END \$\$;", fh.read(), re.S)
            last = m[-1] if m else last
        self.assertIsNotNone(last, "gatilho finance.receipt_follow_line não encontrado nas migrações")
        listed = re.search(r"NEW\.rule IN \(([^)]*)\)", last).group(1)
        self.assertEqual(sorted(re.findall(r"'([^']+)'", listed)), sorted(rules),
                         "regra de movimento nova: ponha no gatilho finance.receipt_follow_line (migração nova) e em "
                         "MOVEMENT_RULES de finance.receipt_rules")


if __name__ == "__main__":
    unittest.main()
