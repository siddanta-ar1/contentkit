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


# --- discovery -------------------------------------------------------------------------------------

CATEGORIES = ("sans-serif", "serif", "display", "handwriting", "monospace")


def search(query="", subset=None, variable=False, category=None, weight=None, n=20):
    """Fontsource families filtered server-side (subsets=, variable=true, category=, weights=) and, if given,
    by a word in the family name. Returns dicts: id, family, subsets, weights, variable, category, license."""
    from .base import q
    if category and category not in CATEGORIES:
        raise SourceError(f"category should be one of {', '.join(CATEGORIES)}")
    params = {"subsets": subset, "variable": "true" if variable else None, "category": category,
              "weights": int(weight) if weight else None}
    rows = get_json(f"https://api.fontsource.org/v1/fonts?{q(params)}", ttl=7 * 86400)
    if query:
        rows = [r for r in rows if query.lower() in r.get("family", "").lower() or query.lower() in r.get("id", "")]
    keys = ("id", "family", "subsets", "weights", "variable", "category", "license")
    return [{k: r.get(k) for k in keys} for r in rows[:n]]


# Devanagari + Latin pairings that render well together in reels and posters (tested in tests/fixtures).
PAIRINGS = [
    {"devanagari": "Mukta", "latin": "Inter", "role": "clean sans for captions and UI"},
    {"devanagari": "Noto Sans Devanagari", "latin": "Inter", "role": "neutral sans, widest weight range"},
    {"devanagari": "Hind", "latin": "Poppins", "role": "friendly geometric (both by Indian Type Foundry)"},
    {"devanagari": "Tiro Devanagari Hindi", "latin": "Inter", "role": "editorial serif headline + sans body"},
    {"devanagari": "Noto Serif Devanagari", "latin": "Source Serif 4", "role": "serif throughout"},
    {"devanagari": "Baloo 2", "latin": "Nunito", "role": "rounded, playful display"},
]


def pairings(devanagari=True):
    """Curated font pairings: Devanagari + Latin (devanagari=True) or just their Latin halves."""
    if devanagari:
        return [dict(p) for p in PAIRINGS]
    seen, out = set(), []
    for p in PAIRINGS:
        if p["latin"] not in seen:
            seen.add(p["latin"])
            out.append({"latin": p["latin"], "role": p["role"]})
    return out


def pick_pairing(category=None):
    """The first pairing (optionally whose Devanagari face is in `category`, checked on Fontsource) that exists."""
    for p in PAIRINGS:
        d, l = info(p["devanagari"]), info(p["latin"])
        if d and l and "devanagari" in d.get("subsets", []) and "latin" in l.get("subsets", []):
            if not category or d.get("category") == category:
                return p
    return None
