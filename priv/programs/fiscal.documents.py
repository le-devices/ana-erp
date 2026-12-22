# ana:description Documentos fiscais: reserva do número da série, situação e linha do tempo
# ana:kind library
"""Spec 059 (T-059-01, D6, D11). The number is the database's (fiscal.next_number, in the issuing transaction): two
nodes never repeat it, and an issuing that rolls back gives it back. The situation changes only along TRANSITIONS —
the same paths the trigger fiscal.document_guard allows (a test compares both, L-079) — and each change writes the
timeline by itself."""

MODELS = {"nfse": "NFS-e", "nfe": "NF-e", "nfce": "NFC-e"}
STATUS = {"draft": "em preparo", "queued": "enviada", "authorized": "autorizada", "rejected": "rejeitada",
          "denied": "denegada", "cancelled": "cancelada", "voided": "inutilizada"}
ENVIRONMENTS = {"test": "homologação (testes)", "production": "produção"}
TRANSITIONS = {("draft", "queued"), ("draft", "voided"), ("queued", "authorized"), ("queued", "rejected"),
               ("queued", "denied"), ("rejected", "queued"), ("rejected", "voided"), ("authorized", "cancelled")}


def series_for(model, environment="test", issuer_document=None):
    """The active series of the model for the issuer (the company's own document when not given): the lowest series
    number when there are several. None when there is none."""
    return ana.sql_one(
        "SELECT s.id, s.series, s.issuer_document, s.municipality, s.environment FROM fiscal.series s "
        "JOIN base.company c ON c.id = s.company_id "
        "WHERE s.model = $1 AND s.environment = $2 AND s.active "
        "  AND s.issuer_document = COALESCE($3, base.tax_id_norm(c.tax_id)) ORDER BY s.series LIMIT 1",
        model, environment, issuer_document)


def reserve(series_id, origin_kind, origin_key, amount, party_id=None, user=None):
    """Numbers a document for its origin in this transaction: {id, number}. The same origin with a live document in
    the series is refused (invoicing twice never issues twice)."""
    live = ana.sql_one("SELECT id, number FROM fiscal.document WHERE origin_kind = $1 AND origin_key = $2 AND series_id = $3 "
                       "AND status NOT IN ('cancelled', 'voided')", origin_kind, str(origin_key), series_id)
    if live:
        raise ana.Error("FISCAL_DUPLICATE", f"{origin_kind} {origin_key} já tem o documento fiscal número {live['number']}")
    number = ana.sql_value("SELECT fiscal.next_number($1)", series_id)
    doc = ana.sql_value("INSERT INTO fiscal.document (series_id, number, party_id, origin_kind, origin_key, amount, created_by) "
                        "VALUES ($1, $2, $3, $4, $5, $6, $7) RETURNING id",
                        series_id, number, party_id, origin_kind, str(origin_key), amount, user or ana.context.user)
    return {"id": doc, "number": number}


def set_status(document_id, status, code=None, message=None, protocol=None, access_key=None, transmission_id=None):
    """Moves the document along an allowed path; the trigger writes the timeline with the code and message."""
    current = ana.sql_value("SELECT status FROM fiscal.document WHERE id = $1 FOR UPDATE", document_id)
    if current is None:
        raise ana.Error("FISCAL_NOT_FOUND", f"documento fiscal {document_id} não encontrado")
    if (current, status) not in TRANSITIONS:
        raise ana.Error("FISCAL_STATUS", f"o documento fiscal não passa de {STATUS[current]} para {STATUS.get(status, status)}")
    ana.sql_exec("UPDATE fiscal.document SET status = $2, code = $3, message = $4, protocol = COALESCE($5, protocol), "
                 "access_key = COALESCE($6, access_key), transmission_id = COALESCE($7, transmission_id) WHERE id = $1",
                 document_id, status, code, message, protocol, access_key, transmission_id)


def note(document_id, description, code=None):
    """A step of the timeline that does not change the situation (a consultation, an e-mail sent)."""
    ana.sql_exec("INSERT INTO fiscal.document_event (document_id, kind, code, description, by_user) VALUES ($1, 'note', $2, $3, $4)",
                 document_id, code, description[:500], ana.context.user)
