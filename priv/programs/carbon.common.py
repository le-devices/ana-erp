# ana:description Emissões: permissões, rótulos de escopo e categoria e formatação das quantidades
# ana:kind library
"""Spec 071, phase 2 (T-071-05..10). What the programs of the area share: who manages the factors, the names of the
scopes and categories (D4) and the formatting of kg CO2e."""

import datetime
import re
from decimal import Decimal

CATEGORY = {"goods": "Bens comprados", "energy": "Energia elétrica", "fuel": "Combustível próprio",
            "transport": "Transporte contratado"}
SCOPE_OF = {"goods": 3, "energy": 2, "fuel": 1, "transport": 3}
SCOPE = {1: "Escopo 1 — combustível próprio", 2: "Escopo 2 — energia comprada",
         3: "Escopo 3 — fornecedores e transporte"}
BASIS = {"product": "item", "ncm": "NCM", "item_group": "grupo de itens", "transport_mode": "modal de transporte",
         "energy": "energia", "fuel": "combustível"}
PER = {"kg": "por kg", "unit": "por unidade", "brl": "por real", "t_km": "por t·km", "kwh": "por kWh", "l": "por litro"}
PER_OF_BASIS = {"product": ("kg", "unit", "brl"), "ncm": ("kg", "unit", "brl"), "item_group": ("kg", "unit", "brl"),
                "transport_mode": ("t_km",), "energy": ("kwh",), "fuel": ("l",)}


def can_manage():
    return ana.context.role == "admin" or bool(ana.sql_value("SELECT carbon.can_manage($1)", ana.context.user))


def require_manage():
    if not can_manage():
        raise ana.Error("FORBIDDEN", "só o grupo Emissões (carbon) ou administradores mantêm os fatores")


def kg(value):
    """kg CO2e for people: 1.234,5 kg or 12,3 t."""
    if value is None:
        return "—"
    v = Decimal(value)
    if abs(v) >= 1000:
        return _br(v / 1000, 2) + " t"
    return _br(v, 1 if abs(v) >= 10 else 3) + " kg"


def _br(v, places):
    s = f"{float(v):,.{places}f}"
    return s.replace(",", "X").replace(".", ",").replace("X", ".")


# ---------------------------------------------------------------- factors (D1, RF-071-01, CA-071-07)

KEY_RE = {"product": r"^[A-Z0-9_-]{1,30}$", "ncm": r"^[0-9]{2,8}$", "item_group": r"^[A-Z0-9_-]{1,30}$"}


def normalize_key(basis, key):
    key = str(key or "").strip()
    if ":" in key and key.split(":", 1)[0] == basis:          # chosen from the catalog lookup ("fuel:diesel")
        key = key.split(":", 1)[1]
    if basis == "ncm":
        key = re.sub(r"[^0-9]", "", key)
    elif basis in KEY_RE:
        key = key.upper()
    else:
        key = key.lower()
    return key


def create_factor(basis, key, kg_co2e, per, valid_from, source, reason, source_url=None, region=None):
    """A new factor that closes the validity of the one before it (the day before); returns (id, closed id)."""
    if basis not in PER_OF_BASIS:
        raise ana.ParamError(f"fator de {basis}: escolha item, NCM, grupo, modal, energia ou combustível")
    key = normalize_key(basis, key)
    if basis in KEY_RE and not re.match(KEY_RE[basis], key):
        raise ana.ParamError(f"código {key!r} inválido para {BASIS[basis]}")
    if basis not in KEY_RE and not ana.sql_value("SELECT EXISTS (SELECT 1 FROM carbon.factor_key WHERE basis = $1 AND key = $2)",
                                                 basis, key):
        raise ana.ParamError(f"{BASIS[basis]} {key!r} não está no catálogo (veja Emissões → Fatores)")
    if basis == "product" and not ana.sql_value("SELECT EXISTS (SELECT 1 FROM base.product WHERE code = $1)", key):
        raise ana.ParamError(f"item {key} não existe")
    if per not in PER_OF_BASIS[basis]:
        raise ana.ParamError(f"um fator de {BASIS[basis]} é " + " ou ".join(PER[p] for p in PER_OF_BASIS[basis]))
    if kg_co2e < 0:
        raise ana.ParamError("o fator não pode ser negativo")
    source, reason = (source or "").strip(), (reason or "").strip()
    if len(source) < 3 or len(reason) < 3:
        raise ana.ParamError("diga a fonte e o motivo")
    url = (source_url or "").strip() or None
    if url and not re.match(r"^https?://", url):
        raise ana.ParamError("o endereço da fonte começa com https://")
    region = (region or "").strip().upper() or None
    if region and not re.match(r"^[A-Z]{2}$", region):
        raise ana.ParamError("UF com duas letras")
    start = valid_from if isinstance(valid_from, datetime.date) else datetime.date.fromisoformat(str(valid_from)[:10])
    later = ana.sql_one("SELECT id, valid_from FROM carbon.factor WHERE basis = $1 AND key = $2 AND region IS NOT DISTINCT FROM $3 "
                        "AND valid_from >= $4 ORDER BY valid_from LIMIT 1", basis, key, region, start)
    if later:
        raise ana.Error("INVALID_STATE", f"já há um fator a partir de {later['valid_from']:%d/%m/%Y} (nº {later['id']}): "
                                         "escolha uma data posterior")
    closed = ana.sql_value(
        "UPDATE carbon.factor SET valid_to = $4::date - 1 WHERE basis = $1 AND key = $2 AND region IS NOT DISTINCT FROM $3 "
        "AND valid_from < $4 AND (valid_to IS NULL OR valid_to >= $4) RETURNING id", basis, key, region, start)
    fid = ana.sql_value(
        "INSERT INTO carbon.factor (basis, key, kg_co2e, per, region, valid_from, source, source_url, reason, created_by) "
        "VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10) RETURNING id",
        basis, key, kg_co2e, per, region, start, source[:300], url, reason[:500], ana.context.user)
    ana.sql_exec("INSERT INTO carbon.factor_change (kind, factors, note, created_by) VALUES ('adjust', $1, $2, $3)",
                 [fid] + ([closed] if closed else []), reason[:500], ana.context.user)
    return fid, closed, key, start
