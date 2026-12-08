# ana:description Altera os campos da empresa de um documento (pedido, ordem de compra, fatura de projeto, recebimento, título)
# ana:category Documentos e arquivos/Documentos
"""Spec 081 fase 2 (D7a, RF-081-07). What "Alterar campos da empresa" in the document viewer runs: only the
document's active fields, through the document's extension point (the company's program checks and may refuse),
checked again by the database and recorded in the history.

Integration example: {"kind": "order", "key": "1024", "values": {"canal": "Site"}}
"""

from ana_lib.docs import fields as F

# Spec 050 (D3): back to the document, with the section showing what was saved.
NEXT = [{"label": "Abrir o documento", "program": "docs.view", "params": {"kind": "{{result.kind}}", "key": "{{result.key}}"},
         "style": "primary", "open": True}]

PARAMS = {
    "kind": {"type": "str", "required": True, "label": "documento", "order": 1,
             "choices": [["order", "Pedido de venda"], ["purchase_order", "Ordem de compra"],
                         ["project_invoice", "Fatura de projeto"], ["receipt", "Recebimento de compra"], ["bill", "Título"]]},
    "key": {"type": "str", "required": True, "label": "número", "order": 2},
    "values": {"type": "dict", "required": True, "label": "campos da empresa", "order": 3,
               "help": "campo: valor; vazio apaga o valor"},
}


def main(kind, key, values):
    out = F.save(kind, key, values)
    ana.log(f"{F.DOCS[kind]['label']} {key}: " + (", ".join(out["changed"]) + " alterado(s)" if out["changed"]
                                                    else "nada mudou"))
    return out
