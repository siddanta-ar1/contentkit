"""Colour, type and hierarchy rules as code, so posters and reels look designed rather than generated.

Colour (OKLCH: perceptually even, so generated tints don't go muddy or neon):
  harmony(base, "analogous")      complementary | analogous | triadic | split | tetradic | monochrome
  scale(base)                     a 50-950 tint/shade ramp at even perceived lightness steps
  from_image(path, n=5)           the photo's dominant colours (k-means in OKLab), most used first
  contrast(fg, bg)                WCAG 2 ratio;  apca(fg, bg) APCA Lc (the WCAG 3 draft measure)
  readable(fg, bg, size_px)       does the pair pass for text that size (APCA bands, WCAG AA fallback)?
  fix(fg, bg, size_px)            nudge fg lightness in OKLCH until it reads, keeping its hue
  best_text(bg)                   white or near-black, whichever reads better on bg

Type:
  type_scale(base, ratio)         modular scale (1.2 minor third ... 1.618 golden) with names
  PAIRINGS                        tested display + text pairs (all SIL OFL, on Fontsource)

Hierarchy:
  check_hierarchy(blocks)         one dominant element, >= 1.5x size steps, at most 3 levels, readable contrast
"""
import math

import numpy as np


# --- colour space ----------------------------------------------------------------------------------

def hex_rgb(c):
    c = c.lstrip("#")
    if len(c) == 3:
        c = "".join(ch * 2 for ch in c)
    return tuple(int(c[i:i + 2], 16) / 255 for i in (0, 2, 4))


def rgb_hex(rgb):
    return "#" + "".join(f"{round(min(max(v, 0), 1) * 255):02x}" for v in rgb)


def _lin(v):
    return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4


def _gam(v):
    return 12.92 * v if v <= 0.0031308 else 1.055 * v ** (1 / 2.4) - 0.055


def to_oklch(c):
    r, g, b = (_lin(v) for v in hex_rgb(c))
    l = 0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b
    m = 0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b
    s = 0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b
    l, m, s = (math.copysign(abs(x) ** (1 / 3), x) for x in (l, m, s))
    L = 0.2104542553 * l + 0.7936177850 * m - 0.0040720468 * s
    a = 1.9779984951 * l - 2.4285922050 * m + 0.4505937099 * s
    bb = 0.0259040371 * l + 0.7827717662 * m - 0.8086757660 * s
    return L, math.hypot(a, bb), math.degrees(math.atan2(bb, a)) % 360


def _oklab_rgb(L, a, b):
    l, m, s = (L + 0.3963377774 * a + 0.2158037573 * b, L - 0.1055613458 * a - 0.0638541728 * b,
               L - 0.0894841775 * a - 1.2914855480 * b)
    l, m, s = l ** 3, m ** 3, s ** 3
    return (4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s,
            -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
            -0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s)


def from_oklch(L, C, H):
    """OKLCH -> hex, reducing chroma until the colour fits in sRGB (keeps lightness and hue)."""
    for _ in range(40):
        a, b = C * math.cos(math.radians(H)), C * math.sin(math.radians(H))
        rgb = _oklab_rgb(L, a, b)
        if all(-1e-4 <= v <= 1 + 1e-4 for v in rgb):
            return rgb_hex([_gam(min(max(v, 0), 1)) for v in rgb])
        C *= 0.92
    return rgb_hex([_gam(min(max(v, 0), 1)) for v in _oklab_rgb(L, 0, 0)])


HARMONY = {"complementary": [0, 180], "analogous": [-30, 0, 30], "triadic": [0, 120, 240],
           "split": [0, 150, 210], "tetradic": [0, 90, 180, 270], "monochrome": [0]}


def harmony(base, kind="analogous"):
    L, C, H = to_oklch(base)
    if kind == "monochrome":
        return [from_oklch(min(max(L + d, 0.08), 0.97), C, H) for d in (-0.3, -0.15, 0, 0.15, 0.28)]
    return [from_oklch(L, C, (H + d) % 360) for d in HARMONY[kind]]


def scale(base):
    """{50: lightest ... 950: darkest}, hue kept, chroma eased off at both ends like hand-made ramps."""
    _, C, H = to_oklch(base)
    steps = {50: 0.975, 100: 0.945, 200: 0.89, 300: 0.81, 400: 0.71, 500: 0.62, 600: 0.53, 700: 0.45,
             800: 0.37, 900: 0.29, 950: 0.21}
    return {k: from_oklch(L, C * (1 - abs(L - 0.6) * 0.9), H) for k, L in steps.items()}


def from_image(path, n=5, iters=12):
    from PIL import Image
    im = Image.open(path).convert("RGB")
    im.thumbnail((160, 160))
    px = np.asarray(im, np.float64).reshape(-1, 3) / 255
    lin = np.where(px <= 0.04045, px / 12.92, ((px + 0.055) / 1.055) ** 2.4)
    M1 = np.array([[0.4122214708, 0.5363325363, 0.0514459929], [0.2119034982, 0.6806995451, 0.1073969566],
                   [0.0883024619, 0.2817188376, 0.6299787005]])
    M2 = np.array([[0.2104542553, 0.7936177850, -0.0040720468], [1.9779984951, -2.4285922050, 0.4505937099],
                   [0.0259040371, 0.7827717662, -0.8086757660]])
    lab = np.cbrt(lin @ M1.T) @ M2.T
    rng = np.random.default_rng(0)
    cent = lab[rng.choice(len(lab), n, replace=False)]
    for _ in range(iters):
        lbl = np.argmin(((lab[:, None] - cent[None]) ** 2).sum(-1), 1)
        cent = np.array([lab[lbl == k].mean(0) if (lbl == k).any() else cent[k] for k in range(n)])
    counts = np.bincount(lbl, minlength=n)
    out = []
    for k in np.argsort(-counts):
        L, a, b = cent[k]
        out.append(rgb_hex([_gam(min(max(v, 0), 1)) for v in _oklab_rgb(L, a, b)]))
    return out


# --- contrast --------------------------------------------------------------------------------------

def _rel_lum(c):
    r, g, b = (_lin(v) for v in hex_rgb(c))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(fg, bg):
    a, b = _rel_lum(fg), _rel_lum(bg)
    return (max(a, b) + 0.05) / (min(a, b) + 0.05)


def apca(fg, bg):
    """APCA-W3 0.0.98G lightness contrast Lc (positive: dark text on light, negative: light on dark)."""
    def y(c):
        r, g, b = hex_rgb(c)
        v = 0.2126729 * r ** 2.4 + 0.7151522 * g ** 2.4 + 0.0721750 * b ** 2.4
        return v + (0.022 - v) ** 1.414 if v < 0.022 else v
    yt, yb = y(fg), y(bg)
    if abs(yb - yt) < 0.0005:
        return 0.0
    if yb > yt:
        s = (yb ** 0.56 - yt ** 0.57) * 1.14
        return 0.0 if s < 0.1 else (s - 0.027) * 100
    s = (yb ** 0.65 - yt ** 0.62) * 1.14
    return 0.0 if s > -0.1 else (s + 0.027) * 100


def needed_lc(size_px, bold=False):
    """APCA bronze-level guidance for text: bigger and bolder text needs less contrast."""
    s = size_px * (1.25 if bold else 1)
    return 90 if s < 16 else 75 if s < 24 else 60 if s < 36 else 45 if s < 60 else 35


def readable(fg, bg, size_px=32, bold=False):
    return abs(apca(fg, bg)) >= needed_lc(size_px, bold) or (size_px >= 24 and contrast(fg, bg) >= 4.5)


def fix(fg, bg, size_px=32, bold=False):
    if readable(fg, bg, size_px, bold):
        return fg
    L, C, H = to_oklch(fg)
    lighter = to_oklch(bg)[0] < 0.6
    for _ in range(40):
        L = min(L + 0.025, 0.99) if lighter else max(L - 0.025, 0.02)
        cand = from_oklch(L, C, H)
        if readable(cand, bg, size_px, bold):
            return cand
    return best_text(bg)


def best_text(bg, dark="#111111", light="#ffffff"):
    return light if abs(apca(light, bg)) >= abs(apca(dark, bg)) else dark


# --- type ------------------------------------------------------------------------------------------

RATIOS = {"minor-second": 1.067, "major-second": 1.125, "minor-third": 1.2, "major-third": 1.25,
          "perfect-fourth": 1.333, "augmented-fourth": 1.414, "perfect-fifth": 1.5, "golden": 1.618}


def type_scale(base=32, ratio="perfect-fourth"):
    r = RATIOS.get(ratio, ratio) if isinstance(ratio, str) else ratio
    names = ["caption", "small", "body", "lead", "h3", "h2", "h1", "display", "hero"]
    return {n: round(base * r ** (i - 2)) for i, n in enumerate(names)}


# display, text, mood. All on Fontsource under SIL OFL.
PAIRINGS = [
    ("Young Serif", "Hanken Grotesk", "warm, crafted"), ("Fraunces", "Inter", "editorial, friendly"),
    ("Playfair Display", "Source Sans 3", "classic, premium"), ("Gloock", "Epilogue", "fashion, high contrast"),
    ("DM Serif Display", "DM Sans", "modern classic"), ("Unbounded", "Bricolage Grotesque", "loud, youthful"),
    ("Big Shoulders Display", "Archivo", "industrial"), ("Anton", "Inter", "punchy, sporty"),
    ("Caprasimo", "Familjen Grotesk", "playful"), ("Space Grotesk", "Space Mono", "tech"),
    ("Schibsted Grotesk", "Hanken Grotesk", "trustworthy"), ("Bebas Neue", "Montserrat", "bold promo"),
    ("Cormorant Garamond", "Proza Libre", "luxury, calm"), ("Syne", "Manrope", "creative studio"),
    ("Rozha One", "Mukta", "Devanagari display + text"), ("Tiro Devanagari Hindi", "Hind", "Devanagari editorial"),
]


# --- hierarchy -------------------------------------------------------------------------------------

def check_hierarchy(blocks, bg="#ffffff"):
    """blocks: [{"role": "headline", "size": 120, "color": "#111", "bold": True}, ...] (biggest = level 1).
    Returns a list of problems (empty = fine)."""
    issues = []
    sizes = sorted({round(b["size"]) for b in blocks}, reverse=True)
    if len(sizes) > 4:
        issues.append(f"{len(sizes)} text sizes: keep to 3 levels (headline, support, detail) plus a label")
    for big, small in zip(sizes, sizes[1:]):
        if big / small < 1.33:
            issues.append(f"sizes {big}px and {small}px are too close (< 1.33x): merge them or separate further")
    top = [b for b in blocks if round(b["size"]) == sizes[0]] if sizes else []
    if len(top) > 1:
        issues.append("more than one block at the top size: one element should lead")
    for b in blocks:
        if not readable(b.get("color", "#000000"), b.get("bg", bg), b["size"], b.get("bold", False)):
            issues.append(f"{b.get('role', 'text')} ({b['size']}px {b.get('color')}) does not read on {b.get('bg', bg)}: "
                          f"try {fix(b.get('color', '#000000'), b.get('bg', bg), b['size'], b.get('bold', False))}")
    return issues
