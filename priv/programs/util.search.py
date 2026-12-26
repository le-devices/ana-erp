# ana:description Busca por texto: o texto digitado vale como ele mesmo dentro de LIKE, e se um índice de trigramas o alcança
# ana:kind library
"""What a person types in a search box, ready for `LIKE '%' || base.norm($n) || '%'` (L-106, L-109).

    from ana_lib.util import search
    t = search.like(q)                  # None when empty; % and _ are characters, never "anything"
    if t and not search.indexable(q):   # a trigram index (pg_trgm) finds it only with 3 letters or digits in a row
        ...
"""

import re

_RUN = re.compile(r"[^\W_]{3}")


def like(text):
    """The text as itself inside LIKE: a % or _ typed by the person is a character, not "anything"; None when empty."""
    t = (text or "").strip()
    return t.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") if t else None


def indexable(text):
    """True when a trigram index can find the text: pg_trgm takes trigrams from runs of 3 or more letters or digits;
    with less, the index returns every row and the search reads the whole table."""
    return bool(_RUN.search(text or ""))
