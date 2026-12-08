# ana:description Cadastros: aprovação de campos sensíveis por cadastro e campos próprios da empresa (clientes, itens e documentos)
# ana:exposed yes
# ana:role admin
# ana:category Cadastros/Dados mestres
"""Spec 040 (RF-040-01, RF-040-08). Without parameters: shows the policy of each entity and the custom fields.
Spec 081 fase 2 (D7a): the company's fields also on documents (sales_order, purchase_order, project_invoice,
purchase_receipt, bill) — never "required" there: the program at the document's extension point checks them."""

import re

from ana_lib.master import core
from ana_lib.master import entities
from ana_lib.docs import fields as documents

PARAMS = {
    "entity": {"type": "str", "label": "cadastro ou documento"},
    "approval": {"type": "bool", "label": "exigir aprovação de campos sensíveis"},
    "field": {"type": "dict", "label": "campo próprio (name, label, type, required, choices, active, classification)"},
}
TYPES = ("text", "int", "decimal", "bool", "date", "choice")
CLASSIFICATIONS = {"common": "comum", "personal": "pessoal", "secret": "sigiloso"}


def main(entity=None, approval=None, field=None):
    if entity in documents.ENTITY_LABEL:
        if approval is not None:
            raise ana.Error("INVALID_PARAMETER", "aprovação de campos sensíveis vale para cadastros, não para documentos")
        if field:
            save_field(entity, field)
    elif entity:
        core.entity(entity)
        if approval is not None:
            ana.sql_exec("INSERT INTO master.policy (entity, approval, updated_by) VALUES ($1, $2, $3) "
                         "ON CONFLICT (entity) DO UPDATE SET approval = EXCLUDED.approval, updated_by = EXCLUDED.updated_by, "
                         "updated_at = now()", entity, approval, ana.context.user)
        if field:
            save_field(entity, field)
    pol = {r["entity"]: r["approval"] for r in ana.sql("SELECT entity, approval FROM master.policy")}
    ana.table([{"cadastro": e["plural"], "campos sensíveis": ", ".join(f["label"] for f in e["fields"] if f.get("sensitive")) or "—",
                "aprovação": "exigida" if pol.get(n) else "não",
                "_actions": [{"label": "Desligar aprovação" if pol.get(n) else "Exigir aprovação", "program": "master.settings",
                              "params": {"entity": n, "approval": not pol.get(n)}}]}
               for n, e in entities.ENTITIES.items()], title="Aprovação de campos sensíveis (quatro olhos)")
    fields = ana.sql("SELECT entity, name, label, type, required, choices, active, classification FROM master.custom_field "
                     "ORDER BY entity, position, name")
    ana.table([{"cadastro": entities.ENTITIES[f["entity"]]["plural"] if f["entity"] in entities.ENTITIES
                else documents.ENTITY_LABEL.get(f["entity"], f["entity"]), "campo": f["name"], "rótulo": f["label"], "tipo": f["type"],
                "obrigatório": "sim" if f["required"] else "",
                "classificação": CLASSIFICATIONS.get(f["classification"], f["classification"]), "ativo": "sim" if f["active"] else "não"} for f in fields],
              title="Campos próprios da empresa")
    return {"policies": pol, "custom_fields": len(fields),
            "documents": [{"entity": e, "label": l} for e, l in documents.ENTITY_LABEL.items()]}


def save_field(entity, f):
    document = entity in documents.ENTITY_LABEL
    if not document and not entities.ENTITIES[entity].get("custom"):
        raise ana.Error("INVALID_PARAMETER", "este cadastro não aceita campos próprios")
    if document and f.get("required"):
        raise ana.Error("INVALID_PARAMETER", "campo de documento não é obrigatório pela definição: quem confere é o programa "
                        "da empresa no ponto de extensão do documento (Administração → Extensões)")
    name = str(f.get("name") or "").strip().lower()
    product_fields = set() if document else {x["name"] for x in entities.ENTITIES[entity]["fields"]}
    if not re.fullmatch(r"[a-z][a-z0-9_]{1,40}", name) or name in product_fields:
        raise ana.Error("INVALID_PARAMETER", "nome do campo: letras minúsculas, números e _; diferente dos campos do produto")
    if f.get("type", "text") not in TYPES:
        raise ana.Error("INVALID_PARAMETER", "tipo deve ser um de: " + ", ".join(TYPES))
    # Spec 068 (D10): where the value may go when someone watches this field (personal data, LGPD; secret: never leaves).
    classification = f.get("classification") or "common"
    if classification not in CLASSIFICATIONS:
        raise ana.Error("INVALID_PARAMETER", "classificação deve ser uma de: " + ", ".join(CLASSIFICATIONS))
    ana.sql_exec("INSERT INTO master.custom_field (entity, name, label, type, required, choices, active, classification, "
                 "  created_by) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9) ON CONFLICT (entity, name) DO UPDATE SET "
                 "label = EXCLUDED.label, type = EXCLUDED.type, required = EXCLUDED.required, choices = EXCLUDED.choices, "
                 "active = EXCLUDED.active, classification = EXCLUDED.classification",
                 entity, name, str(f.get("label") or name).strip(), f.get("type", "text"), bool(f.get("required")),
                 [str(c) for c in (f.get("choices") or [])], f.get("active", True) is not False, classification,
                 ana.context.user)
