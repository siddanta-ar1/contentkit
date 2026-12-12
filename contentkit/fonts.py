"""Font lookup.

Bundled faces (SIL OFL, in contentkit/assets/fonts) are resolved first so output looks the
same on every machine. Anything else goes through fontconfig, so a recipe can name any
installed family (`"EB Garamond:bold"`) or point straight at a .ttf/.otf file.
"""
import subprocess
from functools import lru_cache
from pathlib import Path

FONT_DIR = Path(__file__).parent / "assets" / "fonts"

# "family:style" -> file. Styles are lowercase weights/italics.
BUNDLED = {
    "inter": "Inter-Regular.otf",
    "inter:medium": "Inter-Medium.otf",
    "inter:semibold": "Inter-SemiBold.otf",
    "inter display": "InterDisplay-SemiBold.otf",
    "inter display:medium": "InterDisplay-Medium.otf",
    "inter display:semibold": "InterDisplay-SemiBold.otf",
    "inter display:bold": "InterDisplay-Bold.otf",
    "inter display:black": "InterDisplay-Black.otf",
    "instrument serif": "InstrumentSerif-Regular.ttf",
    "instrument serif:italic": "InstrumentSerif-Italic.ttf",
    "anton": "Anton-Regular.ttf",
    "ibm plex mono": "IBMPlexMono-Regular.ttf",
    "ibm plex mono:medium": "IBMPlexMono-Medium.ttf",
}
# Older recipes used the fontconfig spelling of Inter's heavy weights.
ALIASES = {"inter:black": "inter display:black", "inter:extrabold": "inter display:black",
           "inter:bold": "inter display:bold"}

DEFAULT_FONT = "Inter Display:black"
FALLBACK = "DejaVu Sans:bold"

# libass weights for the ASS `Bold` field (captions).
WEIGHTS = {"regular": 400, "medium": 500, "semibold": 600, "bold": 700, "black": 900, "italic": 400}


@lru_cache(maxsize=None)
def font_file(spec=DEFAULT_FONT):
    if str(spec).endswith((".ttf", ".otf")):
        return str(spec)
    key = ALIASES.get(spec.lower(), spec.lower())
    if key in BUNDLED:
        return str(FONT_DIR / BUNDLED[key])
    fam, _, style = spec.partition(":")
    installed = _installed(spec)
    if installed:
        return installed
    try:   # any open font by name, from Fontsource (no key), cached in ~/.contentkit/fonts
        from .sources import fonts as fontsource
        w = NAMED_WEIGHTS.get(style.lower().replace("italic", "").strip() or "regular", 400)
        italic = "italic" if "italic" in style.lower() else "normal"
        if fam.strip().lower() in DEVANAGARI_FAMILIES:
            return str(_devanagari_with_latin(fontsource, fam.strip(), w, italic))
        return str(fontsource.get(fam.strip(), w, italic, None))
    except Exception:
        pass
    for candidate in (spec, FALLBACK):
        try:
            path = subprocess.run(["fc-match", "-f", "%{file}", candidate],
                                  capture_output=True, text=True, check=True).stdout.strip()
            if path:
                return path
        except (OSError, subprocess.CalledProcessError):
            pass
    raise SystemExit(f"No font found for '{spec}'. Pass a .ttf/.otf path instead.")


def _devanagari_with_latin(fontsource, family, weight, style):
    """Fontsource splits a font into per-script files, and its Devanagari file has no ASCII punctuation or
    digits, so '?', ',', '+' and '%' in a Nepali headline drew as empty boxes. Merge the Latin file into it
    (same family, same metrics): one font that sets both scripts. Falls back to the Devanagari file alone."""
    deva = Path(fontsource.get(family, weight, style, "devanagari"))
    out = deva.with_name(deva.stem + "+latin.ttf")
    if out.exists():
        return out
    try:
        from fontTools.merge import Merger
    except ImportError:
        import sys
        print(f"warning: fontTools is not installed: {family} has no ? , + % in Nepali text "
              f"(pip install fonttools)", file=sys.stderr)
        return deva
    try:
        latin = Path(fontsource.get(family, weight, style, "latin"))
        merged = Merger().merge([str(deva), str(latin)])
        tmp = out.with_suffix(".tmp")
        merged.save(str(tmp))
        tmp.replace(out)
        return out
    except Exception:
        return deva


DEVANAGARI_FAMILIES = {"mukta", "tiro devanagari hindi", "noto sans devanagari", "noto serif devanagari", "hind",
                       "rozha one", "khand", "yatra one", "baloo 2", "anek devanagari", "kalam"}


def devanagari_for(spec):
    """The open Devanagari face that stands in for a Latin-only brand font: serif -> Tiro Devanagari Hindi
    (keeps italics), anything else -> Mukta at the nearest weight. Used per word, so mixed Nepali/English
    lines keep the brand face on the English words."""
    fam, _, style = str(spec).partition(":")
    f, st = fam.strip().lower(), style.lower()
    if f in DEVANAGARI_FAMILIES:
        return spec
    if any(k in f for k in ("serif", "garamond", "playfair", "fraunces", "lora", "merriweather", "dm serif", "bodoni")) \
            and "sans" not in f:
        return "Tiro Devanagari Hindi" + (":italic" if "italic" in st else "")
    w = ("extrabold" if any(k in st for k in ("black", "extrabold", "heavy")) or f in ("anton", "bebas neue") else
         "bold" if "bold" in st else "semibold" if any(k in st for k in ("semibold", "medium")) else "regular")
    return f"Mukta:{w}"


NAMED_WEIGHTS = {"thin": 100, "extralight": 200, "light": 300, "regular": 400, "medium": 500, "semibold": 600,
                 "bold": 700, "extrabold": 800, "black": 900}


def _installed(spec):
    """The installed file for `spec` when fontconfig really has that family (not a substitute)."""
    fam = spec.split(":")[0].strip().lower()
    try:
        out = subprocess.run(["fc-match", "-f", "%{family}\n%{file}", spec], capture_output=True, text=True,
                             check=True).stdout.split("\n")
    except (OSError, subprocess.CalledProcessError):
        return None
    families = [f.strip().lower() for f in out[0].split(",")]
    return out[1].strip() if len(out) > 1 and fam in families and out[1].strip() else None


def family(spec=DEFAULT_FONT):
    """Family name for libass (captions)."""
    if str(spec).endswith((".ttf", ".otf")):
        return Path(spec).stem.split("-")[0]
    key = ALIASES.get(spec.lower(), spec.lower())
    fam = key.split(":")[0]
    return {"inter display": "Inter Display", "inter": "Inter", "instrument serif": "Instrument Serif",
            "anton": "Anton", "ibm plex mono": "IBM Plex Mono"}.get(fam, spec.split(":")[0])


def weight(spec=DEFAULT_FONT):
    key = ALIASES.get(str(spec).lower(), str(spec).lower())
    return WEIGHTS.get(key.split(":")[1], 400) if ":" in key else 400


def is_italic(spec):
    return str(spec).lower().endswith(":italic")
