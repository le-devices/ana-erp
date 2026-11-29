# ana:description Escolha de regras por critérios, vigência e especificidade, comum ao motor de impostos e à formação de preço
# ana:kind library
"""Rule choice (spec 049, D2–D3; spec 078, D4; P5: one implementation). A rule has criteria — document paths and the
value they must have (a value, a list of values, or {"prefix": …}) — and a validity. For a document on a date, the
rules in force whose criteria hold are candidates; the most specific wins: first the criteria naming one entity (a
contract, a person, an item), then the number of criteria, then the length of the prefixes. A tie is a configuration
error, said with the rules (never a silent choice). The module knows no tax and no price: the caller says what
"the same group" of rules is (the same tax, the same price component) and which error to raise.

Pure: no database, no `ana` — the runtime tests load it as it is.
"""

import datetime
import unicodedata
from decimal import Decimal, InvalidOperation


class Conflict(Exception):
    """Rules equally specific for the same case."""

    def __init__(self, rules):
        super().__init__("regras igualmente específicas para o mesmo caso: " +
                         "; ".join(f"{r.get('id')} {r.get('name', '')}".strip() for r in rules))
        self.rules = rules


def norm_text(v):
    """Comparable text: no accents, lower case, single spaces ("São  Paulo" → "sao paulo")."""
    if v is None:
        return None
    s = unicodedata.normalize("NFKD", str(v))
    s = "".join(c for c in s if not unicodedata.combining(c))
    return " ".join(s.lower().split())


def as_date(v):
    if v is None:
        return datetime.date.today()
    if isinstance(v, datetime.datetime):
        return v.date()
    if isinstance(v, datetime.date):
        return v
    return datetime.date.fromisoformat(str(v)[:10])


def valid_on(row, day):
    f, t = row.get("valid_from"), row.get("valid_to")
    return (f is None or as_date(f) <= day) and (t is None or day <= as_date(t))


def _number(v):
    """The same reading as the tax formulas' (tax.formula.dec): a float by its repr, a text as written."""
    if isinstance(v, Decimal):
        return v
    if isinstance(v, bool) or v is None:
        raise InvalidOperation
    if isinstance(v, int):
        return Decimal(v)
    if isinstance(v, float):
        return Decimal(repr(v))
    return Decimal(str(v))


def same(a, b):
    if isinstance(a, bool) or isinstance(b, bool):
        return a is b or (isinstance(a, bool) and isinstance(b, bool) and a == b) or str(a).lower() == str(b).lower()
    if a is None or b is None:
        return a is None and b is None
    try:
        return _number(a) == _number(b)
    except (InvalidOperation, ValueError, TypeError):
        return norm_text(a) == norm_text(b)


def criteria_match(criteria, env):
    for path, want in (criteria or {}).items():
        have = env.get(path)
        if isinstance(want, dict) and "prefix" in want:
            prefixes = want["prefix"] if isinstance(want["prefix"], list) else [want["prefix"]]
            if have is None or not any(str(have).startswith(str(p)) for p in prefixes):
                return False
        elif isinstance(want, dict) and ("min" in want or "max" in want):
            # A range (spec 078: a quantity from 100 to 499): both ends included; one may be missing.
            try:
                h = _number(have)
            except (InvalidOperation, ValueError, TypeError):
                return False
            if ("min" in want and h < _number(want["min"])) or ("max" in want and h > _number(want["max"])):
                return False
        elif isinstance(want, list):
            if not any(same(have, w) for w in want):
                return False
        elif not same(have, want):
            return False
    return True


def specificity(criteria):
    """(criteria naming one entity — a contract, a person, an item —, number of criteria, prefix length): a rule for one
    contract always beats a general rule of the regime, whatever the number of general criteria."""
    ids, n, plen = 0, 0, 0
    for path, want in (criteria or {}).items():
        n += 1
        if path.endswith((".code", ".id")) and not isinstance(want, dict):
            ids += 1
        if isinstance(want, dict) and "prefix" in want:
            ps = want["prefix"] if isinstance(want["prefix"], list) else [want["prefix"]]
            plen += min(len(str(p)) for p in ps)
    return (ids, n, plen)


def _values(want):
    if isinstance(want, dict):
        return None                      # prefixes and ranges: treated as possibly overlapping
    return want if isinstance(want, list) else [want]


def _ranges_meet(a, b):
    lo = max(_number(a["min"]) if "min" in a else Decimal("-1e30"), _number(b["min"]) if "min" in b else Decimal("-1e30"))
    hi = min(_number(a["max"]) if "max" in a else Decimal("1e30"), _number(b["max"]) if "max" in b else Decimal("1e30"))
    return lo <= hi


def compatible(c1, c2):
    """True when some document could match both criteria sets (used to find conflicts)."""
    for path in set(c1 or {}) & set(c2 or {}):
        a, b = c1[path], c2[path]
        if isinstance(a, dict) and isinstance(b, dict) and "prefix" in a and "prefix" in b:
            pa = a["prefix"] if isinstance(a["prefix"], list) else [a["prefix"]]
            pb = b["prefix"] if isinstance(b["prefix"], list) else [b["prefix"]]
            if not any(str(x).startswith(str(y)) or str(y).startswith(str(x)) for x in pa for y in pb):
                return False
            continue
        if isinstance(a, dict) and isinstance(b, dict) and "prefix" not in a and "prefix" not in b:
            if not _ranges_meet(a, b):
                return False
            continue
        va, vb = _values(a), _values(b)
        if va is None or vb is None:
            if va is None and vb is None:
                continue
            vals, cond = (vb, a) if va is None else (va, b)
            if "prefix" in cond:
                ps = cond["prefix"] if isinstance(cond["prefix"], list) else [cond["prefix"]]
                if not any(str(v).startswith(str(p)) for v in vals for p in ps):
                    return False
            elif not any(criteria_match({"x": cond}, {"x": v}) for v in vals):
                return False
            continue
        if not any(same(x, y) for x in va for y in vb):
            return False
    return True


def overlaps(r1, r2):
    f1, t1 = as_date(r1.get("valid_from") or "0001-01-01"), as_date(r1.get("valid_to") or "9999-12-31")
    f2, t2 = as_date(r2.get("valid_from") or "0001-01-01"), as_date(r2.get("valid_to") or "9999-12-31")
    return f1 <= t2 and f2 <= t1


def conflicts(rule, others, group):
    """Active rules of the same group (`group(rule)`: the same tax, the same component) that tie with `rule`."""
    spec = specificity(rule.get("criteria"))
    g = group(rule)
    return [o for o in others
            if o.get("id") != rule.get("id") and group(o) == g and o.get("status") == "active"
            and overlaps(rule, o) and specificity(o.get("criteria")) == spec
            and compatible(rule.get("criteria"), o.get("criteria"))]


def choose(rules, env, day):
    """The rule in force that holds and is the most specific, or None; a tie raises Conflict."""
    cands = [r for r in rules if r.get("status") == "active" and valid_on(r, day) and criteria_match(r.get("criteria"), env)]
    if not cands:
        return None
    cands.sort(key=lambda r: specificity(r.get("criteria")), reverse=True)
    best = specificity(cands[0].get("criteria"))
    tied = [r for r in cands if specificity(r.get("criteria")) == best]
    if len(tied) > 1:
        raise Conflict(tied)
    return cands[0]
