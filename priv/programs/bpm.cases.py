# ana:description Processos: casos de um processo (em andamento, concluídos, com falha), com busca
# ana:exposed yes
# ana:category Processos/Acompanhamento
"""Spec 039 (RF-039-14, 15).

What is read never grows with the history (L-109):
  * without text, the newest 500 of the status chosen (the open ones by their index, the others by the key, those of
    one process by its index, migration 127);
  * with text, over the open ones (em andamento, com falha): the open set first, by its index, and the text over it;
  * with text, over the history (concluídos, todos): the trigram index of the title finds the cases (migration 127),
    in a step of its own, so the generic plan the connection adopts after 5 calls uses it too; it needs 3 letters or
    digits in a row (with less, the index returns every case) — the screen says so, and how many matched.
The status is a literal per choice and the process filter enters only when given: each form is a statement of its own,
planned apart (a `$n IS NULL OR …` leaves the generic plan blind).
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
    # Each filter enters the statement only when given: with `$1 IS NULL OR …` the generic plan could not tell how
    # many rows pass and read the whole table for the newest 500 (L-109).
    args, where, order = [], [STATUS[status]], "c.id DESC"
    if process:
        args.append(process)
        # The process as a range, ordered by (process, id): the order can only come from the index of the process
        # (migration 127), so the newest 500 of any process are read by it in both plans. With `=`, the generic plan
        # assumed every process has the average frequency and walked the whole key backwards for a rare one.
        where.append(f"c.process_code >= ${len(args)} AND c.process_code <= ${len(args)}")
        order = "c.process_code DESC, c.id DESC"
    cond = " AND ".join(where)
    text = search.like(q)
    if text is None:
        # ana:lint-ok dynamic_sql — the status and the process filter are fixed fragments; the values go as parameters
        return {"cases": ana.sql(
            COLUMNS + f"FROM bpm.case c JOIN bpm.process p ON p.code = c.process_code WHERE {cond} "
            f"ORDER BY {order} LIMIT {LIMIT}", *args), "found": None, "hint": None}
    args.append(text)
    t = f"${len(args)}"
    if status in WORKING:
        # ana:lint-ok dynamic_sql, leading_wildcard — fixed fragments; the text only over the open set, read by its index
        return {"cases": ana.sql(
            "WITH c AS MATERIALIZED (SELECT c.id, c.process_code, c.version, c.status, c.title, c.doc_entity, c.doc_key, "
            f"    c.started_by, c.started_at, c.finished_at, c.reason FROM bpm.case c WHERE {cond}) "
            + COLUMNS + "FROM c JOIN bpm.process p ON p.code = c.process_code "
            f"WHERE base.norm(c.title) LIKE '%' || base.norm({t}) || '%' ORDER BY c.id DESC LIMIT {LIMIT}", *args),
            "found": None, "hint": None}
    if not search.indexable(q):
        return {"cases": [], "found": None, "hint": SHORT}
    # The trigram index of the title (migration 127) finds the cases; the newest 500 of them, each by its key — a plain
    # join back read the whole table in the generic plan, which does not know how many the text found.
    # ana:lint-ok dynamic_sql, leading_wildcard — fixed fragments; the trigram index of the title finds the cases
    rows = ana.sql(
        f"WITH m AS MATERIALIZED (SELECT c.id FROM bpm.case c WHERE base.norm(c.title) LIKE '%' || base.norm({t}) || '%' "
        f"  AND {cond}), "
        f"top AS MATERIALIZED (SELECT id FROM m ORDER BY id DESC LIMIT {LIMIT}) "
        + COLUMNS + ", (SELECT count(*) FROM m) AS found "
        "FROM top JOIN LATERAL (SELECT x.id, x.process_code, x.version, x.status, x.title, x.doc_entity, x.doc_key, "
        "    x.started_by, x.started_at, x.finished_at, x.reason FROM bpm.case x WHERE x.id = top.id LIMIT 1) c ON true "
        "JOIN bpm.process p ON p.code = c.process_code ORDER BY c.id DESC",
        *args)
    found = rows[0]["found"] if rows else 0
    for r in rows:
        del r["found"]
    hint = (f"{found} casos têm esse texto; aqui estão os {LIMIT} mais recentes. Refine a busca para ver os outros."
            if found > LIMIT else None)
    return {"cases": rows, "found": found, "hint": hint}
