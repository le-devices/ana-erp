# ana:description Legislação vigiada: esquema, instruções e validação da leitura da norma por modelo de linguagem
# ana:kind library
"""The reading of a norm by a language model (spec 070, D5, T-070-07) — no database here, tested on its own.

    schema = extraction.SCHEMA                              # what the model may answer, nothing else
    text = extraction.instructions(rules, tables)           # the task, with the rules and tables that may change
    suggestion = extraction.validate(data, rules, tables)   # the answer checked again; SuggestionError otherwise

The norm is untrusted data (RNF-070-01): it goes in a marked block, the model has no tools, and its answer is only a
structured suggestion validated here against the rules and tables the company really has. Nothing it says is executed:
a person reads the suggestion and applies it (becoming who filled the proposal), and another person approves.
"""

import datetime
import re
from decimal import Decimal, InvalidOperation

from ana_lib.tax import formula as fx

MAX_RULES, MAX_TABLES = 10, 20
EXPRESSION_MAX, TEXT_MAX, KEY_MAX = 500, 1000, 60
DOCUMENT_MAX = 60_000
# A formula of spec 049 is arithmetic over names: digits, names, operators, parentheses and quoted codes — never more.
EXPRESSION = re.compile(r"^[0-9A-Za-z_.,+\-*/()<>=!%&|?: '\"\[\]]+$")

SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["valid_from", "confidence", "summary", "quote", "rules", "tables"],
    "properties": {
        "valid_from": {"type": "string", "description": "início da vigência da norma (AAAA-MM-DD); vazio se o texto não diz"},
        "confidence": {"type": "string", "enum": ["low", "medium", "high"]},
        "summary": {"type": "string", "description": "o que a norma muda, em uma ou duas frases"},
        "quote": {"type": "string", "description": "a frase do documento que sustenta a mudança, copiada"},
        "rules": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["rule", "formula", "expression"],
            "properties": {"rule": {"type": "integer"}, "formula": {"type": "string"}, "expression": {"type": "string"}}}},
        "tables": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["table_name", "key", "value"],
            "properties": {"table_name": {"type": "string"}, "key": {"type": "string"}, "value": {"type": "string"}}}},
    },
}


class SuggestionError(Exception):
    """The model's answer does not fit the schema or names what the company does not have."""


def instructions(rules, tables):
    """The task. `rules`: [{id, tax, name, valid_from, formulas: [[name, expression]]}] in force; `tables`:
    {table_name: [[key, value], ...]} in force — the only things a suggestion may change."""
    lines = ["Leia a norma e diga, no esquema da resposta, o que ela muda no cálculo de impostos da empresa:",
             "- valid_from: a data em que a mudança passa a valer (não a data da publicação, se forem diferentes);",
             "- rules: para cada regra abaixo cuja fórmula muda, o id da regra, o nome da fórmula e a nova expressão "
             "(mesma linguagem das fórmulas atuais; alíquota como fração, 19,5% = 0.195);",
             "- tables: para cada linha de tabela abaixo cujo valor muda, a tabela, a chave e o novo valor;",
             "- só regras e tabelas desta lista; se a norma não muda nenhuma delas, deixe rules e tables vazias;",
             "- confidence: high só quando o texto diz claramente o valor e a data.", "", "Regras em vigor:"]
    for r in rules:
        f = "; ".join(f"{n} = {e}" for n, e in r["formulas"])
        lines.append(f"- regra {r['id']} — {r['tax']} — {r['name']} (desde {r['valid_from']}): {f}")
    if not rules:
        lines.append("- (nenhuma)")
    lines += ["", "Tabelas em vigor (chave = valor):"]
    for name, rows in sorted(tables.items()):
        lines.append(f"- {name}: " + ", ".join(f"{k} = {v}" for k, v in rows))
    if not tables:
        lines.append("- (nenhuma)")
    return "\n".join(lines)


def _text(v, limit, what):
    if not isinstance(v, str):
        raise SuggestionError(f"{what}: esperado texto")
    return re.sub(r"\s+", " ", v).strip()[:limit]


def _number(v, what):
    s = str(v).strip().replace(" ", "")
    if re.fullmatch(r"-?\d{1,3}(\.\d{3})+,\d+", s):
        s = s.replace(".", "")
    s = s.replace(",", ".")
    try:
        d = Decimal(s)
    except InvalidOperation:
        raise SuggestionError(f"{what}: {v!r} não é número") from None
    if not d.is_finite():
        raise SuggestionError(f"{what}: {v!r} não é número")
    return d


def _exact(obj, keys, what):
    if not isinstance(obj, dict):
        raise SuggestionError(f"{what}: esperado objeto")
    extra = set(obj) - set(keys)
    if extra:
        raise SuggestionError(f"{what}: campo a mais {sorted(extra)}")
    missing = set(keys) - set(obj)
    if missing:
        raise SuggestionError(f"{what}: falta {sorted(missing)}")


def validate(data, rules, tables, today=None):
    """The answer as a suggestion of the proposal: {valid_from, confidence, summary, quote, rules: [{rule, formulas}],
    tables: [{table_name, key, value}], notes}. A change that names a rule, formula or table the company does not have
    is refused as a whole (the model read something else); a wrong type, too."""
    today = today or datetime.date.today()
    _exact(data, SCHEMA["required"], "resposta")
    day = None
    raw_day = _text(data["valid_from"], 20, "valid_from")
    if raw_day:
        try:
            day = datetime.date.fromisoformat(raw_day)
        except ValueError:
            raise SuggestionError(f"valid_from: {raw_day!r} não é data AAAA-MM-DD") from None
        if not (today - datetime.timedelta(days=3660) <= day <= today + datetime.timedelta(days=3660)):
            raise SuggestionError(f"valid_from: {day} fora de dez anos")
    if data["confidence"] not in ("low", "medium", "high"):
        raise SuggestionError("confidence: low, medium ou high")
    if not isinstance(data["rules"], list) or not isinstance(data["tables"], list):
        raise SuggestionError("rules e tables: listas")
    if len(data["rules"]) > MAX_RULES or len(data["tables"]) > MAX_TABLES:
        raise SuggestionError("mudanças demais para uma norma")
    by_id = {int(r["id"]): r for r in rules}
    changes = {}
    for i, c in enumerate(data["rules"]):
        _exact(c, ("rule", "formula", "expression"), f"rules[{i}]")
        if not isinstance(c["rule"], int) or isinstance(c["rule"], bool):
            raise SuggestionError(f"rules[{i}].rule: esperado número")
        r = by_id.get(c["rule"])
        if r is None:
            raise SuggestionError(f"rules[{i}]: a regra {c['rule']} não está entre as regras em vigor oferecidas")
        name = _text(c["formula"], 60, f"rules[{i}].formula")
        if name not in {n for n, _ in r["formulas"]}:
            raise SuggestionError(f"rules[{i}]: a regra {r['id']} não tem a fórmula {name!r}")
        expr = _text(c["expression"], EXPRESSION_MAX + 1, f"rules[{i}].expression")
        if not expr or len(expr) > EXPRESSION_MAX or not EXPRESSION.match(expr):
            raise SuggestionError(f"rules[{i}].expression: expressão vazia, longa ou com caracteres fora das fórmulas")
        expr = re.sub(r"(?<=\d),(?=\d)", ".", expr)
        if day is None or day <= _date(r["valid_from"]):
            raise SuggestionError(f"rules[{i}]: a vigência da norma precisa ser posterior à da regra {r['id']}")
        changes.setdefault(r["id"], {})[name] = expr
    for rid, new in changes.items():                  # the rule with the new formulas still compiles (spec 049)
        merged = [[n, new.get(n, e)] for n, e in by_id[rid]["formulas"]]
        try:
            fx.validate(merged)
        except fx.FormulaError as e:
            raise SuggestionError(f"regra {rid}: {e.text()}") from None
    out_tables, seen = [], set()
    for i, t in enumerate(data["tables"]):
        _exact(t, ("table_name", "key", "value"), f"tables[{i}]")
        name = _text(t["table_name"], 80, f"tables[{i}].table_name")
        key = _text(t["key"], KEY_MAX + 1, f"tables[{i}].key")
        if name not in tables:
            raise SuggestionError(f"tables[{i}]: a tabela {name!r} não está entre as oferecidas")
        if not key or len(key) > KEY_MAX:
            raise SuggestionError(f"tables[{i}].key: chave vazia ou longa")
        if (name, key) in seen:
            raise SuggestionError(f"tables[{i}]: {name}/{key} repetida")
        seen.add((name, key))
        if day is None:
            raise SuggestionError(f"tables[{i}]: sem a vigência da norma não há linha nova de tabela")
        out_tables.append({"table_name": name, "key": key, "value": str(_number(t["value"], f"tables[{i}].value"))})
    return {"valid_from": day.isoformat() if day else None, "confidence": data["confidence"],
            "summary": _text(data["summary"], TEXT_MAX, "summary"), "quote": _text(data["quote"], TEXT_MAX, "quote"),
            "rules": [{"rule": rid, "formulas": [[n, e] for n, e in sorted(f.items())]} for rid, f in changes.items()],
            "tables": out_tables}


def _date(v):
    return v if isinstance(v, datetime.date) else datetime.date.fromisoformat(str(v)[:10])


def document(text):
    """The text sent to the model: the whole norm up to a limit (the tax officer still has the proof)."""
    t = str(text or "")
    return t if len(t) <= DOCUMENT_MAX else t[:DOCUMENT_MAX] + "\n[… texto cortado]"
