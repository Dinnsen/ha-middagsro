"""One way to write a word before it is compared: the text read and every list it is read by.

"Satésauce", "SATÉ" and the list's ``saté*`` must be the same word, and so must "Spätzle" and
"spætzle". Every comparison of words (names, the shop's ingredient texts, the lists of
allergens and of things) goes through :func:`fold` on both sides. Pure.
"""

from __future__ import annotations

from functools import lru_cache
import html
import re
import unicodedata

# Accents are dropped; the German and Swedish ä/ö are the Danish æ/ø ("rösti" = "røsti"),
# and the German ß is ss ("Grieß" = "griess").
_ACCENTS = str.maketrans("éèêëáàâãíìîïóòôõúùûüçñäöÉÈÊËÁÀÂÃÍÌÎÏÓÒÔÕÚÙÛÜÇÑÄÖ", "eeeeaaaaiiiioooouuuucnæøeeeeaaaaiiiioooouuuucnæø")  # fmt: skip
# What no one sees in a word: a page's soft hyphens split "jord-nødder" where no one sees it.
UNSEEN = re.compile("[\u00ad\u200b-\u200f\u2060\ufeff]")


@lru_cache(maxsize=65536)
def fold(text: str) -> str:
    """A text in the one form words are compared in: small letters, no accents, nothing
    unseen. Spaces are kept as they are."""
    text = UNSEEN.sub("", unicodedata.normalize("NFC", html.unescape(str(text or ""))))
    return text.lower().translate(_ACCENTS).replace("ß", "ss")


def fold_pattern(pattern: str) -> str:
    """A list's word or pattern in the form :func:`fold` gives the text it is matched to.
    Only the accents go: a pattern is already in small letters, and ``\\W`` stays ``\\W``."""
    return pattern.translate(_ACCENTS).replace("ß", "ss")
