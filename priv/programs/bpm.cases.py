# ana:description Processos: casos de um processo (em andamento, concluídos, com falha), com busca
# ana:exposed yes
# ana:category Processos/Acompanhamento
"""Spec 039 (RF-039-14, 15).

What is read never grows with the history (L-109):
  * without text, the newest 500 of the status chosen (the open ones by their index, the others by the key);
  * with text, over the open ones (em andamento, com falha): the open set first, by its index, and the text over it;
  * with text, over the history (concluídos, todos): the trigram index of the title finds the cases (migration 127),
    in a step of its own, so the generic plan the connection adopts after 5 calls uses it too; it needs 3 letters or
    digits in a row (with less, the index returns every case) — the screen says so, and how many matched.
The status is a literal per choice: each one is a statement of its own, planned apart.
"""

from ana_lib.util import search

PARAMS = {"process": {"type": "str", "label": "processo (vazio = todos)"},
          "status": {"type": "str", "default": "open", "label": "situação",
                     "choices": [["open", "Em andamento"], ["failed", "Com falha"], ["done", "Concluídos"], ["all", "Todos"]]},
          "q": {"type": "str", "label": "buscar"}}
RESULT = {"keys": ["cases", "found", "hint"]}

STATUS = {"open": "c.status IN ('running', 'waiting', 'failed')", "failed": "c.status = 'failed'", "done": "c.status = 'done'",
          "all": "true"}
WORKING = {"open", "failed"}
LIMIT = 500
COLUMNS = ("SELECT c.id, c.process_code, p.name AS process, c.version, c.status, c.title, c.doc_entity, c.doc_key, c.started_by, "
           "  c.started_at, c.finished_at, c.reason, "
           "  (SELECT string_agg(t.name, ', ') FROM bpm.task t WHERE t.case_id = c.id AND t.status IN ('waiting', 'ready', 'running', 'failed')) AS at, "
           "  (SELECT count(*) FROM bpm.task t WHERE t.case_id = c.id AND t.status = 'waiting' AND t.due_at < now()) AS late ")
SHORT = "Para buscar nos casos concluídos, digite ao menos 3 letras ou números seguidos."


def main(process=None, status="open", q=None):
    cond = STATUS[status]
    text = search.like(q)
    if text is None:
        # ana:lint-ok dynamic_sql — the status comes from the fixed list above: one literal statement per choice
        return {"cases": ana.sql(
            COLUMNS + "FROM bpm.case c JOIN bpm.process p ON p.code = c.process_code "
            f"WHERE ($1::text IS NULL OR c.process_code = $1) AND {cond} ORDER BY c.id DESC LIMIT {LIMIT}", process),
            "found": None, "hint": None}
    if status in WORKING:
        # ana:lint-ok dynamic_sql, leading_wildcard — the status from the fixed list; the text only over the open set, read by its index
        return {"cases": ana.sql(
            "WITH c AS MATERIALIZED (SELECT c.id, c.process_code, c.version, c.status, c.title, c.doc_entity, c.doc_key, "
            "    c.started_by, c.started_at, c.finished_at, c.reason FROM bpm.case c "
            f"  WHERE ($1::text IS NULL OR c.process_code = $1) AND {cond}) "
            + COLUMNS + "FROM c JOIN bpm.process p ON p.code = c.process_code "
            f"WHERE base.norm(c.title) LIKE '%' || base.norm($2) || '%' ORDER BY c.id DESC LIMIT {LIMIT}", process, text),
            "found": None, "hint": None}
    if not search.indexable(q):
        return {"cases": [], "found": None, "hint": SHORT}
    # ana:lint-ok dynamic_sql, leading_wildcard — the status from the fixed list; the trigram index of the title (migration 127) finds the cases
    rows = ana.sql(
        "WITH m AS MATERIALIZED (SELECT c.id FROM bpm.case c WHERE base.norm(c.title) LIKE '%' || base.norm($2) || '%' "
        f"  AND {cond} AND ($1::text IS NULL OR c.process_code = $1)) "
        + COLUMNS + ", (SELECT count(*) FROM m) AS found "
        f"FROM m JOIN bpm.case c ON c.id = m.id JOIN bpm.process p ON p.code = c.process_code ORDER BY c.id DESC LIMIT {LIMIT}",
        process, text)
    found = rows[0]["found"] if rows else 0
    for r in rows:
        del r["found"]
    hint = (f"{found} casos têm esse texto; aqui estão os {LIMIT} mais recentes. Refine a busca para ver os outros."
            if found > LIMIT else None)
    return {"cases": rows, "found": found, "hint": hint}
