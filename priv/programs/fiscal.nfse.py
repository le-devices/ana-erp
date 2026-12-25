# ana:description NFS-e nacional: monta a DPS de uma fatura de serviço (OS, projeto, venda) e diz o que falta no cadastro
# ana:kind library
"""Spec 059 fase 1, etapa 3 (T-059-02, T-059-04; RF-059-01, RF-059-02, D1, D2).

The DPS is assembled from what the invoice already recorded, never typed again:
  * the service lines of the invoice (service order, project or sale — the goods go to the NF-e, fase 2);
  * the taxes the engine calculated and stored with the invoice (tax.calculation, RF-049-11), never recalculated; a
    tax reaches its element of the layout by its layout code (tax.tax.layout_code), so no tax is named here (P21);
  * the provider (the company and the series' issuer) and the taker (the fiscal registry, spec 043);
  * the service's national tax code and NBS from the fiscal attributes (spec 049): the item's, else the contract's,
    else the company's.
Which element carries each fact is the layout package's (fiscal.nfse_layout). What is missing comes back as a
pendência with the place to fix it, before any number is reserved (T-059-04).

    from ana_lib.fiscal import nfse
    c = nfse.check("project_invoice", "12")             # {"ready", "pending", "facts", "xml", "id"}
    d = nfse.build("project_invoice", "12", series, 57)  # raises FISCAL_PENDING while something is missing

`render()`, `pending_of()` and `dps_id()` are pure (no database): the runtime tests drive them.
"""

import json
import re
from decimal import Decimal, ROUND_HALF_UP

from ana_lib.fiscal import nfse_layout as layout
from ana_lib.util.format import money

ORIGINS = {"project_invoice": "fatura de projeto", "field_invoice": "fatura de OS", "sales_invoice": "fatura de venda"}
CENT = Decimal("0.01")
_PREFIX = {"field_invoice": "OS-", "sales_invoice": "ORD-"}


# --------------------------------------------------------------------------- pure

def origin_key(kind, key):
    """The key the invoice was recorded with: "OS-12" for a service order, "ORD-7" for a sale, "12" for a project
    invoice; a bare number is completed, a prefixed one is accepted. An unknown origin or a key without a number is the
    person's parameter: INVALID_PARAMETER naming the field (issue #181)."""
    if kind not in ORIGINS:
        raise ana.ParamError(f"origem desconhecida: {kind} (use {', '.join(ORIGINS)})", "origin")
    k = str(key or "").strip().upper()
    digits = re.sub(r"^(OS-|ORD-|INV-)", "", k)
    if not digits.isdigit():
        raise ana.ParamError(f"{ORIGINS[kind]} {key}: informe o número", "key")
    return _PREFIX.get(kind, "") + str(int(digits))


def dps_id(municipality, issuer_document, series, number):
    """"DPS" + issuing municipality (7) + kind of registration (1 CPF, 2 CNPJ) + the document with zeros on the left
    (14) + series (5) + number (15): 45 positions."""
    doc = str(issuer_document)
    return f"DPS{municipality}{'2' if len(doc) == 14 else '1'}{doc.zfill(14)}{int(series):05d}{int(number):015d}"


def _escape(text):
    """XML text: &, < and > as entities (xml.sax.saxutils pulls socket, outside the sandbox — L-088)."""
    return str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _quoteattr(text):
    """An XML attribute value between double quotes."""
    return '"' + _escape(text).replace('"', "&quot;").replace("\n", "&#10;").replace("\r", "&#13;").replace("\t", "&#9;") + '"'


def _present(v):
    return v is not None and v != "" and v != [] and not (isinstance(v, Decimal) and v == 0)


def _text(value, fmt):
    if fmt == "money":
        return str(Decimal(str(value)).quantize(CENT, ROUND_HALF_UP))
    if fmt == "percent":
        return str((Decimal(str(value)) * 100).quantize(CENT, ROUND_HALF_UP))
    if fmt == "int":
        return str(int(value))
    if fmt == "digits":
        return re.sub(r"\D", "", str(value))
    if fmt == "date":
        return value.isoformat() if hasattr(value, "isoformat") else str(value)[:10]
    return str(value)


def render(facts, template=None):
    """The XML of the template filled with the facts, and the problems found: [{fact, tag, problem}] with problem
    missing (a required fact without value), long (more characters than the layout allows) or format (the text does
    not match the layout's pattern)."""
    template = template or layout.TEMPLATE
    problems = []

    def node(el, path):
        if el.get("when") and not _present(facts.get(el["when"])):
            return ""
        if el.get("when_any") and not any(_present(facts.get(w)) for w in el["when_any"]):
            return ""
        if el.get("unless") and _present(facts.get(el["unless"])):
            return ""
        tag = el["tag"]
        where = f"{path}/{tag}" if path else tag
        attrs = "".join(f" {k}={_quoteattr(_fill(v))}" for k, v in (el.get("attrs") or {}).items())
        if "children" in el:
            inner = "".join(node(c, where) for c in el["children"])
            return f"<{tag}{attrs}>{inner}</{tag}>" if inner else ""
        if "fixed" in el:
            value = el["fixed"]
        else:
            raw = facts.get(el["slot"])
            raw = el.get("default") if raw is None else raw
            if raw is None or raw == "":
                if el.get("required"):
                    problems.append({"fact": el["slot"], "tag": where, "problem": "missing"})
                return ""
            value = el["map"].get(str(raw), str(raw)) if el.get("map") else _text(raw, el.get("format"))
        if el.get("max") and len(value) > el["max"]:
            problems.append({"fact": el.get("slot"), "tag": where, "problem": "long", "max": el["max"]})
        if el.get("pattern") and not re.match(el["pattern"], value):
            problems.append({"fact": el.get("slot"), "tag": where, "problem": "format", "value": value})
        return f"<{tag}{attrs}>{_escape(value)}</{tag}>"

    def _fill(v):
        m = re.fullmatch(r"\{([a-z_.]+)\}", str(v))
        return str(facts.get(m.group(1)) or "") if m else str(v)

    body = node(template, "")
    return '<?xml version="1.0" encoding="UTF-8"?>' + body, problems


def limit_of(slot, template=None):
    """The most characters the layout allows for a fact (None when it does not limit it)."""
    stack = [template or layout.TEMPLATE]
    while stack:
        el = stack.pop()
        if el.get("slot") == slot and el.get("max"):
            return el["max"]
        stack.extend(el.get("children") or [])
    return None


_PROBLEM = {"missing": "falta", "long": "mais longo que o leiaute permite", "format": "fora do formato do leiaute"}


def pending_of(facts, problems):
    """The pendências in business terms: one per fact, with what is wrong and where to fix it (FACTS of the layout)."""
    out, seen = [], set()
    for fact in layout.REQUIRED:
        if not _present(facts.get(fact)) and fact not in seen:
            seen.add(fact)
            out.append({"fact": fact, "problem": "missing"})
    for p in problems:
        if p["fact"] not in seen:
            seen.add(p["fact"])
            out.append({k: v for k, v in p.items() if k != "tag"} | {"tag": p["tag"]})
    for p in out:
        meta = layout.FACTS.get(p["fact"], {})
        p["label"] = meta.get("label") or p["fact"]
        p["fix"] = meta.get("fix", "none")
        p["text"] = f"{p['label']}: {_PROBLEM[p['problem']]}" + (f" ({p['max']} caracteres)" if p.get("max") else "")
    return out


def taxes_of(result, layout_codes):
    """Facts of the taxes of a stored calculation by layout code: tax.<code>.amount, .withheld, .rate, .is_withheld."""
    facts = {}
    for t in (result or {}).get("taxes") or []:
        code = layout_codes.get(t["tax"])
        if not code:
            continue
        for k in ("amount", "withheld"):
            if t.get(k) is not None:
                facts[f"tax.{code}.{k}"] = facts.get(f"tax.{code}.{k}", Decimal(0)) + Decimal(str(t[k]))
        if t.get("rate") is not None and f"tax.{code}.rate" not in facts:
            facts[f"tax.{code}.rate"] = Decimal(str(t["rate"]))
    for code in set(layout_codes.values()):
        facts[f"tax.{code}.is_withheld"] = _present(facts.get(f"tax.{code}.withheld"))
    return {k: v for k, v in facts.items() if not (isinstance(v, Decimal) and v == 0 and not k.endswith(".rate"))}


def rules_of(result, layout_codes):
    """The engine's rules behind each tax of the note, by layout code: {"iss": ["ISS — engenharia em SP"]} — the
    explanation the preview shows beside each value (spec 049: every value says which rule made it)."""
    out = {}
    for e in (result or {}).get("explanation") or []:
        code = layout_codes.get(e.get("tax"))
        if code and e.get("rule") and e["rule"] not in out.setdefault(code, []):
            out[code].append(e["rule"])
    return out


# --------------------------------------------------------------------------- database

def _origin(kind, key):
    """The invoice: taker, date, contract, service lines and the product codes of the service items."""
    if kind == "project_invoice":
        h = ana.sql_one("SELECT i.id, i.customer_id AS party_id, i.issue_date AS day, i.status, p.code AS contract "
                        "FROM projects.invoice i JOIN projects.project p ON p.id = i.project_id WHERE i.number = $1",
                        int(key))
        if h and h["status"] == "cancelled":
            raise ana.Error("FISCAL_ORIGIN", f"fatura de projeto {key} cancelada: não gera nota")
        lines = ana.sql("SELECT description, amount, NULL::text AS code FROM projects.invoice_line "
                        "WHERE invoice_id = $1 ORDER BY line", h["id"]) if h else []
    elif kind == "field_invoice":
        h = ana.sql_one("SELECT id, customer_id AS party_id, invoiced_at::date AS day, status, project_id, NULL::text AS contract "
                        "FROM field.service_order WHERE number = $1", int(key[3:]))
        if h and h["status"] != "invoiced":
            raise ana.Error("FISCAL_ORIGIN", f"OS {key[3:]} ainda não faturada")
        if h and h["project_id"]:
            raise ana.Error("FISCAL_ORIGIN", f"OS {key[3:]} foi faturada no projeto: a nota sai da fatura do projeto")
        lines = ana.sql("SELECT description, amount, NULL::text AS code FROM field.invoice_line "
                        "WHERE order_id = $1 AND kind <> 'parts' ORDER BY line", h["id"]) if h else []
    else:
        h = ana.sql_one("SELECT id, customer_id AS party_id, invoiced_at::date AS day, status, NULL::text AS contract "
                        "FROM sales.sales_order WHERE number = $1", int(key[4:]))
        if h and h["status"] != "INVOICED":
            raise ana.Error("FISCAL_ORIGIN", f"pedido {key[4:]} ainda não faturado")
        lines = ana.sql("SELECT p.description, sum(i.amount) AS amount, p.code FROM sales.sales_order_item i "
                        "JOIN base.product p ON p.id = i.product_id WHERE i.order_id = $1 AND p.kind = 'service' "
                        "GROUP BY p.id, p.description, p.code ORDER BY p.id", h["id"]) if h else []
    if not h:
        raise ana.Error("FISCAL_ORIGIN", f"{ORIGINS[kind]} {key} não encontrada")
    if not lines:
        raise ana.Error("FISCAL_ORIGIN", f"{ORIGINS[kind]} {key} não tem serviço: mercadoria vai na NF-e")
    return h, lines


def _calculation(kind, key):
    """The latest stored calculation of the service part of the invoice (a sale invoiced again keeps the old ones)."""
    rows = ana.sql("SELECT input, result FROM tax.calculation WHERE doc_kind = $1 AND doc_ref = $2 ORDER BY id DESC",
                   kind, key)
    for r in rows:
        doc = r["input"] if isinstance(r["input"], dict) else json.loads(r["input"])
        if (doc.get("doc") or {}).get("operation") in layout.SERVICE_OPERATIONS:
            return doc, (r["result"] if isinstance(r["result"], dict) else json.loads(r["result"]))
    return None, None


def _attributes(entity, idents, day):
    """Fiscal attribute values valid on the day: {(entity_id, attribute): value}."""
    if not idents:
        return {}
    rows = ana.sql("SELECT entity_id, attribute, value FROM tax.attribute_value WHERE entity = $1 AND entity_id = ANY($2) "
                   "AND attribute = ANY($3) AND COALESCE(valid_from, '-infinity') <= $4 AND COALESCE(valid_to, 'infinity') >= $4",
                   entity, [str(i) for i in idents], ["national_service_code", "nbs"], day)
    return {(r["entity_id"], r["attribute"]): r["value"] for r in rows if r["value"] not in (None, "")}


def _service_codes(lines, contract, company_id, day):
    """(national code, NBS, where it came from, conflict): the service items' attributes, else the contract's, else the
    company's. Items with different codes are a conflict (one service per NFS-e)."""
    codes = sorted({l["code"] for l in lines if l.get("code")})
    item = _attributes("item", codes, day)
    found = {}
    for attr in ("national_service_code", "nbs"):
        values = {item[(c, attr)] for c in codes if (c, attr) in item}
        if len(values) > 1:
            return None, None, ("item", codes[0]), attr
        if values:
            found[attr] = (values.pop(), ("item", codes[0]))
    for entity, ident in (("contract", contract), ("company", company_id)):
        if ident is None:
            continue
        vals = _attributes(entity, [ident], day)
        for attr in ("national_service_code", "nbs"):
            if attr not in found and (str(ident), attr) in vals:
                found[attr] = (vals[(str(ident), attr)], (entity, str(ident)))
    where = ("item", codes[0]) if codes else (("contract", contract) if contract else ("company", str(company_id)))
    nat = found.get("national_service_code")
    return nat and nat[0], found.get("nbs") and found["nbs"][0], where, None


def series_row(series_id=None):
    """The series to number the NFS-e: the one given, else the company's active one (production first)."""
    return ana.sql_one(
        "SELECT s.id, s.series, s.issuer_document, s.municipality, s.environment, s.next_number FROM fiscal.series s "
        "JOIN base.company c ON c.id = s.company_id WHERE s.model = 'nfse' AND s.active AND ($1::int IS NULL OR s.id = $1) "
        "ORDER BY (s.environment = 'production') DESC, s.series LIMIT 1", series_id)


def gather(kind, key, series=None, number=None):
    """The facts of the DPS of an invoice and what the pendências need to point at the registry."""
    key = origin_key(kind, key)
    h, lines = _origin(kind, key)
    company = ana.sql_one("SELECT id, tax_id, municipal_registration, phone, email, tax_regime FROM base.company "
                          "ORDER BY id LIMIT 1")
    party = ana.sql_one("SELECT id, name, tax_id, country, municipal_registration, email FROM base.party WHERE id = $1",
                        h["party_id"])
    doc, result = _calculation(kind, key)
    layout_codes = {r["code"]: r["layout_code"] for r in ana.sql(
        "SELECT code, layout_code FROM tax.tax WHERE layout_code IS NOT NULL")}
    day = h["day"]
    national, nbs, where, conflict = _service_codes(lines, h.get("contract"), company["id"], day)
    if doc:      # the value the engine taxed: the service items with their share of the document's costs
        services = sum((Decimal(str(i["amount"])) + Decimal(str(i.get("other_costs") or 0)) for i in doc["items"]), Decimal(0))
    else:
        services = sum((Decimal(str(l["amount"])) for l in lines), Decimal(0))
    description = "; ".join(l["description"] for l in lines)
    limit = limit_of("service.description")
    if limit and len(description) > limit:
        description = description[:limit - 1] + "…"
    issuer = series["issuer_document"] if series else ana.sql_value("SELECT base.tax_id_norm($1)", company["tax_id"])
    taker = ana.sql_value("SELECT base.tax_id_norm($1)", party["tax_id"]) if party and party["tax_id"] else None
    option = layout.SIMPLES_OPTION.get(company["tax_regime"] or "", layout.SIMPLES_OPTION_DEFAULT)
    facts = {
        "environment": layout.ENVIRONMENT[series["environment"]] if series else None,
        "issued_at": ana.sql_value("SELECT to_char(now(), 'YYYY-MM-DD\"T\"HH24:MI:SSTZH:TZM')"),
        "app": layout.APP,
        "series.number": series["series"] if series else None,
        "series.municipality": series["municipality"] if series else None,
        "number": number,
        "competence": day,
        "issuer.document": issuer,
        "issuer.cnpj": issuer if issuer and len(issuer) == 14 else None,
        "issuer.cpf": issuer if issuer and len(issuer) == 11 else None,
        "issuer.municipal_registration": company["municipal_registration"],
        "issuer.phone": company["phone"],
        "issuer.email": company["email"],
        "issuer.simples_option": option,
        "issuer.simples_regime": layout.SIMPLES_REGIME.get(option),
        "taker.document": taker,
        "taker.cnpj": taker if taker and len(taker) == 14 else None,
        "taker.cpf": taker if taker and len(taker) == 11 else None,
        "taker.municipal_registration": party and party["municipal_registration"],
        "taker.name": party and party["name"],
        "taker.email": party and party["email"],
        "service.location": series["municipality"] if series else None,
        "service.national_code": national,
        "service.nbs": nbs,
        "service.description": description,
        "amount.services": services,
        **taxes_of(result, layout_codes),
    }
    if series and number:
        facts["id"] = dps_id(series["municipality"], issuer, series["series"], number)
    ctx = {"kind": kind, "key": key, "party_id": h["party_id"], "where": where, "conflict": conflict,
           "foreign": bool(party and party["country"] != "BR"), "calculated": doc is not None,
           "rules": rules_of(result, layout_codes)}
    return facts, ctx


def _action(p, ctx):
    """Where the person fixes a pendência: the program that opens the registry, or the place to go."""
    fix = p["fix"]
    if fix == "party":
        return {"label": "Corrigir o cadastro do tomador", "program": "base.save_party",
                "params": {"id": ctx["party_id"], "_form": "1"}, "open": True}
    if fix == "attribute":
        entity, ident = ctx["where"]
        attr = layout.FACTS[p["fact"]].get("attribute")
        params = {"attribute": f"{entity}.{attr}"}
        if entity != "company":
            params["target"] = str(ident)
        return {"label": "Informar o código", "program": "tax.set_attribute", "params": params, "open": True}
    if fix == "series":
        return {"label": "Cadastrar a série da NFS-e", "program": "fiscal.save_series", "params": {"model": "nfse"},
                "open": True}
    return None


def check(kind, key, series=None, number=None):
    """What the DPS of the invoice would be and what is missing: {ready, pending, facts, xml, id}. Reserves nothing:
    without a number, the series' next one is shown as the expected number."""
    series = series or series_row()
    number = number or (series and series["next_number"])
    facts, ctx = gather(kind, key, series, number)
    xml, problems = render(facts)
    pending = pending_of(facts, problems)
    if not series:
        pending.insert(0, {"fact": "series.municipality", "problem": "missing", "fix": "series",
                           "label": "série da NFS-e", "text": "série da NFS-e: falta cadastrar (com o município emissor)"})
    if ctx["conflict"]:
        pending.append({"fact": "service.national_code", "problem": "conflict", "fix": "attribute",
                        "label": layout.FACTS["service.national_code"]["label"],
                        "text": "serviços com códigos diferentes na mesma fatura: uma NFS-e leva um serviço"})
    if ctx["foreign"]:
        pending.append({"fact": "taker.document", "problem": "foreign", "fix": "party", "label": "tomador no exterior",
                        "text": "tomador no exterior: a NFS-e de exportação de serviço ainda não sai pelo ANA"})
    seen, unique = set(), []
    for p in pending:
        if (p["fact"], p["problem"]) not in seen:
            seen.add((p["fact"], p["problem"]))
            p["action"] = _action(p, ctx)
            unique.append(p)
    return {"ready": not unique, "pending": unique, "facts": facts, "xml": xml, "id": facts.get("id"),
            "origin": {"kind": ctx["kind"], "key": ctx["key"]}, "calculated": ctx["calculated"], "rules": ctx["rules"]}


def refuse_pending(kind, c):
    """FISCAL_PENDING with every pendência (and where to fix it) in the detail, when check() found any."""
    if not c["ready"]:
        raise ana.Error("FISCAL_PENDING", f"{ORIGINS[kind]} {c['origin']['key']}: " + "; ".join(p["text"] for p in c["pending"]),
                        {"pending": [{k: p[k] for k in ("fact", "problem", "text", "action")} for p in c["pending"]]})


def build(kind, key, series, number):
    """The DPS to send: {id, xml, facts}. Refuses with FISCAL_PENDING (the list in the detail) while something is
    missing — before the caller reserves a number, it runs check()."""
    c = check(kind, key, series, number)
    refuse_pending(kind, c)
    return {"id": c["id"], "xml": c["xml"], "facts": c["facts"]}


# --------------------------------------------------------------------------- what the person sees

_SHOW = [("Prestador", "issuer.document"), ("Inscrição municipal", "issuer.municipal_registration"),
         ("Tomador", "taker.name"), ("CNPJ/CPF do tomador", "taker.document"), ("E-mail do tomador", "taker.email"),
         ("Código de tributação nacional", "service.national_code"), ("NBS", "service.nbs"),
         ("Serviço", "service.description"), ("Valor do serviço", "amount.services"), ("Competência", "competence"),
         ("Número", "number")]
_WHERE = {"company": "Administração → Empresa", "none": "na própria fatura"}
_TAX_FIELD = {"rate": "alíquota", "amount": "valor", "withheld": "retido"}


def show(c, title):
    """The note as it goes (spec 059, RF-059-11): the DPS's facts, each tax with the engine's rule that made it, and
    the pendências with the action that fixes each one. Used by the preview (the rehearsal of invoicing), by the real
    invoicing and by fiscal.dps_check — one way of showing the note everywhere."""
    f = c["facts"]
    rows = [{"campo": label, "valor": money(f[k]) if k == "amount.services" and f.get(k) is not None
             else (str(f[k]) if f.get(k) not in (None, "") else "—"), "por quê": ""} for label, k in _SHOW]
    for k in sorted(k for k in f if k.startswith("tax.") and k.count(".") == 2 and not k.endswith(".is_withheld")):
        _, code, field = k.split(".")
        rows.append({"campo": f"{code.upper()} — {_TAX_FIELD[field]}",
                     "valor": f"{(f[k] * 100).quantize(Decimal('0.01'))}%".replace(".", ",") if field == "rate" else money(f[k]),
                     "por quê": "; ".join(c.get("rules", {}).get(code) or []) or "—"})
    ana.table(rows, title=title + ("" if c["ready"] else " — com pendências"))
    if not c["calculated"]:
        ana.log("sem cálculo de impostos gravado para o serviço desta fatura: a nota sai sem ISS e sem retenções")
    if c["pending"]:
        ana.table([{"pendência": p["text"],
                    "onde corrigir": p["action"]["label"] if p.get("action") else _WHERE.get(p["fix"], "—"),
                    **({"_actions": [p["action"]]} if p.get("action") else {})}
                   for p in c["pending"]], title="O que falta antes de emitir")
