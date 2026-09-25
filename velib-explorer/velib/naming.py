"""
Station-name normalisation.

The 2020-21 archive publishes no station IDs, so the only identity shared by all
three sources is the name. Sources differ in accents, apostrophe characters, dash
characters and spacing around dashes, so all four are normalised away. Measured
effect: archive-to-Kaggle name matches rise from 1,278 to 1,298.
"""

import re
import unicodedata

_DASHES = re.compile(r"[‐‑‒–—―−]")
_DASH_SPACING = re.compile(r"\s*-\s*")
_WHITESPACE = re.compile(r"\s+")


def normalize_name(name):
    """Return a comparable key for a station name. Idempotent."""
    if name is None:
        return ""
    text = str(name)
    # decompose, then drop the combining accents
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = _DASHES.sub("-", text)
    text = text.replace("’", "'").replace("ʼ", "'")
    text = text.lower()
    text = _DASH_SPACING.sub(" - ", text)
    text = _WHITESPACE.sub(" ", text)
    return text.strip()
