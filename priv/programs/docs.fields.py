# ana:description Campos da empresa nos documentos do produto: definição, preenchimento pelo ponto de extensão e seção na tela
# ana:kind library
"""Spec 081 fase 2 (D7a, RF-081-07). The company defines its own fields for a document (Cadastros → Configuração, the
same as for customers and items — master.custom_field); they live in the document's `custom` column and the database
checks every write (master.check_custom). A customer program registered at before_fields_<entity> fills and checks
them when the document is created; the document viewer shows them in "Campos da empresa", where they can be changed
(running the same point). Nothing here is in a product program the customer would copy: a product update keeps them.
"""

import datetime
from decimal import Decimal

# docs.view kind → where the document lives. `key` is what the viewer opens it by; `party` names who may see it on
# the portal (no column: never on the portal).
DOCS = {
    "order": {"entity": "sales_order", "table": "sales.sales_order", "key": "number", "label": "Pedido de venda",
              "party": "customer_id"},
    "purchase_order": {"entity": "purchase_order", "table": "supply.purchase_order", "key": "number",
                       "label": "Ordem de compra", "party": None},
    "project_invoice": {"entity": "project_invoice", "table": "projects.invoice", "key": "number",
                        "label": "Fatura de projeto", "party": "customer_id"},
    "receipt": {"entity": "purchase_receipt", "table": "supply.receipt", "key": "id", "label": "Recebimento de compra",
                "party": None},
    "bill": {"entity": "bill", "table": "finance.bill", "key": "id", "label": "Título", "party": "party_id"},
}
ENTITY_KIND = {d["entity"]: k for k, d in DOCS.items()}
ENTITY_LABEL = {d["entity"]: d["label"] for d in DOCS.values()}


def definitions(kind, portal=False):
    """The active fields of a document, in order. The portal sees only fields classified as common (spec 068, D10)."""
    return ana.sql("SELECT name, label, type, choices, classification FROM master.custom_field "
                   "WHERE entity = $1 AND active AND (NOT $2 OR classification = 'common') ORDER BY position, name",
                   DOCS[kind]["entity"], bool(portal))


def _plain(v):
    if isinstance(v, Decimal):
        return str(v)
    if isinstance(v, (datetime.date, datetime.datetime)):
        return v.isoformat()[:10]
    return v


def _write(kind, row_id, values):
    d = DOCS[kind]
    try:
        # ana:lint-ok dynamic_sql — tabela e coluna vêm de DOCS (fixo no código); valores do usuário vão em $n
        ana.sql_exec(f"UPDATE {d['table']} SET custom = custom || $2 WHERE id = $1", row_id, values)
    except ana.SqlError as e:
        if "CUSTOM_FIELD: " in e.message:          # the database's check (master.check_custom), in the person's words
            raise ana.Error("CUSTOM_FIELD", e.message.split("CUSTOM_FIELD: ", 1)[1].split("\n")[0]) from None
        raise


def fill(kind, row_id, document, current=None):
    """Runs the document's point (before_fields_<entity>) with the document and its fields; the customer program
    returns {"fields": {...}} or refuses (ana.Error, which undoes everything). Writes what changed; returns the
    fields. Without a registered program nothing is read or written."""
    d = DOCS[kind]
    current = dict(current or {})
    data = {"document": {k: _plain(v) for k, v in (document or {}).items()}, "fields": current}
    out = ana.extend(f"before_fields_{d['entity']}", data)
    fields = out.get("fields") if isinstance(out, dict) else None
    if fields is None:
        return current
    if not isinstance(fields, dict):
        raise ana.Error("EXTENSION_INVALID", f"o programa do ponto before_fields_{d['entity']} deve devolver "
                        "{\"fields\": {campo: valor}}")
    changed = {k: _plain(v) for k, v in fields.items() if current.get(k) != v}
    if changed:
        _write(kind, row_id, changed)
    return {**current, **changed}


def row(kind, key):
    """The document's id, its fields and who it belongs to (for the portal), by the key the viewer uses."""
    d = DOCS[kind]
    try:
        k = int(str(key).strip().upper().split("-")[-1].split("/")[0])
    except ValueError:
        return None
    party = d["party"] or "NULL::int"
    # ana:lint-ok dynamic_sql — tabela e coluna vêm de DOCS (fixo no código); valores do usuário vão em $n
    return ana.sql_one(f"SELECT id, custom, {party} AS party_id FROM {d['table']} WHERE {d['key']} = $1", k)


def save(kind, key, values):
    """The section's "Alterar campos da empresa": only the document's active fields, through the same point, recorded in
    the history (master.change_log, origin "tela")."""
    d = DOCS[kind]
    r = row(kind, key)
    if not r or (ana.context.party and int(r["party_id"] or 0) != int(ana.context.party)):
        raise ana.Error("DOCUMENT_NOT_FOUND", f"{d['label'].lower()} {key} não encontrado")
    if ana.context.party:
        raise ana.Error("FORBIDDEN", "os campos da empresa são alterados pela equipe da empresa")
    defs = {f["name"]: f for f in definitions(kind)}
    unknown = [k for k in (values or {}) if k not in defs]
    if unknown:
        raise ana.Error("CUSTOM_FIELD", f"{', '.join(unknown)} não é campo da empresa ativo deste documento")
    before = dict(r["custom"] or {})
    proposed = {**before, **{k: (None if v == "" else _plain(v)) for k, v in (values or {}).items()}}
    out = ana.extend(f"before_fields_{d['entity']}", {"document": {"kind": kind, "key": str(key), "id": r["id"]},
                                                       "fields": proposed})
    fields = out.get("fields") if isinstance(out, dict) else proposed
    if not isinstance(fields, dict):
        raise ana.Error("EXTENSION_INVALID", f"o programa do ponto before_fields_{d['entity']} deve devolver "
                        "{\"fields\": {campo: valor}}")
    changed = {k: _plain(v) for k, v in fields.items() if before.get(k) != v}
    if changed:
        _write(kind, r["id"], changed)
        ana.sql_exec("INSERT INTO master.change_log (entity, row_key, table_name, op, changes, username, origin, execution_id) "
                     "VALUES ($1, $2, $3, 'update', $4, $5, 'tela', $6)", d["entity"], str(r["id"]), d["table"],
                     {f"custom.{k}": [before.get(k), v] for k, v in changed.items()}, ana.context.user,
                     ana.context.execution_id)
    return {"kind": kind, "key": str(key), "fields": {**before, **changed}, "changed": sorted(changed)}


def _shown(f, v):
    if v is None or v == "":
        return "—"
    if f["type"] == "bool":
        return "sim" if v else "não"
    if f["type"] == "date":
        try:
            return datetime.date.fromisoformat(str(v)).strftime("%d/%m/%Y")
        except ValueError:
            return str(v)
    return str(v)


TYPES = {"text": "str", "int": "int", "decimal": "decimal", "bool": "bool", "date": "date", "choice": "str"}


def ask(defs, custom):
    """The inline form of the section: one field per definition, filled with the current value."""
    out = {}
    for i, f in enumerate(defs):
        spec = {"type": TYPES.get(f["type"], "str"), "label": f["label"], "order": i + 1}
        if f["type"] == "choice":
            spec["choices"] = [[c, c] for c in f["choices"]]
        if f["type"] == "text":
            spec["max_length"] = 500
        if custom.get(f["name"]) is not None:
            spec["default"] = custom[f["name"]]
        out[f["name"]] = spec
    return out


def section(kind, key, custom):
    """The "Campos da empresa" section of the viewer: nothing when the company defined no field for the document."""
    portal = bool(ana.context.party)
    defs = definitions(kind, portal)
    if not defs:
        return {}
    custom = custom or {}
    ana.table([{"campo": f["label"], "valor": _shown(f, custom.get(f["name"]))} for f in defs], title="Campos da empresa")
    if not portal:
        ana.actions([{"label": "Alterar campos da empresa", "program": "docs.company_fields",
                      "params": {"kind": kind, "key": str(key)}, "ask": ask(defs, custom), "ask_into": "values"}])
    return {f["name"]: custom.get(f["name"]) for f in defs}
