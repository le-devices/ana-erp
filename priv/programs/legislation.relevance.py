# ana:description Legislação vigiada: decide se uma publicação afeta a empresa pelo perfil fiscal, com o motivo
# ana:kind library
"""Relevance (spec 070, D2, T-070-02): a pure function over the publication, its source, the company's fiscal profile
and the terms of each tax. The first reason that applies is recorded; a discarded publication never warns anyone.

    ok, reason = relevance.decide(source, publication, profile, terms)

profile: {"ufs": {"SP", "RJ"}, "city": "Campinas", "taxes": {"icms", "pis"}, "ncms": {"85423190"}}
terms: {"icms": ["ICMS", "substituição tributária"], ...}
"""

import re
import unicodedata

UF_NAMES = {
    "AC": "acre", "AL": "alagoas", "AP": "amapá", "AM": "amazonas", "BA": "bahia", "CE": "ceará",
    "DF": "distrito federal", "ES": "espírito santo", "GO": "goiás", "MA": "maranhão", "MT": "mato grosso",
    "MS": "mato grosso do sul", "MG": "minas gerais", "PA": "pará", "PB": "paraíba", "PR": "paraná",
    "PE": "pernambuco", "PI": "piauí", "RJ": "rio de janeiro", "RN": "rio grande do norte", "RS": "rio grande do sul",
    "RO": "rondônia", "RR": "roraima", "SC": "santa catarina", "SP": "são paulo", "SE": "sergipe", "TO": "tocantins",
}
_BY_LENGTH = sorted(UF_NAMES.items(), key=lambda kv: -len(kv[1]))      # "mato grosso do sul" before "mato grosso"


def fold(text):
    """Lowercase without accents: for tax terms and cities."""
    t = unicodedata.normalize("NFD", str(text or "")).encode("ascii", "ignore").decode().lower()
    return re.sub(r"\s+", " ", t)


def _word(term, text):
    return re.search(r"(?<![a-z0-9])" + re.escape(term) + r"(?![a-z0-9])", text) is not None


def ufs_cited(text):
    """UFs by name (accents kept: "Pará" is not "para") and by sigla (only when the text is not all capitals)."""
    low = re.sub(r"\s+", " ", str(text or "").lower())
    found = set()
    for uf, name in _BY_LENGTH:
        if re.search(r"(?<![\wà-ú])" + re.escape(name) + r"(?![\wà-ú])", low):
            found.add(uf)
            low = low.replace(name, " ")
    letters = [c for c in str(text or "") if c.isalpha()]
    mostly_caps = letters and sum(c.isupper() for c in letters) / len(letters) > 0.6
    if not mostly_caps:
        for uf in re.findall(r"(?<![A-Za-zÀ-ú])([A-Z]{2})(?![A-Za-zÀ-ú])", str(text or "")):
            if uf in UF_NAMES:
                found.add(uf)
    return found


def ncms_cited(text):
    """NCMs written as such: dotted (8542.31.90) or 8 digits right after "NCM". A bare number of 8 digits is too often
    something else (a process, a date, a code) to discard a publication for it."""
    t = str(text or "")
    found = set(re.findall(r"(?<![\d.])(\d{4}\.\d{2}\.\d{2})(?![\d.])", t))
    found |= set(re.findall(r"(?i)\bNCMs?\s*(?:n[º°o.]\s*)?(?:[:\-]\s*)?(\d{8})(?!\d)", t))
    return {re.sub(r"\D", "", m) for m in found}


def taxes_cited(text, terms, taxes):
    t = fold(text)
    return sorted(tax for tax in taxes if any(_word(fold(term), t) for term in terms.get(tax, ())))


def decide(source, publication, profile, terms):
    text = f"{publication.get('title', '')} {publication.get('summary', '')}"
    link = publication.get("link")
    if link:
        m = re.match(r"^https?://([^/:?#]+)", link, re.I)
        host = m.group(1).lower() if m else None
        if host is None or not any(host == d or host.endswith("." + d) for d in source.get("domains", ())):
            return False, "foreign_link: link fora dos domínios oficiais da fonte"
    ufs = set(profile.get("ufs", ()))
    if source.get("scope") in ("state", "city") and source.get("uf") not in ufs:
        return False, f"other_state: fonte de {source.get('uf')}, onde a empresa não opera"
    if source.get("scope") == "city" and fold(source.get("city")) != fold(profile.get("city")):
        return False, f"other_city: fonte de {source.get('city')}, outro município"
    cited = ufs_cited(text)
    if cited and not cited & ufs:
        return False, f"other_state: cita {', '.join(sorted(cited))}, onde a empresa não opera"
    taxes = taxes_cited(text, terms, profile.get("taxes", ()))
    if not taxes:
        return False, "no_tax: nenhum tributo que a empresa recolhe"
    ncms = ncms_cited(text)
    if ncms and not ncms & set(profile.get("ncms", ())):
        return False, f"other_ncm: cita NCM {', '.join(sorted(ncms)[:5])}, nenhum da empresa"
    parts = [f"tributos: {', '.join(taxes)}"]
    if cited & ufs:
        parts.append(f"UF: {', '.join(sorted(cited & ufs))}")
    if ncms & set(profile.get("ncms", ())):
        parts.append(f"NCM: {', '.join(sorted(ncms & set(profile.get('ncms', ()))))}")
    return True, "; ".join(parts)[:300]
