"""Any Google / open font by name, from Fontsource (no key, 1,900+ families, mostly SIL OFL).

    get("Young Serif", 400)                 -> path to a .ttf (latin subset)
    get("Mukta", 700, subset="devanagari")  -> the Devanagari cut

Files land in ~/.contentkit/fonts with a licence sidecar. contentkit.fonts.font_file() calls this when a
family isn't bundled or installed, so a brand can name any open font.
"""
import re
from pathlib import Path

from .base import Asset, SourceError, fetch, get_json, norm_license

FONTS = Path.home() / ".contentkit" / "fonts"


def font_id(family):
    return re.sub(r"[^a-z0-9]+", "-", family.lower()).strip("-")


def info(family):
    try:
        return get_json(f"https://api.fontsource.org/v1/fonts/{font_id(family)}", ttl=30 * 86400)
    except SourceError:
        return None


def get(family, weight=400, style="normal", subset=None):
    d = info(family)
    if not d:
        raise SourceError(f"'{family}' is not on Fontsource")
    weights = [int(w) for w in d.get("weights", [])]
    if not weights:
        raise SourceError(f"'{family}' has no downloadable weights")
    w = min(weights, key=lambda x: (abs(x - int(weight)), -x))
    styles = d["variants"][str(w)]
    files = styles.get(style) or styles.get("normal")
    subset = subset or d.get("defSubset", "latin")
    if subset not in files:
        raise SourceError(f"'{family}' has no '{subset}' subset (has {', '.join(files)})")
    url = files[subset]["url"]["ttf"]
    a = Asset("fontsource", "font", url, title=f"{d['family']} {w} {style} {subset}", author=d.get("family", ""),
              license=norm_license(d.get("license", "")), page=f"https://fontsource.org/fonts/{d['id']}", ext="ttf",
              extra={"category": d.get("category"), "weight": w, "subsets": d.get("subsets")})
    return fetch(a, FONTS)
