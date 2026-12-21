# ana:description Cadastra a credenciadora de cartão: a conta onde credita e o leiaute do arquivo de vendas
# ana:role admin
# ana:category Financeiro/Conciliação bancária
"""Spec 080 fase 2, etapa 2 (T-080-08b). Each acquirer exports its sales in its own CSV: the layout says which column
is the sale's id, the date, the installment, gross, fee, net, the expected credit date and the company's order — by
the header's name or the column's number. Saved once; every file of the acquirer is read by it (imported, or dropped
where the statements of its bank account arrive). Only what differs from the default layout is kept."""

import json

from ana_lib.finance import return_files

PARAMS = {
    "code": {"type": "str", "required": True, "label": "código", "order": 1},
    "name": {"type": "str", "required": True, "label": "nome", "order": 2},
    "bank_account": {"type": "str", "required": True, "label": "conta bancária onde credita", "order": 3,
                     "lookup": {"program": "finance.lookup", "params": {"kind": "bank_accounts"}}},
    "layout": {"type": "dict", "label": "leiaute do arquivo (só o que difere do padrão)", "order": 4,
               "help": "delimiter, decimal, date_format, ignore_status e columns: {campo: nome da coluna ou número}. "
                       "Campos: sale_id, auth_code, sold_on, installment, gross, fee, net, credit_date, reference, status, "
                       "brand"},
    "active": {"type": "bool", "default": True, "label": "ativa", "order": 5},
}
OPTIONS = ("delimiter", "decimal", "date_format", "ignore_status", "columns")
NEXT = [{"label": "Importar o arquivo de vendas", "program": "finance.import_card_file", "open": True}]


def main(code, name, bank_account, layout=None, active=True):
    code = code.strip().upper()
    if not code or len(code) > 20 or not all(c.isalnum() or c in "_-" for c in code):
        raise ana.Error("INVALID_PARAMETER", "código: até 20 letras, números, - ou _")
    account = bank_account.strip().upper()
    if not ana.sql_value("SELECT 1 FROM finance.bank_account WHERE code = $1 AND active", account):
        raise ana.Error("NOT_FOUND", f"conta bancária {account} não cadastrada ou inativa")
    layout = clean(layout or {})
    ana.sql_exec("INSERT INTO finance.card_acquirer (code, name, bank_account, layout, active, updated_by) "
                 "VALUES ($1, $2, $3, $4::text::jsonb, $5, $6) ON CONFLICT (code) DO UPDATE SET name = EXCLUDED.name, "
                 "bank_account = EXCLUDED.bank_account, layout = EXCLUDED.layout, active = EXCLUDED.active, "
                 "updated_by = EXCLUDED.updated_by, updated_at = now()",
                 code, name.strip()[:80], account, json.dumps(layout, ensure_ascii=False), active, ana.context.user)
    return {"code": code, "bank_account": account, "layout": return_files.card_layout(layout)}


def clean(layout):
    """Only known options, with the types the reader expects: a mistake is refused here, not when the file comes."""
    unknown = sorted(set(layout) - set(OPTIONS))
    if unknown:
        raise ana.Error("INVALID_PARAMETER", f"leiaute: opção desconhecida {', '.join(unknown)} (use {', '.join(OPTIONS)})")
    out = {}
    for k in ("delimiter", "decimal"):
        if k in layout:
            v = str(layout[k])
            if len(v) != 1 or (k == "decimal" and v not in ",."):
                raise ana.Error("INVALID_PARAMETER", f"leiaute: {k} deve ser um caractere" + (" (, ou .)" if k == "decimal" else ""))
            out[k] = v
    if "date_format" in layout:
        v = str(layout["date_format"])
        if "%d" not in v or "%m" not in v or "%Y" not in v and "%y" not in v:
            raise ana.Error("INVALID_PARAMETER", "leiaute: date_format precisa de dia, mês e ano (ex.: %d/%m/%Y)")
        out["date_format"] = v
    if "ignore_status" in layout:
        if not isinstance(layout["ignore_status"], list) or not all(isinstance(x, str) for x in layout["ignore_status"]):
            raise ana.Error("INVALID_PARAMETER", "leiaute: ignore_status é uma lista de situações")
        out["ignore_status"] = [x.strip()[:40] for x in layout["ignore_status"] if x.strip()][:30]
    cols = layout.get("columns") or {}
    if not isinstance(cols, dict):
        raise ana.Error("INVALID_PARAMETER", "leiaute: columns é {campo: coluna}")
    bad = sorted(set(cols) - set(return_files.CARD_FIELDS))
    if bad:
        raise ana.Error("INVALID_PARAMETER", f"leiaute: campo desconhecido {', '.join(bad)} (use {', '.join(return_files.CARD_FIELDS)})")
    out_cols = {}
    for field, col in cols.items():
        if isinstance(col, bool) or not isinstance(col, (str, int)) or (isinstance(col, int) and not 0 <= col < 200):
            raise ana.Error("INVALID_PARAMETER", f"leiaute: a coluna de {field} é um nome ou um número de 0 a 199")
        if isinstance(col, str) and not col.strip():
            if field in return_files.CARD_REQUIRED:
                raise ana.Error("INVALID_PARAMETER", f"leiaute: {field} é obrigatório")
            out_cols[field] = None
            continue
        out_cols[field] = col.strip()[:60] if isinstance(col, str) else col
    if out_cols:
        out["columns"] = out_cols
    return out
