# ana:description Legislação vigiada: cadastra uma fonte oficial da empresa (ex.: o diário oficial da sua UF) ou liga/desliga uma fonte
# ana:exposed yes
# ana:menu no
# ana:category Fiscal/Legislação
"""Spec 070 (D1, D6): a source of the company's own — the gazette of its state or city — with the same rules as the
package's: an official address over https (http only for a local test address), a known adapter, and a connector made
for it when missing. A source that came in a package only goes on or off here: the rest is the package's."""

import json
import re

from ana_lib.legislation import adapters
from ana_lib.tax import admin

PARAMS = {
    "code": {"type": "str", "required": True, "label": "código (ex.: doe_sp)"},
    "active": {"type": "bool", "default": True, "label": "ativa"},
    "name": {"type": "str", "label": "nome (ex.: Diário Oficial de SP)"},
    "base_url": {"type": "str", "label": "endereço do órgão (https://…)"},
    "path": {"type": "str", "label": "caminho da lista (ex.: /legislacao/rss)"},
    "adapter": {"type": "str", "label": "formato da lista",
                "choices": [["rss", "RSS ou Atom"], ["json", "JSON"], ["html_links", "página com links"]]},
    "adapter_config": {"type": "dict", "label": "configuração do formato (ex.: {\"link_pattern\": \"/normas/\\\\d+\"})"},
    "scope": {"type": "str", "label": "escopo", "choices": [["federal", "federal"], ["state", "estadual"], ["city", "municipal"]]},
    "uf": {"type": "str", "label": "UF (estadual ou municipal)"},
    "city": {"type": "str", "label": "município (municipal)"},
    "every_minutes": {"type": "int", "default": 360, "label": "ler a cada (min, de 15 a 10080)"},
}


def main(code, active=True, name=None, base_url=None, path=None, adapter=None, adapter_config=None, scope=None, uf=None,
         city=None, every_minutes=360):
    admin.require_tax()
    code = str(code).strip().lower()
    cur = ana.sql_one("SELECT code, package FROM legislation.source WHERE code = $1", code)
    if cur and cur["package"]:
        ana.sql_exec("UPDATE legislation.source SET active = $2 WHERE code = $1 AND active IS DISTINCT FROM $2", code, bool(active))
        return {"source": code, "active": bool(active), "package": cur["package"]}
    if not re.fullmatch(r"[a-z][a-z0-9_]{1,40}", code):
        raise ana.Error("INVALID_PARAMETER", "código: letras minúsculas, números e _")
    host = adapters.host(base_url)
    if not name or not host or adapter not in adapters.ADAPTERS or scope not in ("federal", "state", "city"):
        raise ana.Error("INVALID_PARAMETER", "informe nome, endereço, formato e escopo da fonte")
    if adapter == "html_links":
        try:
            re.compile((adapter_config or {}).get("link_pattern") or "")
        except re.error as e:
            raise ana.Error("INVALID_PARAMETER", f"link_pattern inválido: {e}") from None
        if not (adapter_config or {}).get("link_pattern"):
            raise ana.Error("INVALID_PARAMETER", "página com links: informe o link_pattern")
    base = re.match(r"^(https?://[^/?#]+)", base_url).group(1)
    path = (path or "").strip()
    if path and not path.startswith("/"):
        raise ana.Error("INVALID_PARAMETER", "o caminho começa com /")
    connector = f"leg_{code}"[:63]
    ana.sql_value("SELECT legislation.ensure_connector($1, $2, $3, $4)", connector, base, [host], ana.context.user)
    ana.sql_exec(
        "INSERT INTO legislation.source (code, name, connector, path, adapter, adapter_config, scope, uf, city, domains, "
        "every_minutes, active) VALUES ($1, $2, $3, $4, $5, $6::text::jsonb, $7, $8, $9, $10, $11, $12) "
        "ON CONFLICT (code) DO UPDATE SET name = EXCLUDED.name, path = EXCLUDED.path, adapter = EXCLUDED.adapter, "
        "adapter_config = EXCLUDED.adapter_config, scope = EXCLUDED.scope, uf = EXCLUDED.uf, city = EXCLUDED.city, "
        "every_minutes = EXCLUDED.every_minutes, active = EXCLUDED.active",
        code, name.strip(), connector, path, adapter, json.dumps(adapter_config or {}), scope, (uf or "").upper() or None, city, [host],
        max(15, min(int(every_minutes), 10080)), bool(active))
    return {"source": code, "connector": connector, "active": bool(active)}
