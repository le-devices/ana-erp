# ana:description Leitura dos arquivos do banco e da credenciadora (boletos em CNAB 240, vendas no cartão) para os recebimentos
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
Values have 2 decimals and no separator; dates are DDMMAAAA.

Etapa 2 (T-080-08b): the acquirer's file of card sales — each acquirer has its own export, so the file is CSV read by
a layout saved with the acquirer (finance.card_acquirer): which column has the sale's id, the authorization, the date
of the sale, the installment, gross, fee, net, the expected credit date, the company's order and the status. Columns
are found by the header's name (case and accents ignored) or by position. One line per installment, or one per sale
paid at once; the lines of a sale (same id and date) are one receipt with one credit per installment."""

import csv
import datetime
import io
import unicodedata
from decimal import Decimal, InvalidOperation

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


# ------------------------------------------------------------------ card sales (etapa 2, T-080-08b)
CARD_FIELDS = ("sale_id", "auth_code", "sold_on", "installment", "gross", "fee", "net", "credit_date", "reference", "status",
               "brand")
CARD_REQUIRED = ("sale_id", "sold_on", "gross", "net", "credit_date")
DEFAULT_CARD_LAYOUT = {
    "delimiter": ";", "decimal": ",", "date_format": "%d/%m/%Y",
    "columns": {"sale_id": "NSU", "auth_code": "Autorização", "sold_on": "Data da venda", "installment": "Parcela",
                "gross": "Valor bruto", "fee": "Taxa", "net": "Valor líquido", "credit_date": "Data prevista",
                "reference": "Pedido", "status": "Status", "brand": "Bandeira"},
    # Lines that are not money for the company: counted and shown, never a receipt.
    "ignore_status": ["cancelada", "cancelado", "negada", "negado", "estornada", "estornado", "chargeback", "contestada"],
}
MAX_CARD_LINES = 200000


def card_layout(saved=None):
    """The acquirer's layout over the default: only the keys it changed."""
    saved = saved or {}
    return {**DEFAULT_CARD_LAYOUT, **{k: v for k, v in saved.items() if k != "columns"},
            "columns": {**DEFAULT_CARD_LAYOUT["columns"], **(saved.get("columns") or {})}}


def _norm(text):
    text = unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode()
    return " ".join(text.lower().split())


def _rows(content, layout):
    return csv.reader(io.StringIO(content.lstrip("\ufeff")), delimiter=layout["delimiter"])


def _positions(header, layout):
    """{field: column index} from the header by name (or the layout's number); None when a required one is missing."""
    names = {_norm(h): i for i, h in enumerate(header)}
    pos = {}
    for field, col in layout["columns"].items():
        if col is None or col == "":
            continue
        if isinstance(col, int) or (isinstance(col, str) and col.isdigit()):
            pos[field] = int(col)
        elif _norm(col) in names:
            pos[field] = names[_norm(col)]
    return pos if all(f in pos for f in CARD_REQUIRED) else None


def is_card_file(content, layout):
    """The first line that is not empty is the header of this layout (the statement's CSV has other columns)."""
    for header in _rows(content[:4096], layout):
        if any(c.strip() for c in header):
            return _positions(header, layout) is not None
    return False


def _amount(text, decimal):
    t = (text or "").replace("R$", "").replace(" ", "").replace("\u00a0", "")
    if decimal == ",":
        t = t.replace(".", "").replace(",", ".")
    else:
        t = t.replace(",", "")
    negative = t.startswith("(") and t.endswith(")")
    try:
        v = Decimal(t.strip("()") or "0")
    except InvalidOperation:
        return None
    return -v if negative else v


def _day(text, fmt):
    """The date in the layout's format, or ISO, or DD/MM/AAAA; a time after it is ignored. None when none fits (the
    caller says which line)."""
    t = (text or "").strip()
    found = [d for candidate in (t, t.split(" ")[0], t[:10]) for f in (fmt, "%Y-%m-%d", "%d/%m/%Y")
             for d in [_strptime(candidate, f)] if d]
    return found[0] if found else None


def _strptime(text, fmt):
    try:
        return datetime.datetime.strptime(text, fmt).date()
    except ValueError:
        return None


def _installment(text):
    digits = ""
    for ch in (text or "").strip():
        if ch.isdigit():
            digits += ch
        elif digits:
            break
    return int(digits) if digits else 1


def parse_card_csv(content, layout):
    """Returns (sales, others): sales [{sale_id, auth_code, sold_on, reference, brand, gross, fee, net, credit_date,
    credits: [{installment, net, credit_date}]}] — one per sale, its installments in order — and the count of the
    lines that are not money (cancelled, denied, chargeback, adjustments) by status."""
    layout = card_layout(layout)
    ignore = {_norm(x) for x in layout.get("ignore_status") or []}
    reader = _rows(content, layout)
    pos, sales, others = None, {}, {}
    for n, cols in enumerate(reader, start=1):
        if not any(c.strip() for c in cols):
            continue
        if pos is None:
            pos = _positions(cols, layout)
            if pos is None:
                missing = [layout["columns"][f] for f in CARD_REQUIRED]
                raise ana.Error("INVALID_FILE", "arquivo do cartão: o cabeçalho não tem as colunas do leiaute ("
                                + ", ".join(str(m) for m in missing) + "); ajuste o leiaute da credenciadora")
            continue
        if n > MAX_CARD_LINES:
            raise ana.Error("LIMIT_EXCEEDED", f"arquivo do cartão com mais de {MAX_CARD_LINES} linhas: divida-o")

        def col(field):
            i = pos.get(field)
            return cols[i].strip() if i is not None and i < len(cols) else ""
        status = col("status")
        if status and _norm(status) in ignore:
            others[status] = others.get(status, 0) + 1
            continue
        gross, net = _amount(col("gross"), layout["decimal"]), _amount(col("net"), layout["decimal"])
        fee = _amount(col("fee"), layout["decimal"]) if "fee" in pos and col("fee") else None
        if gross is None or net is None:
            raise ana.Error("INVALID_FILE", f"arquivo do cartão: valor inválido na linha {n}")
        if gross <= 0 or net <= 0:
            others["ajuste ou estorno"] = others.get("ajuste ou estorno", 0) + 1
            continue
        fee = abs(fee) if fee is not None else gross - net
        if abs(gross - fee - net) > Decimal("0.01"):
            raise ana.Error("INVALID_FILE", f"arquivo do cartão: na linha {n}, bruto {gross} menos taxa {fee} não dá o líquido {net}")
        sold_on, credit_date = _day(col("sold_on"), layout["date_format"]), _day(col("credit_date"), layout["date_format"])
        sale_id = col("sale_id").lstrip("0") or col("sale_id")
        if not sale_id or sold_on is None or credit_date is None:
            raise ana.Error("INVALID_FILE", f"arquivo do cartão: venda sem identificador ou data inválida na linha {n}")
        key = (sale_id, sold_on)
        sale = sales.setdefault(key, {"sale_id": sale_id, "auth_code": col("auth_code") or None, "sold_on": sold_on,
                                      "reference": col("reference") or None, "brand": col("brand") or None,
                                      "gross": Decimal(0), "fee": Decimal(0), "net": Decimal(0), "credits": []})
        installment = _installment(col("installment"))
        if any(c["installment"] == installment for c in sale["credits"]):
            raise ana.Error("INVALID_FILE", f"arquivo do cartão: a parcela {installment} da venda {sale_id} aparece duas vezes "
                                            f"(linha {n})")
        sale["gross"] += gross
        sale["fee"] += fee
        sale["net"] += net
        sale["credits"].append({"installment": installment, "net": net, "credit_date": credit_date})
    out = []
    for sale in sales.values():
        sale["credits"].sort(key=lambda c: c["installment"])
        sale["credit_date"] = min(c["credit_date"] for c in sale["credits"])
        out.append(sale)
    return out, others
