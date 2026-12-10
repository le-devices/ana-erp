# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Attack surface of the core, read from the code (spec 084, D3, RF-084-01).

The routes come from the source the release is built from: the cowboy table in `src/ana_http.erl` and the `route/3,4`
clauses of each HTTP module. A clause head this parser cannot read fails the inventory (fail closed): a route the
inventory cannot see would never get an attack case.

    python3 tests/security/surface.py            → the surface, one "METHOD /path" per line
    python3 tests/security/surface.py check      → routes without a case, stale cases and stale exceptions (exit 1)
"""

import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
HERE = os.path.dirname(os.path.abspath(__file__))
CASES = os.path.join(HERE, "cases", "routes.json")
EXCEPTIONS = os.path.join(HERE, "surface_exceptions.json")

# Who may call a route, from the most open to the most closed (cases/routes.json groups the routes by these).
LEVELS = ("public", "internal", "session", "portal", "user", "rpc", "developer", "admin", "team")

_TOP = re.compile(r'\{"([^"]+)",\s*(ana_http_\w+),\s*([^}]+)\}')
_HEAD = re.compile(r'^route\((<<"([A-Z]+)">>|_|[A-Z]\w*),\s*\[([^\]]*)\]')
_SEG = re.compile(r'^<<"([^"]*)">>$')


class SurfaceError(Exception):
    pass


def _segments(text, where):
    out = []
    for raw in [s.strip() for s in text.split(",")] if text.strip() else []:
        m = _SEG.match(raw)
        if m:
            out.append(m.group(1))
        elif re.match(r"^[A-Z_]\w*$", raw):
            out.append(":" + (raw.lower().lstrip("_") or "_"))
        else:
            raise SurfaceError(f"{where}: segmento de rota ilegível {raw!r}")
    return out


def top_routes(root=ROOT):
    """The cowboy table: (path, module, state) in order."""
    src = open(os.path.join(root, "src", "ana_http.erl"), encoding="utf-8").read()
    start = src.index("cowboy_router:compile(")
    table = src[start:src.index("]}])", start)]
    return [(m.group(1), m.group(2), m.group(3).strip()) for m in _TOP.finditer(table)]


def routes(root=ROOT):
    """Every route: [{"key": "METHOD /path", "module", "line"}]. Delegated prefixes ("/x/[...]") expand into the
    module's `route` clauses; any other entry of the table is one route of any method ("*")."""
    prefixes, out = {}, []
    for path, module, _state in top_routes(root):
        if path.endswith("/[...]"):
            if module in prefixes:
                raise SurfaceError(f"{module} atende dois prefixos: o inventário não sabe qual é o de cada rota")
            prefixes[module] = path[: -len("/[...]")]
        else:
            out.append({"key": "* " + path, "module": module, "line": 0})
    for module, prefix in sorted(prefixes.items()):
        file = os.path.join(root, "src", module + ".erl")
        lines = open(file, encoding="utf-8").read().split("\n")
        for n, line in enumerate(lines, 1):
            if not line.startswith("route(") or _catch_all(line):
                continue
            m = _HEAD.match(line)
            if not m:
                raise SurfaceError(f"{module}.erl:{n}: cabeça de rota ilegível: {line.strip()[:120]}")
            method = m.group(2) or "*"
            segs = _segments(m.group(3), f"{module}.erl:{n}")
            samples = _guard_samples(lines[n - 1:n + 3])
            concrete = [samples.get(x[1:], "0") if x.startswith(":") else x for x in segs]
            out.append({"key": f"{method} {prefix}/{'/'.join(segs)}", "module": module, "line": n,
                        "path": f"{prefix}/{'/'.join(concrete)}"})
    return out


def _guard_samples(head_lines):
    """A value each path variable of the clause accepts, read from its guard (`when Action =:= <<"approve">>; …`):
    an attack with a value the guard refuses falls to the 404 of the catch-all and tests nothing (L-037)."""
    head = []
    for ln in head_lines:
        head.append(ln)
        if "->" in ln:
            break
    text = " ".join(head)
    if " when " not in text:
        return {}
    guard = text.split(" when ", 1)[1].split("->", 1)[0]
    out = {}
    for var, value in re.findall(r'\b([A-Z]\w*)\s*=:=\s*<<"([^"]*)">>', guard):
        out.setdefault(var.lower(), value)
    return out


def concrete_paths(root=ROOT):
    """key → a path the route really answers (variables filled, guards satisfied); "*" entries keep their path."""
    return {r["key"]: r.get("path") or r["key"].split(" ", 1)[1] for r in routes(root)}


def _catch_all(line):
    """route(_, _, ...) is the 404, not a route."""
    return re.match(r"^route\(_,\s*_,", line) is not None


def load_cases(path=CASES):
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    by_key = {}
    for level, group in data.items():
        if level.startswith("_"):
            continue
        if level not in LEVELS:
            raise SurfaceError(f"routes.json: nível desconhecido {level!r} (conhecidos: {', '.join(LEVELS)})")
        items = group.items() if isinstance(group, dict) else ((k, None) for k in group)
        for key, why in items:
            if key in by_key:
                raise SurfaceError(f"routes.json: {key} aparece em {by_key[key]} e em {level}")
            if level == "public" and not (isinstance(why, str) and len(why) >= 10):
                raise SurfaceError(f"routes.json: rota pública sem motivo: {key}")
            by_key[key] = level
    return by_key


def load_exceptions(path=EXCEPTIONS):
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    for key, why in data.items():
        if not key.startswith("_") and not (isinstance(why, str) and len(why) >= 10):
            raise SurfaceError(f"surface_exceptions.json: exceção sem motivo: {key}")
    return {k: v for k, v in data.items() if not k.startswith("_")}


def check(surface=None, cases=None, exceptions=None):
    """(new routes without a case, cases of routes that no longer exist, exceptions of routes that no longer exist)."""
    surface = routes() if surface is None else surface
    cases = load_cases() if cases is None else cases
    exceptions = load_exceptions() if exceptions is None else exceptions
    keys = {r["key"] for r in surface}
    missing = sorted(r["key"] for r in surface if r["key"] not in cases and r["key"] not in exceptions)
    stale_cases = sorted(k for k in cases if k not in keys)
    stale_exceptions = sorted(k for k in exceptions if k not in keys)
    return missing, stale_cases, stale_exceptions


def report(missing, stale_cases, stale_exceptions):
    lines = []
    if missing:
        lines.append("Superfície nova sem caso de ataque (inclua em tests/security/cases/routes.json, no nível de quem "
                     "pode chamar, ou em surface_exceptions.json com o motivo):")
        lines += [f"  - {k}" for k in missing]
    if stale_cases:
        lines.append("Casos de rotas que não existem mais (remova de tests/security/cases/routes.json):")
        lines += [f"  - {k}" for k in stale_cases]
    if stale_exceptions:
        lines.append("Exceções de rotas que não existem mais (remova de tests/security/surface_exceptions.json):")
        lines += [f"  - {k}" for k in stale_exceptions]
    return "\n".join(lines)


if __name__ == "__main__":
    if sys.argv[1:] == ["check"]:
        text = report(*check())
        print(text or "superfície coberta: toda rota tem caso de ataque")
        sys.exit(1 if text else 0)
    for r in routes():
        print(r["key"])
