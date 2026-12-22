# ana:description DANFSE ou XML de uma NFS-e entregue: abre o arquivo guardado na pasta do cliente
# ana:portal yes
# ana:category Fiscal/Documentos fiscais
"""Spec 059 (D7, RF-059-07). Returns {"_download": {"file"}}: the screen opens the DANFSE (PDF) or the authorized XML
that fiscal.deliver put in the customer's folder "Notas fiscais". A portal account opens only the notes of its own
company (others: not found); a note not yet delivered says so."""

PARAMS = {
    "document": {"type": "int", "required": True, "label": "nota fiscal"},
    "kind": {"type": "str", "default": "danfse", "label": "arquivo", "choices": [["danfse", "DANFSE (PDF)"], ["xml", "XML"]]},
}
RESULT = {"keys": ["document", "file", "_download"]}


def main(document, kind="danfse"):
    d = ana.sql_one("SELECT id, number, party_id, status, danfse_file, xml_file FROM fiscal.document WHERE id = $1", document)
    if not d or (ana.context.party and int(d["party_id"] or 0) != int(ana.context.party)):
        raise ana.Error("FISCAL_NOT_FOUND", f"nota fiscal {document} não encontrada")
    file = d["xml_file"] if kind == "xml" else d["danfse_file"]
    if not file:
        raise ana.Error("FISCAL_NOT_DELIVERED", f"a nota {d['number']} ainda não foi entregue: o DANFSE e o XML saem "
                                                "logo depois da autorização")
    return {"document": d["id"], "file": file, "_download": {"file": file}}
