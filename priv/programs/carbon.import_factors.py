# ana:description Emissões: importa os fatores do ano de uma planilha (CSV) ou de uma lista, com fonte e vigência
# ana:exposed yes
# ana:menu no
# ana:category Produção/Emissões
"""Spec 071 (T-071-05, RF-071-01, D1). The factors are published every year (MCTI for the grid, the Brazilian GHG
Protocol Program for fuels and transport); the company brings the year's values in one step. Columns: basis; key;
kg_co2e; per; valid_from; source; region (optional); source_url (optional). Each line closes the factor before it,
like carbon.save_factor, and the whole import is one record (who, when, which file)."""

import csv
import datetime
import io
from decimal import Decimal, InvalidOperation

from ana_lib.carbon import common

PARAMS = {
    "file": {"type": "int", "label": "planilha CSV (separada por ; ou ,) no repositório de arquivos", "order": 1},
    "rows": {"type": "list", "label": "fatores", "order": 2, "add_label": "Adicionar fator", "columns": {
        "basis": {"type": "str", "required": True, "label": "fator de"},
        "key": {"type": "str", "required": True, "label": "código"},
        "kg_co2e": {"type": "decimal", "required": True, "label": "kg CO₂e"},
        "per": {"type": "str", "required": True, "label": "por"},
        "valid_from": {"type": "date", "required": True, "label": "vale a partir de"},
        "source": {"type": "str", "required": True, "label": "fonte"},
        "region": {"type": "str", "label": "UF"},
        "source_url": {"type": "str", "label": "endereço"}}},
    "reason": {"type": "str", "required": True, "label": "motivo (ex.: fatores publicados para 2026)", "order": 3},
}

COLUMNS = ("basis", "key", "kg_co2e", "per", "valid_from", "source")
MAX_ROWS = 2000


def read_csv(file_id):
    f = ana.files.get(file_id)
    text = f["data"].decode("utf-8-sig", errors="replace")
    sample = text[:2000]
    dialect = csv.Sniffer().sniff(sample, delimiters=";,") if sample.strip() else csv.excel
    return list(csv.DictReader(io.StringIO(text), dialect=dialect))


def main(reason, file=None, rows=None):
    common.require_manage()
    if (file is None) == (not rows):
        raise ana.ParamError("informe a planilha ou a lista de fatores (uma das duas)")
    data = read_csv(int(file)) if file is not None else rows
    if len(data) > MAX_ROWS:
        raise ana.ParamError(f"no máximo {MAX_ROWS} fatores por importação")
    errors, ok = [], []
    for n, r in enumerate(data, start=1):
        r = {str(k).strip().lower(): (v.strip() if isinstance(v, str) else v) for k, v in r.items() if k}
        missing = [c for c in COLUMNS if r.get(c) in (None, "")]
        if missing:
            errors.append({"linha": n, "problema": "falta " + ", ".join(missing)})
            continue
        try:
            value = Decimal(str(r["kg_co2e"]).replace(",", ".")) if isinstance(r["kg_co2e"], str) else Decimal(str(r["kg_co2e"]))
            start = r["valid_from"] if isinstance(r["valid_from"], datetime.date) else \
                datetime.date.fromisoformat(str(r["valid_from"])[:10])
        except (InvalidOperation, ValueError):
            errors.append({"linha": n, "problema": "valor ou data inválidos (use 0,123 e AAAA-MM-DD)"})
            continue
        try:
            with ana.savepoint():
                # ana:lint-ok sql_in_loop — one factor per line, each closing the one before it (bounded by MAX_ROWS)
                fid = common.create_factor(r["basis"], r["key"], value, r["per"], start, r["source"], reason,
                                           source_url=r.get("source_url") or None, region=r.get("region") or None)[0]
            ok.append(fid)
        except ana.Error as e:
            errors.append({"linha": n, "problema": e.message})
    if ok:
        ana.sql_exec("INSERT INTO carbon.factor_change (kind, factors, note, file_id, created_by) VALUES ('import', $1, $2, $3, $4)",
                     ok, reason.strip()[:500], int(file) if file is not None else None, ana.context.user)
    ana.table(errors, title="Linhas recusadas", empty="Todas as linhas foram importadas", empty_good=True)
    ana.metrics([{"label": "Fatores importados", "value": len(ok), "status": "ok" if ok else "warn"},
                 {"label": "Linhas recusadas", "value": len(errors), "status": "bad" if errors else "ok"}],
                title="Importação de fatores")
    ana.actions([{"label": "Ver os fatores", "program": "carbon.factors", "open": True}], title="Próximos passos")
    return {"imported": ok, "refused": errors}
