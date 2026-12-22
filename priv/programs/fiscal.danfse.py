# ana:description DANFSE: o PDF da NFS-e autorizada, lido do XML que o órgão devolveu (leiaute no pacote, QR Code de consulta)
# ana:kind library
"""Spec 059 (D7, RF-059-07). The DANFSE shows what the authorized NFS-e says — read from the XML the government
returned and the legal archive keeps (spec 072) — never the registry of today, which may have changed since. Which
fields, in which blocks, with which labels, and the consultation address of the QR Code are data of the layout package
(fiscal.nfse_layout.DANFSE, P21).

    from ana_lib.fiscal import danfse
    nfse = danfse.parse(xml_bytes)            # {"key", "fields": {path: text}} — refuses DOCTYPE/ENTITY
    pdf = danfse.render(nfse, company)        # bytes
"""

import datetime
import re
import xml.etree.ElementTree as ET
from decimal import Decimal, InvalidOperation

from ana_lib.fiscal import nfse_layout as layout
from ana_lib.util import qr
from ana_lib.util.format import money
from ana_lib.util.pdf import Pdf


_DECLARATION = re.compile(rb"<\?xml[^>]*\?>")


def parse(xml):
    """{"key": the 50 characters of the NFS-e, "fields": {"nNFSe": "12", "DPS/infDPS/toma/xNome": "ACME", ...}} of an
    authorized NFS-e (paths relative to infNFSe, without namespaces). A document that declares a DOCTYPE or entities is
    refused before parsing (entity expansion is how an XML attacks its reader)."""
    raw = xml if isinstance(xml, (bytes, bytearray)) else str(xml).encode("utf-8")
    upper = bytes(raw).upper()
    if b"<!DOCTYPE" in upper or b"<!ENTITY" in upper:
        raise ana.Error("FISCAL_XML", "XML da NFS-e com DOCTYPE ou entidades: recusado")
    # A document embedded with its own declaration (the signed DPS inside the NFS-e) is not well-formed XML: only the
    # declaration at the very start stays.
    raw = bytes(raw[:1]) + _DECLARATION.sub(b"", bytes(raw[1:]))
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as e:
        raise ana.Error("FISCAL_XML", f"XML da NFS-e ilegível: {e}") from None
    for el in root.iter():
        el.tag = el.tag.rsplit("}", 1)[-1]
    inf = root if root.tag == "infNFSe" else root.find(".//infNFSe")
    if inf is None:
        raise ana.Error("FISCAL_XML", "o XML não é uma NFS-e (sem infNFSe)")
    fields = {}

    def walk(el, path):
        children = list(el)
        if not children:
            if el.text and el.text.strip():
                fields.setdefault(path, el.text.strip())
            return
        for c in children:
            walk(c, f"{path}/{c.tag}" if path else c.tag)
    walk(inf, "")
    key = (inf.get("Id") or "")
    key = key[3:] if key.startswith("NFS") else key
    return {"key": key, "fields": fields}


def _date(text, with_time):
    try:
        d = datetime.datetime.fromisoformat(text) if with_time else datetime.date.fromisoformat(text[:10])
    except ValueError:
        return text
    return d.strftime("%d/%m/%Y %H:%M") if with_time else d.strftime("%d/%m/%Y")


def _document(text):
    d = "".join(ch for ch in text if ch.isalnum())
    if len(d) == 14:
        return f"{d[:2]}.{d[2:5]}.{d[5:8]}/{d[8:12]}-{d[12:]}"
    if len(d) == 11:
        return f"{d[:3]}.{d[3:6]}.{d[6:9]}-{d[9:]}"
    return text


def value(fields, paths, fmt=None):
    """The text of a field as the DANFSE shows it; None when the note does not have it."""
    found = [fields[p] for p in paths if fields.get(p)]
    if not found:
        return None
    if fmt == "join":
        return " / ".join(found)
    text = found[0]
    if isinstance(fmt, dict):
        return fmt.get(text, text)
    try:
        if fmt == "money":
            return money(Decimal(text))
        if fmt == "percent":
            return f"{Decimal(text):.2f}".replace(".", ",") + "%"
    except InvalidOperation:
        return text
    if fmt in ("date", "datetime"):
        return _date(text, fmt == "datetime")
    if fmt == "document":
        return _document(text)
    return text


def wrap(text, width, size):
    """Lines of the text that fit the width in Helvetica of that size (average glyph: half the size)."""
    limit = max(8, int(width / (size * 0.5)))
    lines = []
    for para in str(text).splitlines() or [""]:
        line = ""
        for word in para.split():
            while len(word) > limit:                         # a word longer than the line (a long code, a URL)
                if line:
                    lines.append(line)
                    line = ""
                lines.append(word[:limit])
                word = word[limit:]
            if line and len(line) + 1 + len(word) > limit:
                lines.append(line)
                line = word
            else:
                line = f"{line} {word}" if line else word
        lines.append(line)
    return lines


def qr_text(key):
    return layout.DANFSE["qr"].format(key=key)


def render(nfse, company):
    """The PDF (bytes) of the DANFSE: the company's brand, the note's number and key, the QR Code of the public
    consultation, the blocks of the layout package and, in homologation, the warning that it has no fiscal value."""
    spec, f = layout.DANFSE, nfse["fields"]
    pdf = Pdf(title=f"NFS-e {f.get('nNFSe', '')}")
    left, right, top = 50, 545, 800
    pdf.letterhead(company, y=top)
    size = 92
    pdf.qr(right - size, top - size + 12, size, qr.encode(qr_text(nfse["key"]), "M"))
    pdf.text(left, top - 62, spec["title"], size=12, bold=True)
    warning = spec["environment"].get(f.get("DPS/infDPS/tpAmb", ""), "")
    y = top - 78
    if warning:
        pdf.text(left, y, warning, size=10, bold=True)
        y -= 14
    pdf.text(left, y, "Chave de acesso", size=7)
    pdf.text(left, y - 11, " ".join(nfse["key"][i:i + 4] for i in range(0, len(nfse["key"]), 4)), size=9, bold=True)
    y -= 22
    pdf.line(left, y, right, y)
    # The header, side by side: label above, value below.
    width = (right - left) / len(spec["header"])
    for i, item in enumerate(spec["header"]):
        label, paths, fmt = (item + (None,))[:3]
        pdf.text(left + i * width, y - 11, label, size=7)
        pdf.text(left + i * width, y - 23, value(f, paths, fmt) or "—", size=9, bold=True)
    y -= 32
    for title, rows in spec["blocks"]:
        shown = [(r[0], value(f, r[1], r[2] if len(r) > 2 else None), len(r) > 2 and r[2] == "text") for r in rows]
        shown = [s for s in shown if s[1]]
        if not shown:
            continue
        if y < 120:
            pdf.new_page()
            y = top
        pdf.line(left, y, right, y)
        pdf.text(left, y - 12, title, size=9, bold=True)
        y -= 26
        column = 0
        for label, text, long_text in shown:
            if long_text:
                if column:
                    y -= 22
                    column = 0
                pdf.text(left, y, label, size=7)
                for line in wrap(text, right - left, 9):
                    y -= 11
                    if y < 60:
                        pdf.new_page()
                        y = top
                    pdf.text(left, y, line, size=9)
                y -= 16
                continue
            x = left + column * (right - left) / 2
            pdf.text(x, y, label, size=7)
            pdf.text(x, y - 11, text[:70], size=9)
            column = 1 - column
            if column == 0:
                y -= 24
        if column:
            y -= 24
    pdf.line(left, y, right, y)
    pdf.text(left, y - 12, "Consulte a autenticidade pelo QR Code ou em " + qr_text(nfse["key"]).split("?")[0], size=7)
    return pdf.build()


def file_names(document):
    """(DANFSE, XML) names of a note in the customer's folder: "NFS-e 12 série 1.pdf"."""
    base = f"NFS-e {document['number']} série {document['series']}"
    return f"{base}.pdf", f"{base}.xml"
