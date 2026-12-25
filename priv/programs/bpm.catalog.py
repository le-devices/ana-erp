# ana:description Processos: mapa da empresa (cadeia de valor → processos → subprocessos) com dono, situação e indicadores
# ana:exposed yes
# ana:command processos
# ana:category Processos/Modelagem
"""Spec 039 (RF-039-01, H1). One row per process with its published version, open cases and late tasks: the open
cases by their index, the late tasks once for all processes (L-109) — never the history."""

from ana_lib.bpm import common
from ana_lib.util import search

PARAMS = {"q": {"type": "str", "label": "buscar"}}


def main(q=None):
    # ana:lint-ok leading_wildcard — the company's map of processes: a small catalog that does not grow with use (L-109)
    rows = ana.sql(
        "SELECT p.code, p.name, p.parent_code, p.level, p.owner, p.objective, p.kpi, p.tags, p.flow_code, p.active, p.position, "
        "  (SELECT max(version) FROM bpm.version v WHERE v.process_code = p.code AND v.status = 'published') AS published, "
        "  EXISTS (SELECT 1 FROM bpm.version v WHERE v.process_code = p.code AND v.status = 'draft') AS has_draft, "
        "  CASE WHEN p.flow_code IS NULL THEN (SELECT count(*) FROM bpm.case c WHERE c.process_code = p.code "
        "                                        AND c.status IN ('running', 'waiting', 'failed')) "
        "       ELSE (SELECT count(*) FROM flow.instance i WHERE i.flow_code = p.flow_code AND i.status IN ('running', 'waiting', 'failed')) "
        "  END AS open_cases, "
        "  COALESCE(l.n, 0) AS late "
        "FROM bpm.process p "
        # L-109: the late tasks counted once for every process — the waiting ones (their index), each case by its key
        "LEFT JOIN (SELECT c.process_code, count(*) AS n FROM bpm.task t "
        "           JOIN LATERAL (SELECT x.process_code FROM bpm.case x WHERE x.id = t.case_id LIMIT 1) c ON true "
        "           WHERE t.status = 'waiting' AND t.due_at < now() GROUP BY c.process_code) l ON l.process_code = p.code "
        "WHERE ($1::text IS NULL OR base.norm(p.name || ' ' || p.code) LIKE '%' || base.norm($1) || '%') "
        "ORDER BY p.position, p.name", search.like(q))
    return {"processes": rows, "can_design": common.can_design(),
            "types": [{"type": k, **v} for k, v in common.TYPES.items()]}
