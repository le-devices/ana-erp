# ana:description Cria ou atualiza cliente/fornecedor
# ana:exposed yes
# ana:command party
# ana:category Cadastros/Clientes, fornecedores e itens
"""Creates a party (no `id`) or updates an existing one (with `id`)."""

import re

from ana_lib.util import validation as v

_KEEP = object()

PARAMS = {
    "id": {"type": "int", "label": "cadastro (id; vazio = novo)"},
    "kind": {"type": "str", "default": "customer", "label": "tipo", "choices": [["customer", "Cliente"], ["supplier", "Fornecedor"], ["both", "Cliente e fornecedor"]]},
    "name": {"type": "str", "required": True, "label": "nome"},
    "tax_id": {"type": "str", "label": "CNPJ/CPF"},
    "email": {"type": "str", "label": "e-mail"},
    "city": {"type": "str", "label": "cidade"},
    "state": {"type": "str", "label": "UF"},
    "address": {"type": "str", "label": "endereço (rua, número, bairro)"},
    "latitude": {"type": "decimal", "label": "latitude (ex.: -23,5505)"},
    "longitude": {"type": "decimal", "label": "longitude (ex.: -46,6333)"},
    "salesperson": {"type": "str", "label": "vendedor (login) — dono da carteira"},
    "price_group": {"type": "str", "label": "grupo de clientes para preços (ex.: DISTRIBUIDOR)"},
    "supplier_group": {"type": "str", "label": "grupo de fornecedores para certificações (ex.: MADEIRA)"},
    # Spec 043 (D4): fiscal data. Left out by the caller = kept as is (older callers never erase them).
    "country": {"type": "str", "label": "país (código de 2 letras; vazio = BR)"},
    "foreign_id": {"type": "str", "label": "identificação estrangeira (só para estrangeiros)"},
    "state_registration": {"type": "str", "label": "inscrição estadual (ou ISENTO)"},
    "icms_taxpayer": {"type": "str", "label": "contribuinte do ICMS",
                      "choices": [["taxpayer", "Contribuinte"], ["exempt", "Isento"], ["non_taxpayer", "Não contribuinte"]]},
    "municipal_registration": {"type": "str", "label": "inscrição municipal"},
    "tax_regime": {"type": "str", "label": "regime tributário",
                   "choices": [["simples", "Simples Nacional"], ["simples_excess", "Simples Nacional — excesso de sublimite"],
                               ["presumed", "Lucro Presumido"], ["real", "Lucro Real"], ["mei", "MEI"],
                               ["public", "Órgão público"], ["nonprofit", "Entidade sem fins lucrativos"]]},
    "final_consumer": {"type": "bool", "label": "consumidor final"},
}
# Spec 085 (T-085-04): what main returns, as contract — the reader of the contract cannot tell it from the code.
RESULT = {"keys": ["id", "created", "lists"]}
FISCAL = ("country", "foreign_id", "state_registration", "icms_taxpayer", "municipal_registration", "tax_regime",
          "final_consumer")
BASE_COLUMNS = ["kind", "name", "tax_id", "email", "city", "state", "address", "latitude", "longitude"]
# The only columns the INSERT and the UPDATE below may name: they are built from this code, never from the caller.
COLUMNS = frozenset(BASE_COLUMNS) | frozenset(FISCAL) | {"price_group", "supplier_group"}


def main(name, kind="customer", id=None, tax_id=None, email=None, city=None, state=None, address=None, latitude=None,
         longitude=None, salesperson=None, country=_KEEP, foreign_id=_KEEP, state_registration=_KEEP, icms_taxpayer=_KEEP,
         municipal_registration=_KEEP, tax_regime=_KEEP, final_consumer=_KEEP, price_group=_KEEP,
         supplier_group=_KEEP):
    v.require(kind in ("customer", "supplier", "both"), "INVALID_KIND", f"tipo inválido: {kind}")
    v.require(2 <= len(name.strip()) <= 200, "INVALID_NAME", "nome deve ter de 2 a 200 caracteres")
    lat, lon = v.coordinates(latitude, longitude)       # spec 032
    salesperson = (salesperson or "").strip() or None
    # Spec 009 (D10): the salesperson owns the customer's portfolio; it must be an active person.
    v.require(salesperson is None or ana.sql_value("SELECT bpm.user_exists($1)", salesperson),
              "USER_NOT_FOUND", f"vendedor {salesperson} não é um usuário ativo")
    fiscal = {k: val for k, val in zip(FISCAL, (country, foreign_id, state_registration, icms_taxpayer, municipal_registration,
                                                 tax_regime, final_consumer)) if val is not _KEEP}
    for k in ("country", "foreign_id", "state_registration", "icms_taxpayer", "municipal_registration", "tax_regime"):
        if k in fiscal:
            fiscal[k] = (str(fiscal[k]).strip() or None) if fiscal[k] is not None else None
    if "country" in fiscal:
        fiscal["country"] = (fiscal["country"] or "BR").upper()
        v.require(len(fiscal["country"]) == 2 and fiscal["country"].isalpha(), "INVALID_COUNTRY", "país: use o código de 2 letras (BR, US…)")
    v.require(fiscal.get("icms_taxpayer") in (None, "taxpayer", "exempt", "non_taxpayer"), "INVALID_PARAMETER",
              "contribuinte do ICMS: contribuinte, isento ou não contribuinte")
    v.require(fiscal.get("tax_regime") in [None] + [r[0] for r in PARAMS["tax_regime"]["choices"]], "INVALID_PARAMETER",
              "regime tributário inválido")
    # Spec 078: the customers' group the price rules may name ("distribuidor", "varejo").
    if price_group is not _KEEP:
        fiscal["price_group"] = (str(price_group).strip().upper() or None) if price_group is not None else None
        v.require(fiscal["price_group"] is None or re.fullmatch(r"[A-Z0-9_-]{1,30}", fiscal["price_group"]), "INVALID_PARAMETER",
                  "grupo de clientes: letras maiúsculas, números, _ ou - (até 30)")
    # Spec 071 (D6): the suppliers' group the certification policy may name ("fornecedor de madeira exige DOF").
    if supplier_group is not _KEEP:
        fiscal["supplier_group"] = (str(supplier_group).strip().upper() or None) if supplier_group is not None else None
        v.require(fiscal["supplier_group"] is None or re.fullmatch(r"[A-Z0-9_-]{1,30}", fiscal["supplier_group"]),
                  "INVALID_PARAMETER", "grupo de fornecedores: letras maiúsculas, números, _ ou - (até 30)")
    # The database checks and formats the document, the registration and their coherence (spec 043, D1).
    cols = BASE_COLUMNS + sorted(fiscal)
    if not set(cols) <= COLUMNS:                     # 21c6l: a column name never comes from outside this code
        raise ana.Error("INVALID_PARAMETER", "campo desconhecido no cadastro")
    vals = [kind, name.strip(), tax_id, v.email(email), city, v.state(state), (address or "").strip() or None, lat, lon] + \
        [fiscal[c] for c in sorted(fiscal)]
    if id is None:
        # ana:lint-ok dynamic_sql — column names only from COLUMNS (checked above); every value goes as $n
        new_id = ana.sql_value(
            f"INSERT INTO base.party ({', '.join(cols)}, salesperson) "
            f"VALUES ({', '.join(f'${i + 1}' for i in range(len(cols) + 1))}) RETURNING id", *vals, salesperson)
        ana.log(f"parte {new_id} criada")
        lists = None
        if kind in ("supplier", "both") and tax_id:
            lists = _check_lists(new_id)
        return {"id": new_id, "created": True, **({"lists": lists} if lists is not None else {})}
    sets = ", ".join(f"{c} = ${i + 1}" for i, c in enumerate(cols))
    # ana:lint-ok dynamic_sql — column names only from COLUMNS (checked above); every value goes as $n
    n = ana.sql_exec(f"UPDATE base.party SET {sets}, salesperson = COALESCE(${len(cols) + 1}, salesperson) "
                     f"WHERE id = ${len(cols) + 2}", *vals, salesperson, id)
    v.require(n == 1, "PARTY_NOT_FOUND", f"parte {id} não existe")
    return {"id": id, "created": False}


def _check_lists(party_id):
    """Spec 071 (D9): a new supplier is compared with the public restrictive lists right away. A list down or a user
    without access to the check never stops the record: the scheduled routine checks it later."""
    if not ana.sql_value("SELECT EXISTS (SELECT 1 FROM supplier.list_source WHERE active)"):
        return None
    try:
        with ana.savepoint():
            r = ana.call("supplier.list_check", supplier=party_id)
        return {"hits": r.get("hits", []), "failed": [f.get("lista") or f.get("name") for f in r.get("failed", [])]}
    except ana.Error as e:
        ana.log(f"consulta às listas públicas fica para a rotina agendada: {e.code}")
        return {"hits": [], "deferred": e.code}
