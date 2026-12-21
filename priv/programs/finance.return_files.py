# ana:description Leitura dos arquivos de retorno do banco (boletos em CNAB 240) para os recebimentos
# ana:kind library
"""Spec 080 fase 2, etapa 1 (T-080-08, D6, RF-080-09). The bank's return file of a boleto agreement — FEBRABAN CNAB 240,
service "cobrança" — tells, per boleto, what happened: entry confirmed, rejected, written off, paid. Only the payments
(movement codes in PAID) are money: each becomes a receipt with the boleto's "nosso número", the document the company
gave it ("seu número"), the payer, the amount paid, the bank's fee, the net to be credited and the credit date.

Positions (1-based, inclusive) of FEBRABAN's layout:
- segment T (record 3, segment T at 14): movement 16-17; nosso número 38-57; seu número 59-73; due date 74-81;
  face value 82-96; the company's id of the boleto 106-130; payer's kind of document 133 (1 CPF, 2 CNPJ), number
  134-148, name 149-188; the bank's fee 199-213;
- segment U (record 3, segment U at 14, right after its T): interest and fines 18-32; discount 33-47; rebate 48-62;
  amount paid 78-92; net credited 93-107; other expenses 108-122; date of the payment 138-145; credit date 146-153.
Values have 2 decimals and no separator; dates are DDMMAAAA."""

import datetime
from decimal import Decimal

import ana

PAID = {"06": "liquidação", "17": "liquidação após baixa ou de título não registrado"}
MOVEMENTS = {"02": "entrada confirmada", "03": "entrada rejeitada", "06": "liquidação", "09": "baixa",
             "12": "abatimento concedido", "14": "vencimento alterado", "17": "liquidação após baixa",
             "19": "instrução de protesto", "23": "remessa a cartório", "25": "protestado e baixado",
             "28": "débito de tarifas"}


def is_collection_return(content):
    """A CNAB 240 file with segment T details is a return of boletos (the statement has segment E)."""
    for raw in content.splitlines()[:50]:
        line = raw.rstrip("\r\n")
        if len(line) >= 240 and line[7:8] == "3" and line[13:14] == "T":
            return True
    return False


def _field(line, start, end):
    return line[start - 1:end]


def _money(line, start, end):
    s = _field(line, start, end).strip()
    return (Decimal(int(s)) / 100) if s.isdigit() else Decimal(0)


def _date(line, start, end):
    s = _field(line, start, end).strip()
    if len(s) != 8 or not s.isdigit() or set(s) == {"0"}:
        return None
    try:
        return datetime.date(int(s[4:8]), int(s[2:4]), int(s[0:2]))
    except ValueError:
        return None


def _document(kind, number):
    digits = "".join(ch for ch in number if ch.isalnum()).lstrip("0")
    if not digits:
        return None
    if kind == "1":
        return digits.rjust(11, "0")[-11:]
    if kind == "2":
        return digits.rjust(14, "0")[-14:]
    return digits


def parse_cnab240_collection(content):
    """Returns (payments, others): payments [{our_number, reference, due_date, face_value, payer_document, payer_name,
    amount, interest, discount, fee, net, paid_on, credit_date, movement}] and the count of the other movements by name."""
    payments, others, t = [], {}, None
    for n, raw in enumerate(content.splitlines(), start=1):
        line = raw.rstrip("\r\n")
        if not line.strip():
            continue
        if len(line) < 240:
            raise ana.Error("INVALID_FILE", f"CNAB 240: a linha {n} tem {len(line)} posições (esperado 240)")
        if line[7:8] != "3":
            continue
        segment = line[13:14]
        if segment == "T":
            code = _field(line, 16, 17)
            if code not in PAID:
                others[MOVEMENTS.get(code, f"movimento {code}")] = others.get(MOVEMENTS.get(code, f"movimento {code}"), 0) + 1
                t = None
                continue
            reference = _field(line, 59, 73).strip() or _field(line, 106, 130).strip() or None
            t = {"movement": code, "our_number": _field(line, 38, 57).strip().lstrip("0") or _field(line, 38, 57).strip(),
                 "reference": reference, "due_date": _date(line, 74, 81), "face_value": _money(line, 82, 96),
                 "payer_document": _document(_field(line, 133, 133), _field(line, 134, 148)),
                 "payer_name": _field(line, 149, 188).strip() or None, "fee": _money(line, 199, 213), "line": n}
            if not t["our_number"]:
                raise ana.Error("INVALID_FILE", f"CNAB 240: o boleto da linha {n} não tem nosso número")
        elif segment == "U" and t is not None:
            amount = _money(line, 78, 92)
            fee = t["fee"] + _money(line, 108, 122)
            net = _money(line, 93, 107) or (amount - fee)
            paid_on = _date(line, 138, 145)
            if amount <= 0 or paid_on is None:
                raise ana.Error("INVALID_FILE", f"CNAB 240: valor pago ou data do pagamento inválidos na linha {n}")
            payments.append({**t, "amount": amount, "interest": _money(line, 18, 32),
                             "discount": _money(line, 33, 47) + _money(line, 48, 62),
                             "fee": fee, "net": net, "paid_on": paid_on, "credit_date": _date(line, 146, 153) or paid_on})
            t = None
    return payments, others
