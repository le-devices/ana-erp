# ana:description Fornecedores certificados: cadastra uma lista pública restritiva consultada por conector, ou liga/desliga uma
# ana:exposed yes
# ana:menu no
# ana:category Compras/Fornecedores certificados
"""Spec 071 (T-071-04, D9). A list is data, like the sources of spec 070: an official address over https (http only for
a local test address), a mode and a connector made for it when missing.

- bulk: the whole list is read and compared here (config {"match": "cnpj" | "root"}) — no CNPJ leaves the company;
- per_tax_id: the path has {cnpj} and only the CNPJ is sent (RNF-071-03); config {"field": dotted path of the answer,
  "regular": values meaning regular, "label": what the field is, "on_404": "regular" | "hit"}.
A list that came in a package only goes on or off here."""

import json
import re

from ana_lib.supplier import policy

PARAMS = {
    "code": {"type": "str", "required": True, "label": "código (ex.: empregadores)"},
    "active": {"type": "bool", "default": True, "label": "ativa"},
    "name": {"type": "str", "label": "nome (ex.: Cadastro de empregadores — trabalho análogo à escravidão)"},
    "base_url": {"type": "str", "label": "endereço do órgão (https://…)"},
    "path": {"type": "str", "label": "caminho (por CNPJ: com {cnpj})"},
    "mode": {"type": "str", "label": "como consultar",
             "choices": [["bulk", "lista inteira, comparada aqui"], ["per_tax_id", "uma consulta por CNPJ"]]},
    "config": {"type": "dict", "label": "configuração (ex.: {\"field\": \"situacao\", \"regular\": [\"ATIVA\"]})"},
    "every_minutes": {"type": "int", "default": 1440, "label": "consultar a cada (min)"},
    "per_run": {"type": "int", "default": 50, "label": "fornecedores por execução (por CNPJ)"},
}


def main(code, active=True, name=None, base_url=None, path=None, mode=None, config=None, every_minutes=1440, per_run=50):
    policy.require_manage()
    code = str(code).strip().lower()
    cur = ana.sql_one("SELECT code, package FROM supplier.list_source WHERE code = $1", code)
    if cur and (cur["package"] or (name is None and base_url is None and mode is None)):
        # A package's list, or only turning one on or off: the rest stays as it is.
        ana.sql_exec("UPDATE supplier.list_source SET active = $2 WHERE code = $1 AND active IS DISTINCT FROM $2", code, bool(active))
        return {"source": code, "active": bool(active), "package": cur["package"]}
    if not re.fullmatch(r"[a-z][a-z0-9_]{1,40}", code):
        raise ana.Error("INVALID_PARAMETER", "código: letras minúsculas, números e _")
    m = re.match(r"^(https?://([^/:?#]+)(?::\d+)?)", base_url or "", re.I)
    if not name or not m or mode not in ("bulk", "per_tax_id"):
        raise ana.Error("INVALID_PARAMETER", "informe nome, endereço e como consultar")
    path = (path or "").strip()
    if path and not path.startswith("/"):
        raise ana.Error("INVALID_PARAMETER", "o caminho começa com /")
    if mode == "per_tax_id" and "{cnpj}" not in path:
        raise ana.Error("INVALID_PARAMETER", "consulta por CNPJ: o caminho precisa ter {cnpj}")
    cfg = config or {}
    if mode == "bulk" and cfg.get("match", "cnpj") not in ("cnpj", "root"):
        raise ana.Error("INVALID_PARAMETER", "match: cnpj ou root")
    host = m.group(2).lower()
    connector = f"lst_{code}"[:63]
    ana.sql_value("SELECT supplier.ensure_connector($1, $2, $3, $4)", connector, m.group(1), [host], ana.context.user)
    ana.sql_exec(
        "INSERT INTO supplier.list_source (code, name, connector, mode, path, config, domains, every_minutes, per_run, active) "
        "VALUES ($1, $2, $3, $4, $5, $6::text::jsonb, $7, $8, $9, $10) "
        "ON CONFLICT (code) DO UPDATE SET name = EXCLUDED.name, mode = EXCLUDED.mode, path = EXCLUDED.path, "
        "config = EXCLUDED.config, every_minutes = EXCLUDED.every_minutes, per_run = EXCLUDED.per_run, active = EXCLUDED.active",
        code, name.strip(), connector, mode, path, json.dumps(cfg), [host], max(15, min(int(every_minutes), 43200)),
        max(1, min(int(per_run), 1000)), bool(active))
    return {"source": code, "connector": connector, "active": bool(active)}
