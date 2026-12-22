# ana:description Reenvia a nota fiscal rejeitada depois de corrigido o cadastro: a mesma nota, com o mesmo número
# ana:category Fiscal/Documentos fiscais
"""Spec 059 (D3, etapa 4). A rejected note keeps its number and the invoice's bills stay held. Fixed the registry (the
pendências of fiscal.dps_check say where), the same DPS is assembled again from the invoice and queued again; the task
of the rejection closes by itself (fiscal.close_task). To give up, cancel the invoice: the number is voided."""

from ana_lib.fiscal import documents as fd
from ana_lib.fiscal import emission

PARAMS = {
    "document": {"type": "int", "required": True, "label": "documento fiscal"},
}
RESULT = {"keys": ["document", "number", "dps", "transmission"]}
NEXT = [{"label": "Séries de documentos fiscais", "program": "fiscal.series", "open": True}]


def main(document):
    r = emission.resend(document)
    ana.log(f"Nota {r['number']} reenviada ao órgão ({fd.STATUS['queued']})", "success", object="fiscal_document",
            key=str(r["document"]))
    return r
