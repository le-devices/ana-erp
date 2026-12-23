#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The public contract of ANA, read from the code (spec 085, D1, D9, RF-085-01..03). Standard library only.

    scripts/contract.py write                writes contract/*.json of the code surfaces (routes, routines, libraries,
                                             programming API) — run it after changing any of them
    scripts/contract.py write-db --psql CMD  writes contract/schema.json from a database with every migration applied
                                             (CMD runs psql and reads SQL from stdin, e.g. "docker exec -i db psql -U ana
                                             -d ana"); scripts/check-local.sh does it on its throwaway database
    scripts/contract.py check                compares the code with contract/: prints each difference classified by D3
                                             (acréscimo, compatível, quebra) and fails when the snapshot is stale

What is the contract (D1) and what is not (screen layout, message texts, key order, the experimental) is in the spec.
Before the first stable version (contract/meta.json "stable": null) a break only warns (D2); a stale snapshot always
fails, so that the 1.0 starts from a faithful one. A break of a stable version needs its entry in breaks.md (D4).
"""

import ast
import inspect
import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONTRACT = os.path.join(ROOT, "contract")
BREAKS = os.path.join(ROOT, "specs", "085-backward-compatibility", "breaks.md")
CODE_SURFACES = ("routes", "routines", "libraries", "programming")
DB_SURFACES = ("schema",)

# The program headers that are contract (D1.2): who may run it and how it is called. Description, category, menu,
# confirmation text and indicator are how the screens show it (not contract, D1). A header the core reads that is in
# neither list fails the inventory: someone has to decide.
CONTRACT_HEADERS = ("kind", "exposed", "portal", "public", "role", "command", "read_only", "restricted")
SCREEN_HEADERS = ("description", "category", "menu", "confirm", "indicator")
# What a parameter promises (D3): its type, whether it is required, its default, the values and limits it accepts.
PARAM_KEYS = ("type", "required", "default", "choices", "min", "max", "min_length", "max_length", "pattern")
# What a program declares at module level and the runtime or the catalog reads (L-066: never a helper's name).
DECLARATIONS = ("PARAMS", "RESULT", "TESTS", "NEXT", "check", "main")
# Who may call a route, from the most open to the most closed (tests/security/surface.py).
LEVELS = ("public", "internal", "session", "portal", "user", "rpc", "developer", "admin", "team")
ROLES = ("user", "developer", "admin")


class ContractError(Exception):
    pass


# ---------------------------------------------------------------- the code surfaces
def read_routes(root=ROOT):
    """Every route with who may call it (spec 084's inventory and cases): {"METHOD /path": level or null}."""
    sys.path.insert(0, os.path.join(root, "tests", "security"))
    import surface
    cases = json.load(open(os.path.join(root, "tests", "security", "cases", "routes.json"), encoding="utf-8"))
    level = {}
    for name in LEVELS:
        for key in cases.get(name) or []:
            level[key] = name
    return {r["key"]: level.get(r["key"]) for r in surface.routes(root)}


def _literal(node):
    try:
        return ast.literal_eval(node)
    except (ValueError, TypeError, SyntaxError, MemoryError, RecursionError):
        return None


def _headers(source):
    out = {}
    for line in source.split("\n"):
        m = re.match(r"^#\s*ana:([a-z_]+)\s+(.*)$", line)
        if not m:
            if line.strip() and not line.startswith("#"):
                break
            continue
        out[m.group(1)] = m.group(2).strip()
    return out


def _param(spec):
    out = {}
    for k in PARAM_KEYS:
        if k not in spec:
            continue
        v = spec[k]
        if k == "choices" and isinstance(v, (list, tuple)):
            v = sorted(str(c[0] if isinstance(c, (list, tuple)) and c else c) for c in v)
        if k == "required":
            v = bool(v)
        out[k] = v if isinstance(v, (str, int, float, bool, list, type(None))) else repr(v)
    out.setdefault("type", "str")
    out.setdefault("required", False)
    return out


def _error_codes(tree):
    """Codes raised with ana.Error("CODE", …) or the validation helper require(cond, "CODE", …)."""
    codes = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
        args = node.args
        if name == "Error" and args and isinstance(args[0], ast.Constant) and isinstance(args[0].value, str):
            codes.add(args[0].value)
        elif name == "require" and len(args) >= 2 and isinstance(args[1], ast.Constant) and isinstance(args[1].value, str):
            codes.add(args[1].value)
        elif name == "ParamError":
            codes.add("INVALID_PARAMETER")
    return sorted(c for c in codes if re.fullmatch(r"[A-Z][A-Z0-9_]*", c))


def _inner_returns(main):
    """The returns of the functions nested in main (ast.walk goes into them): not main's result."""
    nested = [n for n in ast.walk(main) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)) and n is not main]
    return {id(r) for f in nested for r in ast.walk(f) if isinstance(r, ast.Return)}


SELECT_ITEM = re.compile(r"^(?:[a-z_][a-z0-9_]*\.)?([a-z_][a-z0-9_]*)$|\s+AS\s+([a-z_][a-z0-9_]*)$", re.I)


def _select_columns(sql):
    """The names a literal SELECT gives its columns, when each item is a column or has an alias; None otherwise."""
    m = re.match(r"^\s*SELECT\s+(?:DISTINCT\s+)?(.*?)\s+FROM\s", sql, re.I | re.S)
    if not m:
        return None
    items, depth, cur = [], 0, ""
    for ch in m.group(1):
        depth += (ch == "(") - (ch == ")")
        if ch == "," and depth == 0:
            items.append(cur)
            cur = ""
        else:
            cur += ch
    items.append(cur)
    names = []
    for item in (x.strip() for x in items):
        hit = SELECT_ITEM.search(item)
        if not hit:
            return None
        names.append((hit.group(1) or hit.group(2)).lower())
    return set(names)


def _sql_text(node):
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left, right = _sql_text(node.left), _sql_text(node.right)
        return left + right if left is not None and right is not None else None
    return None


def _merge(shapes):
    if not shapes or any(x is None for x in shapes) or len({next(iter(x)) for x in shapes}) > 1:
        return None
    form = next(iter(shapes[0]))
    return {form: sorted(set().union(*(x[form] for x in shapes)))}


class Shapes:
    """What a function returns (D1.2): {"keys": […]} for a dict, {"rows": […]} for a list of dicts. Follows only what is
    certain to follow: names the function assigned, the program's own functions, functions of the product libraries
    (ana_lib), dicts with ** of a known dict, if/else of one shape and ana.sql/sql_one on a literal SELECT whose
    columns all have names. Anything else is unknown (None): the routine declares RESULT (T-085-04)."""

    def __init__(self, trees):
        self.trees = trees                          # program name → ast.Module
        self.memo = {}

    def imports(self, program):
        out = {}
        for node in ast.walk(self.trees[program]):
            if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("ana_lib"):
                for alias in node.names:
                    lib = alias.name if node.module == "ana_lib" else node.module[len("ana_lib."):] + "." + alias.name
                    out[alias.asname or alias.name] = lib
        return out

    def function(self, program, name):
        tree = self.trees.get(program)
        return next((n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == name), None) if tree else None

    def constant(self, program, name):
        for n in self.trees[program].body:
            if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == name for t in n.targets):
                return _literal(n.value)
        return None

    def returns(self, program, fn, depth=0):
        key = (program, fn.name)
        if key in self.memo:
            return self.memo[key]
        self.memo[key] = None                       # a recursive call is unknown
        if depth > 6:
            return None
        inner = _inner_returns(fn)
        assigned = {}
        for node in ast.walk(fn):
            if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                assigned.setdefault(node.targets[0].id, []).append(node.value)
        shapes = [self.shape(program, node.value, assigned, depth) for node in ast.walk(fn)
                  if isinstance(node, ast.Return) and id(node) not in inner
                  and not (node.value is None or (isinstance(node.value, ast.Constant) and node.value.value is None))]
        self.memo[key] = _merge(shapes)
        return self.memo[key]

    def shape(self, program, node, assigned, depth):
        if isinstance(node, ast.Dict):
            keys = set()
            for k, v in zip(node.keys, node.values):
                if k is None:                       # {**other, …}
                    sub = self.shape(program, v, assigned, depth)
                    if not (sub and "keys" in sub):
                        return None
                    keys |= set(sub["keys"])
                elif isinstance(k, ast.Constant) and isinstance(k.value, str):
                    keys.add(k.value)
                else:
                    return None
            return {"keys": sorted(keys)} if keys else None
        if isinstance(node, ast.DictComp) and len(node.generators) == 1 and isinstance(node.generators[0].iter, ast.Name):
            names = self.constant(program, node.generators[0].iter.id)
            if isinstance(names, (list, tuple)) and names and all(isinstance(x, str) for x in names) and \
                    isinstance(node.key, ast.Name) and node.key.id == getattr(node.generators[0].target, "id", None):
                return {"keys": sorted(names)}
            return None
        if isinstance(node, ast.ListComp):
            sub = self.shape(program, node.elt, assigned, depth)
            return {"rows": sub["keys"]} if sub and "keys" in sub else None
        if isinstance(node, ast.List) and node.elts:
            merged = _merge([self.shape(program, e, assigned, depth) for e in node.elts])
            return {"rows": merged["keys"]} if merged and "keys" in merged else None
        if isinstance(node, ast.IfExp):
            return _merge([self.shape(program, node.body, assigned, depth), self.shape(program, node.orelse, assigned, depth)])
        if isinstance(node, ast.Name) and assigned.get(node.id):
            values = assigned.pop(node.id)          # a name is followed once: no cycles
            try:
                return _merge([self.shape(program, v, assigned, depth) for v in values])
            finally:
                assigned[node.id] = values
        if isinstance(node, ast.Call):
            f = node.func
            if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and f.value.id == "ana" and f.attr in ("sql", "sql_one"):
                cols = _select_columns(_sql_text(node.args[0]) or "") if node.args else None
                return {"rows" if f.attr == "sql" else "keys": sorted(cols)} if cols else None
            if isinstance(f, ast.Name):
                local = self.function(program, f.id)
                return self.returns(program, local, depth + 1) if local else None
            if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name):
                lib = self.imports(program).get(f.value.id)
                target = self.function(lib, f.attr) if lib in self.trees else None
                return self.returns(lib, target, depth + 1) if target else None
        return None


def _signature(fn):
    a = fn.args
    pos = a.posonlyargs + a.args
    required = [x.arg for x in pos[:len(pos) - len(a.defaults)]]
    optional = [x.arg for x in pos[len(pos) - len(a.defaults):]]
    required += [x.arg for x, d in zip(a.kwonlyargs, a.kw_defaults) if d is None]
    optional += [x.arg for x, d in zip(a.kwonlyargs, a.kw_defaults) if d is not None]
    return {"required": required, "optional": sorted(optional), "varargs": bool(a.vararg), "kwargs": bool(a.kwarg)}


def read_programs(root=ROOT):
    """(routines, libraries) of the product, read from priv/programs without running anything."""
    routines, libraries = {}, {}
    folder = os.path.join(root, "priv", "programs")
    trees = {f[:-3]: ast.parse(open(os.path.join(folder, f), encoding="utf-8").read(), f)
             for f in os.listdir(folder) if f.endswith(".py")}
    shapes = Shapes(trees)
    for file in sorted(os.listdir(folder)):
        if not file.endswith(".py"):
            continue
        name = file[:-3]
        source = open(os.path.join(folder, file), encoding="utf-8").read()
        tree = ast.parse(source, file)
        headers = _headers(source)
        unknown = set(headers) - set(CONTRACT_HEADERS) - set(SCREEN_HEADERS)
        if unknown:
            raise ContractError(f"{file}: cabeçalho {', '.join(sorted(unknown))} fora do inventário — decida se é "
                                "contrato (CONTRACT_HEADERS) ou só da tela (SCREEN_HEADERS) em scripts/contract.py")
        if headers.get("kind") == "library":
            libraries[name] = {"functions": {n.name: _signature(n) for n in tree.body
                                             if isinstance(n, ast.FunctionDef) and not n.name.startswith("_")},
                               "errors": _error_codes(tree)}
            continue
        params, main, declared = {}, None, None
        for node in tree.body:
            if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "RESULT" for t in node.targets):
                declared = _literal(node.value)
                if not (isinstance(declared, dict) and len(declared) == 1 and set(declared) <= {"keys", "rows", "value"}):
                    raise ContractError(f"{file}: RESULT deve ser {{\"keys\": […]}}, {{\"rows\": […]}} ou {{\"value\": \"tipo\"}}")
                declared = {k: sorted(v) if isinstance(v, list) else v for k, v in declared.items()}
            if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "PARAMS" for t in node.targets):
                decl = _literal(node.value)
                if not isinstance(decl, dict):
                    raise ContractError(f"{file}: PARAMS deve ser um literal")
                params = {k: _param(v or {}) for k, v in decl.items()}
            if isinstance(node, ast.FunctionDef) and node.name == "main":
                main = node
        routines[name] = {"headers": {k: headers[k] for k in CONTRACT_HEADERS if k in headers and k != "kind"},
                          "params": params, "errors": _error_codes(tree),
                          "result": declared if declared is not None or not main else shapes.returns(name, main)}
    return routines, libraries


def read_programming(root=ROOT):
    """The programming API (D1.3): the members of the `ana` module with their signatures, the context's fields, the
    parameter types and the program headers."""
    sys.path.insert(0, os.path.join(root, "priv", "python"))
    import ana_runtime as rt

    class Quiet:
        def __getattr__(self, _):
            return lambda *a, **k: None
    m = rt.make_ana_module(Quiet(), Quiet(), rt.Context({}))
    members = {}
    for name in sorted(dir(m)):
        if name.startswith("_"):
            continue
        v = getattr(m, name)
        if inspect.isclass(v):
            members[name] = {"kind": "class", "methods": _methods(v)}
        elif callable(v):
            members[name] = {"kind": "function", "signature": _sig(v)}
        else:
            members[name] = {"kind": "object", "methods": _methods(type(v)),
                             "fields": sorted(k for k in vars(v) if not k.startswith("_")) if hasattr(v, "__dict__") else []}
    return {"ana": members, "param_types": sorted(rt.PARAM_TYPES), "headers": sorted(CONTRACT_HEADERS + SCREEN_HEADERS),
            "declarations": list(DECLARATIONS)}


def _sig(fn):
    try:
        s = inspect.signature(fn)
    except (TypeError, ValueError):
        return None
    out = {"required": [], "optional": [], "varargs": False, "kwargs": False}
    for p in s.parameters.values():
        if p.name == "self":
            continue
        if p.kind == p.VAR_POSITIONAL:
            out["varargs"] = True
        elif p.kind == p.VAR_KEYWORD:
            out["kwargs"] = True
        elif p.default is p.empty:
            out["required"].append(p.name)
        else:
            out["optional"].append(p.name)
    out["optional"].sort()
    return out


def _methods(cls):
    return {n: _sig(f) for n, f in sorted(vars(cls).items())
            if not n.startswith("_") and callable(f) and not inspect.isclass(f)} | (
        {"__init__": _sig(cls.__init__)} if "__init__" in vars(cls) else {})


def writing_routines(root=ROOT):
    """The routines that write (D1.2, spec 056's catalog): by themselves, or through the library functions, programs and
    database functions they use — the same walk as ana_system.writing_programs(), with the database functions that
    write taken from the database snapshot."""
    sys.path.insert(0, os.path.join(root, "priv", "python"))
    import ana_runtime as rt
    folder = os.path.join(root, "priv", "programs")
    kind, writing, edges = {}, set(), []
    for file in sorted(os.listdir(folder)):
        if not file.endswith(".py"):
            continue
        name, source = file[:-3], open(os.path.join(folder, file), encoding="utf-8").read()
        kind[name] = "library" if _headers(source).get("kind") == "library" else "program"
        w, uses = rt.program_effects(ast.parse(source, file))
        if kind[name] == "program" and w:
            writing.add(name)
        if kind[name] == "library":
            writing |= {f"{name}:{f}" for f in w}
        edges += [(name, u.split(">", 1)[0], u.split(">", 1)[1]) for u in uses]
    writing |= {"db:" + f for f in ((load("schema", root) or {}).get("writing_functions") or [])}
    grew = True
    while grew:
        grew = False
        for name, src, dst in edges:
            ref = f"{name}:{src}" if kind.get(name) == "library" else name
            if dst in writing and ref not in writing:
                writing.add(ref)
                grew = True
    return {n for n in writing if ":" not in n and kind.get(n) == "program"}


def code_surfaces(root=ROOT):
    routines, libraries = read_programs(root)
    writes = writing_routines(root)
    for name, r in routines.items():
        r["writes"] = name in writes
    return {"routes": read_routes(root), "routines": routines, "libraries": libraries, "programming": read_programming(root)}


# ---------------------------------------------------------------- the database surface (D1.5, D1.6)
SCHEMA_SQL = r"""
SELECT json_build_object(
  'columns', (SELECT json_object_agg(t, cols ORDER BY t) FROM (
      SELECT n.nspname || '.' || c.relname AS t,
             json_object_agg(a.attname, format_type(a.atttypid, a.atttypmod) || CASE WHEN a.attnotnull THEN ' not null' ELSE '' END
                             ORDER BY a.attname) AS cols
        FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
        JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped
       WHERE c.relkind IN ('r', 'v', 'm', 'p') AND n.nspname NOT IN ('pg_catalog', 'information_schema', 'ana_system')
         AND n.nspname NOT LIKE 'pg\_%' AND n.nspname NOT LIKE 'citus%'
         AND has_table_privilege('ana_read', c.oid, 'SELECT')
       GROUP BY 1) x),
  'values', (SELECT json_object_agg(k, v ORDER BY k) FROM (
      SELECT n.nspname || '.' || c.relname || '.' || a.attname AS k,
             json_agg(DISTINCT m[1] ORDER BY m[1]) AS v
        FROM pg_constraint k2 JOIN pg_class c ON c.oid = k2.conrelid JOIN pg_namespace n ON n.oid = c.relnamespace
        JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum = k2.conkey[1]
        CROSS JOIN LATERAL regexp_matches(pg_get_constraintdef(k2.oid), '''([^'']*)''', 'g') m
       WHERE k2.contype = 'c' AND cardinality(k2.conkey) = 1 AND n.nspname NOT IN ('ana_system', 'pg_catalog')
         AND n.nspname NOT LIKE 'citus%'
         AND pg_get_constraintdef(k2.oid) ~ '(= ANY \(ARRAY\[|IN \()'
       GROUP BY 1) y),
  'writing_functions', (SELECT json_agg(DISTINCT n.nspname || '.' || f.proname ORDER BY n.nspname || '.' || f.proname)
        FROM pg_proc f JOIN pg_namespace n ON n.oid = f.pronamespace
       WHERE n.nspname NOT IN ('pg_catalog', 'information_schema') AND f.provolatile = 'v'
         AND f.prosrc ~* '\m(insert\s+into|update\s+\S+\s+set|delete\s+from|merge\s+into)'),
  'watchable', (SELECT json_object_agg(entity, fields ORDER BY entity) FROM (
      SELECT entity, json_agg(field ORDER BY field) AS fields FROM automation.watchable WHERE NOT custom GROUP BY entity) z));
"""


def db_surfaces(psql):
    """The tables and columns programs read (role ana_read, D1.6); the values each column's CHECK accepts in the business
    schemas — the kinds of what users save, rules and conditions included (D1.5); and what a rule can watch change
    (spec 068: entity → fields, D1.4)."""
    out = subprocess.run(psql + " -X -q -A -t -v ON_ERROR_STOP=1", shell=True, input=SCHEMA_SQL, capture_output=True,
                         text=True, check=False)
    if out.returncode != 0:
        raise ContractError("psql falhou: " + out.stderr.strip()[-500:])
    schema = json.loads(out.stdout)
    schema["migration"] = last_migration()
    return {"schema": schema}


def last_migration(root=ROOT):
    """The newest migration the database snapshot was taken with: a newer one means the snapshot is stale."""
    return sorted(f[:-4] for f in os.listdir(os.path.join(root, "priv", "migrations")) if f.endswith(".sql"))[-1]


# ---------------------------------------------------------------- compare (D3) and the break register (D4)
def compare(old, new, surface):
    """[(kind, item, rule)] with kind in "acréscimo", "compatível", "quebra"; rule = the line of D3 a break breaks."""
    out = []

    def add(kind, item, rule=""):
        out.append((kind, item, rule))
    if surface == "routes":
        for k in sorted(set(old) - set(new)):
            add("quebra", f"rota {k}", "remover ou renomear item do contrato")
        for k in sorted(set(new) - set(old)):
            add("acréscimo", f"rota {k}")
        for k in sorted(set(old) & set(new)):
            if old[k] != new[k]:
                a, b = (LEVELS.index(x) if x in LEVELS else len(LEVELS) for x in (old[k], new[k]))
                add("quebra" if b > a else "compatível", f"rota {k}: acesso {old[k]} → {new[k]}",
                    "recusar o que antes era aceito" if b > a else "")
    elif surface == "routines":
        for k in sorted(set(old) - set(new)):
            add("quebra", f"rotina {k}", "remover ou renomear item do contrato")
        for k in sorted(set(new) - set(old)):
            add("acréscimo", f"rotina {k}")
        for k in sorted(set(old) & set(new)):
            out += _routine(k, old[k], new[k])
    elif surface == "libraries":
        for k in sorted(set(old) - set(new)):
            add("quebra", f"biblioteca {k}", "remover ou renomear item do contrato")
        for k in sorted(set(new) - set(old)):
            add("acréscimo", f"biblioteca {k}")
        for k in sorted(set(old) & set(new)):
            out += _functions(f"biblioteca {k}", old[k]["functions"], new[k]["functions"])
            out += _codes(f"biblioteca {k}", old[k]["errors"], new[k]["errors"])
    elif surface == "programming":
        o, n = old.get("ana", {}), new.get("ana", {})
        for k in sorted(set(o) - set(n)):
            add("quebra", f"ana.{k}", "remover ou renomear item do contrato")
        for k in sorted(set(n) - set(o)):
            add("acréscimo", f"ana.{k}")
        for k in sorted(set(o) & set(n)):
            if o[k].get("kind") != n[k].get("kind"):
                add("quebra", f"ana.{k}: {o[k].get('kind')} → {n[k].get('kind')}", "mudar tipo ou significado")
            elif "signature" in o[k]:
                out += _call(f"ana.{k}", o[k]["signature"], n[k]["signature"])
            else:
                out += _functions(f"ana.{k}", o[k].get("methods", {}), n[k].get("methods", {}))
                for f in sorted(set(o[k].get("fields", [])) - set(n[k].get("fields", []))):
                    add("quebra", f"ana.{k}.{f}", "remover ou renomear item do contrato")
                for f in sorted(set(n[k].get("fields", [])) - set(o[k].get("fields", []))):
                    add("acréscimo", f"ana.{k}.{f}")
        for key, what in (("param_types", "tipo de parâmetro"), ("headers", "cabeçalho"), ("declarations", "declaração")):
            for k in sorted(set(old.get(key, [])) - set(new.get(key, []))):
                add("quebra", f"{what} {k}", "remover ou renomear item do contrato")
            for k in sorted(set(new.get(key, [])) - set(old.get(key, []))):
                add("acréscimo", f"{what} {k}")
    elif surface == "schema":
        oc, nc = old.get("columns", {}), new.get("columns", {})
        for t in sorted(set(oc) - set(nc)):
            add("quebra", f"tabela {t}", "remover ou renomear item do contrato")
        for t in sorted(set(nc) - set(oc)):
            add("acréscimo", f"tabela {t}")
        for t in sorted(set(oc) & set(nc)):
            for c in sorted(set(oc[t]) - set(nc[t])):
                add("quebra", f"coluna {t}.{c}", "remover ou renomear item do contrato")
            for c in sorted(set(nc[t]) - set(oc[t])):
                add("acréscimo", f"coluna {t}.{c}")
            for c in sorted(set(oc[t]) & set(nc[t])):
                if oc[t][c] != nc[t][c]:
                    a, b = oc[t][c], nc[t][c]
                    only_null = a.replace(" not null", "") == b.replace(" not null", "")
                    add("compatível" if only_null and b.endswith(" not null") is False else "quebra",
                        f"coluna {t}.{c}: {a} → {b}", "" if only_null and not b.endswith(" not null") else "mudar tipo ou formato")
        ow, nw = old.get("watchable", {}), new.get("watchable", {})
        for e in sorted(set(ow) | set(nw)):
            for f in sorted(set(ow.get(e, [])) - set(nw.get(e, []))):
                add("quebra", f"mudança vigiável {e}.{f}", "remover ou renomear item do contrato")
            for f in sorted(set(nw.get(e, [])) - set(ow.get(e, []))):
                add("acréscimo", f"mudança vigiável {e}.{f}")
        ov, nv = old.get("values", {}), new.get("values", {})
        for k in sorted(set(ov) | set(nv)):
            gone, more = set(ov.get(k, [])) - set(nv.get(k, [])), set(nv.get(k, [])) - set(ov.get(k, []))
            if gone and k in nv:
                add("quebra", f"valores de {k}: sai {', '.join(sorted(gone))}", "restringir os valores aceitos")
            if more:
                add("acréscimo", f"valores de {k}: entra {', '.join(sorted(more))}")
    return out


def _codes(item, old, new):
    out = [("quebra", f"{item}: código de erro {c}", "trocar o código de um erro existente") for c in sorted(set(old) - set(new))]
    return out + [("acréscimo", f"{item}: código de erro {c}", "") for c in sorted(set(new) - set(old))]


def _call(item, old, new):
    """A function's signature: required args, optional args, *args/**kwargs."""
    out = []
    if old is None or new is None:
        return [] if old == new else [("quebra", f"{item}: assinatura", "mudar tipo ou significado")]
    was = old["required"] + old["optional"]
    for a in old["required"]:
        if a not in new["required"] and a not in new["optional"] and not new["kwargs"]:
            out.append(("quebra", f"{item}: argumento {a}", "remover ou renomear item do contrato"))
    for a in old["optional"]:
        if a in new["required"]:
            out.append(("quebra", f"{item}: argumento {a} ficou obrigatório", "tornar obrigatório o que era opcional"))
        elif a not in new["optional"] and not new["kwargs"]:
            out.append(("quebra", f"{item}: argumento {a}", "remover ou renomear item do contrato"))
    for a in new["required"]:
        if a not in was:
            out.append(("quebra", f"{item}: argumento obrigatório novo {a}", "tornar obrigatório o que era opcional"))
    for a in new["optional"]:
        if a not in was:
            out.append(("acréscimo", f"{item}: argumento opcional {a}", ""))
    if old["required"] != [a for a in new["required"] if a in old["required"]]:
        out.append(("quebra", f"{item}: ordem dos argumentos", "mudar tipo ou significado"))
    for flag, what in (("varargs", "*args"), ("kwargs", "**kwargs")):
        if old[flag] and not new[flag]:
            out.append(("quebra", f"{item}: {what}", "recusar o que antes era aceito"))
        elif new[flag] and not old[flag]:
            out.append(("acréscimo", f"{item}: {what}", ""))
    return out


def _functions(item, old, new):
    out = []
    for f in sorted(set(old) - set(new)):
        out.append(("quebra", f"{item}.{f}", "remover ou renomear item do contrato"))
    for f in sorted(set(new) - set(old)):
        out.append(("acréscimo", f"{item}.{f}", ""))
    for f in sorted(set(old) & set(new)):
        out += _call(f"{item}.{f}", old[f], new[f])
    return out


def _routine(name, old, new):
    out, item = [], f"rotina {name}"
    for h in sorted(set(old["headers"]) | set(new["headers"])):
        a, b = old["headers"].get(h), new["headers"].get(h)
        if a == b:
            continue
        if h == "role":
            ra, rb = (ROLES.index(x) if x in ROLES else 0 for x in (a, b))
            out.append(("quebra" if rb > ra else "compatível", f"{item}: papel {a or 'user'} → {b or 'user'}",
                        "recusar o que antes era aceito" if rb > ra else ""))
        elif h in ("exposed", "portal", "public", "command"):
            opened = (a in (None, "no") and b not in (None, "no")) if h != "command" else a is None
            out.append(("compatível" if opened else "quebra", f"{item}: {h} {a} → {b}",
                        "" if opened else "recusar o que antes era aceito" if h != "command" else "remover ou renomear item do contrato"))
        else:
            out.append(("quebra", f"{item}: {h} {a} → {b}", "mudar tipo ou significado"))
    op, np = old["params"], new["params"]
    for p in sorted(set(op) - set(np)):
        out.append(("quebra", f"{item}: parâmetro {p}", "remover ou renomear item do contrato"))
    for p in sorted(set(np) - set(op)):
        out.append(("quebra" if np[p]["required"] and "default" not in np[p] else "acréscimo", f"{item}: parâmetro {p}",
                    "tornar obrigatório o que era opcional" if np[p]["required"] and "default" not in np[p] else ""))
    for p in sorted(set(op) & set(np)):
        a, b = op[p], np[p]
        if a["type"] != b["type"]:
            out.append(("quebra", f"{item}: parâmetro {p}: tipo {a['type']} → {b['type']}", "mudar tipo ou formato"))
        if b["required"] and not a["required"]:
            out.append(("quebra", f"{item}: parâmetro {p} ficou obrigatório", "tornar obrigatório o que era opcional"))
        if a.get("default") != b.get("default"):
            out.append(("quebra", f"{item}: parâmetro {p}: padrão {a.get('default')!r} → {b.get('default')!r}",
                        "mudar o padrão de um parâmetro"))
        if "choices" in a or "choices" in b:
            gone = set(a.get("choices") or []) - set(b.get("choices") or []) if "choices" in b else set()
            more = set(b.get("choices") or []) - set(a.get("choices") or [])
            if "choices" in b and "choices" not in a:
                out.append(("quebra", f"{item}: parâmetro {p} passou a ter lista de valores", "restringir os valores aceitos"))
            elif gone:
                out.append(("quebra", f"{item}: parâmetro {p}: sai {', '.join(sorted(gone))}", "restringir os valores aceitos"))
            if more and "choices" in a:
                out.append(("acréscimo", f"{item}: parâmetro {p}: entra {', '.join(sorted(more))}", ""))
        for lim in ("min", "max", "min_length", "max_length", "pattern"):
            if a.get(lim) != b.get(lim):
                looser = b.get(lim) is None or (lim in ("min", "min_length") and _num(b.get(lim)) <= _num(a.get(lim))) or (
                    lim in ("max", "max_length") and a.get(lim) is not None and _num(b.get(lim)) >= _num(a.get(lim)))
                out.append(("compatível" if looser else "quebra", f"{item}: parâmetro {p}: {lim} {a.get(lim)!r} → {b.get(lim)!r}",
                            "" if looser else "restringir os valores aceitos"))
    out += _codes(item, old["errors"], new["errors"])
    if old.get("writes") is False and new.get("writes") is True:
        out.append(("quebra", f"{item}: passou a gravar", "mudar tipo ou significado"))
    elif old.get("writes") is True and new.get("writes") is False:
        out.append(("compatível", f"{item}: deixou de gravar", ""))
    ro, rn = old["result"], new["result"]
    if ro is not None and rn is not None:
        if set(ro) != set(rn):
            out.append(("quebra", f"{item}: forma do resultado {'/'.join(ro)} → {'/'.join(rn)}", "mudar tipo ou formato"))
        else:
            form = next(iter(ro))
            a, b = ro[form], rn[form]
            if form == "value":
                if a != b:
                    out.append(("quebra", f"{item}: resultado {a} → {b}", "mudar tipo ou formato"))
            else:
                what = "chave" if form == "keys" else "coluna das linhas"
                for k in sorted(set(a) - set(b)):
                    out.append(("quebra", f"{item}: {what} {k} do resultado", "remover ou renomear item do contrato"))
                for k in sorted(set(b) - set(a)):
                    out.append(("acréscimo", f"{item}: {what} {k} do resultado", ""))
    elif ro is not None and rn is None:
        out.append(("quebra", f"{item}: resultado deixou de ser inventariado", "mudar tipo ou significado"))
    elif ro is None and rn is not None:
        out.append(("acréscimo", f"{item}: resultado inventariado", ""))
    return out


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def read_breaks(path=BREAKS):
    """The approved breaks of breaks.md: each "### <item>" heading of an entry whose "Aprovação:" line is filled."""
    if not os.path.exists(path):
        return set()
    text = open(path, encoding="utf-8").read()
    out = set()
    for block in re.split(r"^### ", text, flags=re.M)[1:]:
        item = block.split("\n", 1)[0].strip()
        approved = re.search(r"^- \*\*Aprovação:\*\*\s*(\S.*)$", block, flags=re.M)
        if item and approved and not approved.group(1).strip().startswith("("):
            out.add(item)
    return out


def meta(root=ROOT):
    path = os.path.join(root, "contract", "meta.json")
    return json.load(open(path, encoding="utf-8")) if os.path.exists(path) else {"stable": None}


# ---------------------------------------------------------------- files
def dump(value):
    return json.dumps(value, ensure_ascii=False, indent=1, sort_keys=True) + "\n"


def load(surface, root=ROOT):
    path = os.path.join(root, "contract", surface + ".json")
    return json.load(open(path, encoding="utf-8")) if os.path.exists(path) else None


def write(surfaces, root=ROOT):
    os.makedirs(os.path.join(root, "contract"), exist_ok=True)
    for name, value in surfaces.items():
        open(os.path.join(root, "contract", name + ".json"), "w", encoding="utf-8").write(dump(value))


def pending(routines):
    """Routines whose result the reader cannot tell (T-085-04): they declare RESULT."""
    return sorted(n for n, r in routines.items() if r["result"] is None)


def check(current, root=ROOT, breaks=BREAKS):
    """(lines to print, failed). Stale snapshot → failed; a break warns before the stable version and fails after it,
    unless breaks.md has it approved; an approved break that is not in the code is stale too (D4, RF-085-03)."""
    approved, stable, lines, failed, seen = read_breaks(breaks), meta(root).get("stable"), [], False, set()
    for surface, value in current.items():
        old = load(surface, root)
        if old is None:
            lines.append(f"{surface}: sem retrato — rode scripts/contract.py write")
            failed = True
            continue
        diffs = compare(old, value, surface)
        if diffs:
            failed = True
            lines.append(f"{surface}: retrato desatualizado ({len(diffs)} diferença(s)) — rode scripts/contract.py "
                         + ("write-db" if surface in DB_SURFACES else "write"))
        for kind, item, rule in diffs:
            if kind == "quebra":
                seen.add(item)
                if item in approved:
                    lines.append(f"  quebra registrada e aprovada: {item}")
                elif stable:
                    lines.append(f"  QUEBRA: {item} — {rule} (D3); precisa do registro aprovado em breaks.md (D4)")
                else:
                    lines.append(f"  aviso: {item} — {rule} (D3); depois da versão estável seria quebra (D2)")
            else:
                lines.append(f"  {kind}: {item}")
    if stable:
        for item in sorted(approved - seen):
            lines.append(f"breaks.md: {item} — registro sem quebra correspondente no código")
            failed = True
    return lines, failed


def main(argv):
    cmd = argv[1] if len(argv) > 1 else "check"
    try:
        if cmd == "write":
            write(code_surfaces())
            print("contract/: " + ", ".join(CODE_SURFACES))
            print("rotinas com resultado não inventariado (T-085-04): " + (", ".join(pending(load("routines"))) or "nenhuma"))
        elif cmd == "write-db":
            psql = argv[argv.index("--psql") + 1]
            write(db_surfaces(psql))
            print("contract/: " + ", ".join(DB_SURFACES))
        elif cmd == "check":
            lines, failed = check(code_surfaces())
            print("\n".join(lines) or "contrato: o código bate com o retrato")
            return 1 if failed else 0
        else:
            print(__doc__)
            return 2
    except ContractError as e:
        print(f"contrato: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
