# ana:description Legislação vigiada: lê as listas das fontes (RSS/Atom, JSON, página de links) em publicações
# ana:kind library
"""Adapters of the sources (spec 070, D1, T-070-01b): three generic formats, no agency name in the code.

    items = adapters.parse("rss", config, text)        # [{id, title, link, date, summary}]

Everything read here is untrusted data (D5, RNF-070-01): it is parsed, cut to size and never executed. XML with a
DOCTYPE or an entity declaration is refused (no entity expansion), and HTML is only scanned for links.
"""

import datetime
import html
import html.parser
import json
import re
import xml.etree.ElementTree as ET

ADAPTERS = ("rss", "json", "html_links")
MAX_BODY = 5_000_000
TITLE_MAX, SUMMARY_MAX, LINK_MAX, ID_MAX = 500, 2000, 1000, 300


class FormatError(Exception):
    """The source answered something its adapter cannot read: it becomes a finding (RNF-070-03)."""


def _clean(text, limit):
    t = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", str(text or "")))).strip()
    return t[:limit]


_MONTHS = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}


def as_date(value):
    """ISO (2026-12-01, 2026-12-01T10:00:00Z), Brazilian (01/12/2026) or RFC 822 (Tue, 01 Dec 2026 10:00:00 GMT)."""
    if not value:
        return None
    s = str(value).strip()
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        y, mo, d = map(int, m.groups())
    else:
        m = re.match(r"(\d{1,2})/(\d{1,2})/(\d{4})", s)
        if m:
            d, mo, y = map(int, m.groups())
        else:
            m = re.search(r"(\d{1,2})\s+([A-Za-z]{3})[a-z]*\s+(\d{4})", s)
            if not m or m.group(2).lower() not in _MONTHS:
                return None
            d, mo, y = int(m.group(1)), _MONTHS[m.group(2).lower()], int(m.group(3))
    try:
        return datetime.date(y, mo, d)
    except ValueError:
        return None


def _item(ident, title, link, date, summary):
    title = _clean(title, TITLE_MAX)
    ident = str(ident or link or "").strip()[:ID_MAX]
    if not ident or not title:
        return None
    return {"id": ident, "title": title, "link": (str(link).strip()[:LINK_MAX] or None) if link else None,
            "date": as_date(date), "summary": _clean(summary, SUMMARY_MAX)}


def _local(tag):
    return tag.rsplit("}", 1)[-1].lower()


def _child(el, *names):
    for c in el:
        if _local(c.tag) in names:
            return c
    return None


def _rss(config, text):
    if re.search(r"<!(DOCTYPE|ENTITY)", text[:5000], re.I):
        raise FormatError("XML com DOCTYPE ou entidade: recusado")
    try:
        root = ET.fromstring(text)
    except ET.ParseError as e:
        raise FormatError(f"XML inválido: {e}") from None
    out = []
    for el in root.iter():
        kind = _local(el.tag)
        if kind not in ("item", "entry"):
            continue
        title = _child(el, "title")
        link_el = _child(el, "link")
        link = None
        if link_el is not None:
            link = link_el.get("href") or (link_el.text or "").strip()
        ident = _child(el, "guid", "id")
        date = _child(el, "pubdate", "published", "updated", "date")
        summary = _child(el, "description", "summary", "content")
        it = _item(ident.text if ident is not None else None, title.text if title is not None else "",
                   link, date.text if date is not None else None, summary.text if summary is not None else "")
        if it:
            out.append(it)
    if not out and _local(root.tag) not in ("rss", "feed", "rdf"):
        raise FormatError("não é RSS nem Atom")
    return out


def _path(obj, path):
    for part in [p for p in str(path or "").split(".") if p]:
        if isinstance(obj, dict):
            obj = obj.get(part)
        elif isinstance(obj, list) and part.isdigit() and int(part) < len(obj):
            obj = obj[int(part)]
        else:
            return None
    return obj


def _json(config, text):
    try:
        data = json.loads(text)
    except ValueError as e:
        raise FormatError(f"JSON inválido: {e}") from None
    items = _path(data, config.get("items", ""))
    if not isinstance(items, list):
        raise FormatError(f"lista não encontrada em '{config.get('items', '')}'")
    f = {"id": "id", "title": "title", "link": "link", "date": "date", "summary": "summary", **config.get("fields", {})}
    out = []
    for x in items:
        if isinstance(x, dict):
            it = _item(_path(x, f["id"]), _path(x, f["title"]), _path(x, f["link"]), _path(x, f["date"]),
                       _path(x, f["summary"]))
            if it:
                out.append(it)
    return out


class _Links(html.parser.HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.links, self._href, self._text = [], None, []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self._href, self._text = dict(attrs).get("href"), []

    def handle_data(self, data):
        if self._href is not None:
            self._text.append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self._href is not None:
            self.links.append((self._href, "".join(self._text)))
            self._href = None


def _html_links(config, text):
    pattern = config.get("link_pattern")
    if not pattern:
        raise FormatError("fonte sem link_pattern")
    rx = re.compile(pattern)
    p = _Links()
    p.feed(text)
    out, seen = [], set()
    for href, label in p.links:
        if not href or not rx.search(href) or href in seen:
            continue
        seen.add(href)
        it = _item(href, label, href, (re.search(r"\d{1,2}/\d{1,2}/\d{4}|\d{4}-\d{2}-\d{2}", label) or [None])[0], label)
        if it:
            out.append(it)
    if not out and config.get("expect_links", True):
        raise FormatError(f"nenhum link casa com {pattern}: a página mudou de formato?")
    return out


def parse(adapter, config, text):
    """The publications of a source's answer, newest first when dated."""
    if adapter not in ADAPTERS:
        raise FormatError(f"adaptador desconhecido: {adapter}")
    if len(text) > MAX_BODY:
        raise FormatError("resposta grande demais")
    items = {"rss": _rss, "json": _json, "html_links": _html_links}[adapter](config or {}, text)
    return sorted(items, key=lambda i: i["date"] or datetime.date.min, reverse=True)


def absolute(link, base_url):
    """A relative link of the page joined to the source's address (the connector checks the host again)."""
    if not link:
        return None
    if re.match(r"^https?://", link, re.I):
        return link
    m = re.match(r"^(https?://[^/]+)(/.*)?$", base_url or "")
    if not m:
        return None
    if link.startswith("/"):
        return m.group(1) + link
    folder = (m.group(2) or "/").rsplit("/", 1)[0]
    return f"{m.group(1)}{folder}/{link}"


def host(url):
    m = re.match(r"^https?://([^/:?#]+)", url or "", re.I)
    return m.group(1).lower() if m else None
