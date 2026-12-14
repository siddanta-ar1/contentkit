"""Premium type: the "super premium" reel look as recipe elements.

Massive ultra-heavy sans hero words (Poppins Black), small italic-serif connectors (Instrument Serif Italic), one
glowing accent colour, thin glowing light-lines, pixel glints, pill tags and caption lines with a highlighted keyword.
Devanagari words switch to Mukta ExtraBold (hero) or the serif's Devanagari partner. Fonts come through
fonts.font_file, so Poppins and Mukta are fetched once from Fontsource (or `contentkit font Poppins --weight 900`).

  elements:
    - {type: hero, text: "a *taste of*\\nkathmandu", style: gold, behind: true}   # *x* = serif connector inside the stack
    - {type: hero, text: "live\\nkitchen", sizes: [1, 0.45], accent: false}      # per-line size, ivory instead of accent
    - {type: connector, text: "above the", pos: [0.5, 0.27]}
    - {type: caption, text: "modern *Asian* in the city centre"}                # *keyword* takes the accent + glow
    - {type: pill, text: "Thamel Kitchen", num: "01"}                            # num: accent disc, else a pixel bullet
    - {type: lightline, pts: [[-0.04, 0.5], [0.35, 0.56], [0.8, 0.2], [1.04, 0.12]]}   # cubic bezier, frame fractions
    - {type: glints, pos: [0.5, 0.36], spread: 0.3, count: 14}                    # pixel squares + 4-point sparkles

`style:` gold | electric-blue | amber | brand (brand.yaml accent; the default). A recipe can set `premium: gold` once.
`behind: true` tucks a hero word behind the subject: a subject mask from Apple Vision (macOS 14+, pyobjc), else a
depth model (transformers Depth-Anything-V2-Small), else it stays in front. It only tucks while every letter keeps
>= 85% of its ink visible (MIN_VISIBLE); otherwise the word stays in front.
"""
import io
import random
import re
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from . import typo
from .fonts import devanagari_for

PAIRING = {"hero": "Poppins:black", "serif": "Instrument Serif:italic", "deva": "Mukta:extrabold",
           "ui": "Poppins:semibold"}
PRESETS = {"gold": {"accent": "#f3c66b", "glow": "#ffb341", "ink": "#fff7e8"},
           "electric-blue": {"accent": "#2e7cff", "glow": "#5aa0ff", "ink": "#ffffff"},
           "amber": {"accent": "#ffab2e", "glow": "#ff7a00", "ink": "#fff4e2"}}
TYPES = ("hero", "connector", "pill", "caption", "lightline", "glints")
FULL_FRAME = ("lightline", "glints")   # drawn at frame size, placed at 0,0
DEFAULT_POS = {"hero": (0.5, 0.36), "connector": (0.5, 0.27), "pill": (0.5, 0.64), "caption": (0.5, 0.76)}
DEFAULT_SIZE = {"hero": 0.24, "connector": 0.095, "pill": 0.032, "caption": 0.05}   # font px as a share of width
DEFAULT_ANIM = {"hero": "pop", "connector": "fade", "pill": "slide", "caption": "fade", "lightline": "fade",
                "glints": "fade"}
MIN_VISIBLE = 0.85
_DEVA = re.compile("[ऀ-ॿ]")


def palette(style, brand):
    if style in PRESETS:
        return PRESETS[style]
    if style in (None, "brand", "brand-accent"):
        return {"accent": brand.accent, "glow": brand.accent, "ink": "#ffffff"}
    raise SystemExit(f"unknown premium style '{style}': gold, electric-blue, amber or brand")


def _rgb(c):
    c = c.lstrip("#")
    return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))


def _font(kind, text, px):
    spec = PAIRING[kind]
    if _DEVA.search(text):
        spec = PAIRING["deva"] if kind == "hero" else devanagari_for(spec)
    return typo.load(spec, px)


def _kw(text):
    return {"language": "ne"} if _DEVA.search(text) else {}


def _tint(mask, color, k=1.0):
    im = Image.new("RGBA", mask.size, _rgb(color) + (0,))
    im.putalpha(mask.point(lambda v: int(v * k)))
    return im


def _render(rows, pal, lead=0.92, shadow=0.42, max_w=None):
    """rows: [[(text, kind, px, hi)]] stacked and centred. hi = accent colour + glow. Returns a cropped RGBA image with
    the ink alpha in .info["ink"] (for the behind-subject letter check)."""
    d0 = ImageDraw.Draw(Image.new("L", (1, 1)))
    if max_w:   # shrink the whole block to fit the safe width
        widest = max(sum(d0.textlength(t, font=_font(k, t, px), **_kw(t)) for t, k, px, _ in r) +
                     0.25 * max(px for *_, px, _ in r) * (len(r) - 1) for r in rows)
        if widest > max_w:
            rows = [[(t, k, px * max_w / widest, hi) for t, k, px, hi in r] for r in rows]
    big = max(px for r in rows for _, _, px, _ in r)
    m = int(big * 0.45) + 30
    widths = [sum(d0.textlength(t, font=_font(k, t, px), **_kw(t)) for t, k, px, _ in r) +
              0.25 * max(px for *_, px, _ in r) * (len(r) - 1) for r in rows]
    W = int(max(widths)) + 2 * m
    H = int(sum(max(px for *_, px, _ in r) * lead for r in rows) + big * 0.35) + 2 * m
    ink, glow = Image.new("L", (W, H), 0), Image.new("L", (W, H), 0)
    fill = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    di, dg, df = ImageDraw.Draw(ink), ImageDraw.Draw(glow), ImageDraw.Draw(fill)
    y = m
    for r, rw in zip(rows, widths):
        rpx = max(px for *_, px, _ in r)
        y += rpx * lead
        x = (W - rw) / 2
        for t, k, px, hi in r:
            f, kw = _font(k, t, px), _kw(t)
            color = pal["accent"] if hi else pal["ink"]
            di.text((x, y), t, font=f, fill=255, anchor="ls", **kw)
            df.text((x, y), t, font=f, fill=_rgb(color) + (255,), anchor="ls", **kw)
            if hi:
                dg.text((x, y), t, font=f, fill=255, anchor="ls", **kw)
            x += d0.textlength(t, font=f, **kw) + 0.25 * rpx
    out = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    if shadow:   # soft drop shadow for busy footage
        sh = ink.filter(ImageFilter.GaussianBlur(big * 0.08 + 3))
        out.alpha_composite(_tint(sh, "#000000", shadow), (0, int(big * 0.04) + 3))
    if glow.getbbox():   # tight + wide halo, accent glow colour
        out.alpha_composite(_tint(glow.filter(ImageFilter.GaussianBlur(big * 0.16 + 6)), pal["glow"], 0.8))
        out.alpha_composite(_tint(glow.filter(ImageFilter.GaussianBlur(big * 0.045 + 3)), pal["glow"], 0.9))
    out.alpha_composite(fill)
    box = out.getbbox()
    out, ink = out.crop(box), ink.crop(box)
    out.info["ink"] = np.asarray(ink)
    return out


def _segments(line, kind, px, hi):
    """'a *taste of*' -> heavy/hi segments with *...* as small serif connectors."""
    out = []
    for k, part in enumerate(re.split(r"\*([^*]+)\*", line)):
        if part.strip():
            out.append((part.strip(), "serif", px * 0.42, False) if k % 2 else (part.strip(), kind, px, hi))
    return out


def _caption_rows(text, px, max_w):
    words = text.split()
    f = _font("ui", text, px)
    d0 = ImageDraw.Draw(Image.new("L", (1, 1)))
    if d0.textlength(text.replace("*", ""), font=f) > max_w and len(words) > 3:   # two balanced lines
        half = len(text) / 2
        acc, cut = 0, 1
        for i, wd in enumerate(words[:-1]):
            acc += len(wd) + 1
            if acc >= half:
                cut = i + 1
                break
        lines = [" ".join(words[:cut]), " ".join(words[cut:])]
    else:
        lines = [" ".join(words)]
    rows, on = [], False   # a *span* can hold several words and cross the line wrap
    for ln in lines:
        row = []
        for w in ln.split():
            opens = not on and w.startswith("*")
            hi = on or opens
            on = hi and not (w[1:] if opens else w).endswith("*")
            row.append((w.strip("*"), "ui", px, hi))
        rows.append(row)
    return rows


def _bezier(p, n=240):
    p = np.array(p, np.float32)
    t = np.linspace(0, 1, n)[:, None]
    return (1 - t) ** 3 * p[0] + 3 * (1 - t) ** 2 * t * p[1] + 3 * (1 - t) * t ** 2 * p[2] + t ** 3 * p[3]


def _lightline(e, w, h, pal):
    pts = e.get("pts", [[-0.04, 0.52], [0.35, 0.58], [0.8, 0.24], [1.04, 0.14]])
    line = [tuple(xy) for xy in _bezier([(x * w, y * h) for x, y in pts])]
    core = Image.new("L", (w, h), 0)
    ImageDraw.Draw(core).line(line, fill=255, width=int(e.get("width", 4)), joint="curve")
    out = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    out.alpha_composite(_tint(core.filter(ImageFilter.GaussianBlur(12)), pal["glow"], 0.9))
    out.alpha_composite(_tint(core.filter(ImageFilter.GaussianBlur(4)), pal["accent"], 1.0))
    out.alpha_composite(_tint(core, "#ffffff", 0.75))   # hot white core
    return out


def _glints(e, w, h, pal):
    rnd = random.Random(e.get("seed", 7))
    cx, cy = e.get("pos", (0.5, 0.36))
    spread, u = float(e.get("spread", 0.3)), w / 100
    core = Image.new("L", (w, h), 0)
    d = ImageDraw.Draw(core)
    for _ in range(int(e.get("count", 14))):
        x, y = (cx + rnd.uniform(-spread, spread)) * w, (cy + rnd.uniform(-spread, spread) * 0.6) * h
        s = rnd.uniform(0.35, 0.9) * u
        if rnd.random() < 0.6:   # pixel square
            d.rectangle((x - s / 2, y - s / 2, x + s / 2, y + s / 2), fill=255)
        else:                     # thin 4-point sparkle
            d.line([(x - 3 * s, y), (x + 3 * s, y)], fill=255, width=max(1, int(s / 4)))
            d.line([(x, y - 3 * s), (x, y + 3 * s)], fill=255, width=max(1, int(s / 4)))
            d.ellipse((x - s / 3, y - s / 3, x + s / 3, y + s / 3), fill=255)
    out = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    out.alpha_composite(_tint(core.filter(ImageFilter.GaussianBlur(u * 0.9)), pal["glow"], 0.9))
    out.alpha_composite(_tint(core, pal["accent"]))
    return out


def _pill(e, pal, px):
    text = e.get("text", "")
    f = _font("ui", text, px)
    d0 = ImageDraw.Draw(Image.new("L", (1, 1)))
    tw, ph, m = d0.textlength(text, font=f, **_kw(text)), int(px * 1.9), int(px)
    lead = ph if e.get("num") else int(px * 1.1)
    pw = int(tw + lead + px * 1.6)
    W, H = pw + 2 * m, ph + 2 * m
    glow = Image.new("L", (W, H), 0)
    ImageDraw.Draw(glow).rounded_rectangle((m, m, m + pw, m + ph), ph // 2, outline=255, width=4)
    out = _tint(glow.filter(ImageFilter.GaussianBlur(px * 0.3)), pal["glow"], 0.9)
    d = ImageDraw.Draw(out)
    d.rounded_rectangle((m, m, m + pw, m + ph), ph // 2, fill=(8, 10, 18, 205), outline=_rgb(pal["accent"]) + (255,),
                        width=2)
    cy = m + ph / 2
    if e.get("num"):
        r = ph * 0.38
        d.ellipse((m + ph / 2 - r, cy - r, m + ph / 2 + r, cy + r), fill=_rgb(pal["accent"]) + (255,))
        d.text((m + ph / 2, cy), str(e["num"]), font=_font("ui", "0", px * 0.8), fill=(20, 14, 6, 255), anchor="mm")
    else:   # pixel bullet
        s = px * 0.36
        d.rectangle((m + px * 0.8 - s / 2, cy - s / 2, m + px * 0.8 + s / 2, cy + s / 2), fill=_rgb(pal["accent"]) + (255,))
    d.text((m + lead + px * 0.6, cy), text, font=f, fill=_rgb(pal["ink"]) + (255,), anchor="lm", **_kw(text))
    return out


def draw(e, w, h, brand):
    """A premium element as an RGBA image (elements.draw hands these types over)."""
    t = e["type"]
    pal = palette(e.get("style"), brand)
    px = w * float(e.get("size", DEFAULT_SIZE.get(t, 0.1)))
    safe = w * 0.84   # words stay inside x 90-990 on a 1080 frame
    if t == "hero":
        lines = str(e.get("text", "")).split("\n")
        sizes = e.get("sizes") or [1] * len(lines)
        hi = e.get("accent", True)
        return _render([_segments(ln, "hero", px * float(k), hi) for ln, k in zip(lines, sizes)], pal, max_w=safe)
    if t == "connector":
        return _render([[(str(e.get("text", "")), "serif", px, bool(e.get("accent", False)))]], pal, max_w=safe)
    if t == "caption":
        return _render(_caption_rows(str(e.get("text", "")), px, safe), pal, lead=1.25, shadow=0.75, max_w=safe)
    if t == "pill":
        return _pill(e, pal, px)
    if t == "lightline":
        return _lightline(e, w, h, pal)
    if t == "glints":
        return _glints(e, w, h, pal)
    raise SystemExit(f"unknown premium element '{t}'")


# --- behind the subject -------------------------------------------------------------------------------------------

def _vision_mask(rgb):
    """Apple Vision foreground-instance matte (macOS 14+), float 0..1 at frame size; None when unavailable/no subject."""
    try:
        import Quartz
        import Vision
    except ImportError:
        return None
    buf = io.BytesIO()
    Image.fromarray(rgb).save(buf, "PNG")
    data = Quartz.CFDataCreate(None, buf.getvalue(), len(buf.getvalue()))
    cg = Quartz.CGImageSourceCreateImageAtIndex(Quartz.CGImageSourceCreateWithData(data, None), 0, None)
    handler = Vision.VNImageRequestHandler.alloc().initWithCGImage_options_(cg, None)
    req = Vision.VNGenerateForegroundInstanceMaskRequest.alloc().init()
    ok, _ = handler.performRequests_error_([req], None)
    if not ok or not req.results():
        return None
    obs = req.results()[0]
    r = obs.generateScaledMaskForImageForInstances_fromRequestHandler_error_(obs.allInstances(), handler, None)
    pb = r[0] if isinstance(r, tuple) else r
    if pb is None:
        return None
    Quartz.CVPixelBufferLockBaseAddress(pb, 1)
    mw, mh = Quartz.CVPixelBufferGetWidth(pb), Quartz.CVPixelBufferGetHeight(pb)
    st = Quartz.CVPixelBufferGetBytesPerRow(pb)
    raw = Quartz.CVPixelBufferGetBaseAddress(pb).as_buffer(st * mh)
    m = np.frombuffer(raw, np.float32, count=st * mh // 4).reshape(mh, st // 4)[:, :mw].copy()
    Quartz.CVPixelBufferUnlockBaseAddress(pb, 1)
    img = Image.fromarray(np.clip(m * 255, 0, 255).astype(np.uint8)).resize((rgb.shape[1], rgb.shape[0]))
    return np.asarray(img, np.float32) / 255


def _depth_mask(rgb, band):
    """Near-subject mask from Depth-Anything-V2-Small (if transformers + torch are installed), split by Otsu inside the
    type band; None when the split is unclear."""
    try:
        import cv2
        from transformers import pipeline
    except ImportError:
        return None
    d = pipeline("depth-estimation", model="depth-anything/Depth-Anything-V2-Small-hf")(Image.fromarray(rgb))["depth"]
    disp = np.asarray(d.convert("L").resize((rgb.shape[1], rgb.shape[0])))
    x0, y0, x1, y1 = band
    b = disp[max(y0, 0):y1, max(x0, 0):x1]
    if b.size < 100:
        return None
    thr, _ = cv2.threshold(b, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    near = b > thr
    if not (0.04 < near.mean() < 0.8) or b[near].mean() - b[~near].mean() < 35:
        return None
    m = cv2.morphologyEx((disp > thr).astype(np.float32), cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    return np.clip(cv2.GaussianBlur(m, (0, 0), 3), 0, 1)


def subject_mask(rgb, band):
    """Frame-sized 0..1 subject mask: Apple Vision, else a depth model, else None (type stays in front)."""
    m = _vision_mask(rgb)
    return m if m is not None else _depth_mask(rgb, band)


def tuck(img, x, y, mask):
    """The element with the subject cut out of it, placed at (x, y) over a frame-sized mask; None when any letter
    would keep less than MIN_VISIBLE of its ink."""
    import cv2
    ink = img.info.get("ink")
    if ink is None:
        return None
    H, W = mask.shape
    m = np.zeros((img.height, img.width), np.float32)
    sx0, sy0, sx1, sy1 = max(x, 0), max(y, 0), min(x + img.width, W), min(y + img.height, H)
    if sx1 > sx0 and sy1 > sy0:
        m[sy0 - y:sy1 - y, sx0 - x:sx1 - x] = mask[sy0:sy1, sx0:sx1]
    n, lab = cv2.connectedComponents((ink > 153).astype(np.uint8))
    for c in range(1, n):
        px = lab == c
        if px.sum() > 200 and 1 - m[px].mean() < MIN_VISIBLE:
            return None
    a = np.asarray(img).copy()
    a[..., 3] = (a[..., 3] * (1 - m)).astype(np.uint8)
    return Image.fromarray(a, "RGBA")


def scene_frame(scene, t, w, h):
    """The scene's picture at t seconds, cover-cropped to w x h like the render; None for cards/layouts.
    shortcut: ignores speed ramps and zoom moves; upgrade by grabbing the rendered base clip instead."""
    from . import imagefx, vision
    focus = tuple(scene.get("focus", (0.5, 0.5)))
    if scene.get("video"):
        arr = vision.frame_at(scene["video"], float(scene.get("start", 0)) + t, width=w)
        return None if arr is None else np.asarray(imagefx.cover(Image.fromarray(arr), w, h, focus))
    if scene.get("image"):
        return np.asarray(imagefx.cover(Image.open(scene["image"]), w, h, focus))
    return None


def behind(img, e, scene, at, w, h):
    """Tuck `img` behind the scene's subject when a mask is available and the letters stay readable, else unchanged.
    shortcut: one mask from the frame where the word lands, so a subject that moves a lot drifts off the cut;
    upgrade to a per-frame matte track (alphamerge) for long holds on moving subjects."""
    px, py = e.get("pos", DEFAULT_POS.get(e["type"], (0.5, 0.5)))
    x, y = round(px * w - img.width / 2), round(py * h - img.height / 2)
    frame = scene_frame(scene, at + 0.25, w, h)   # just after the pop settles
    mask = None if frame is None else subject_mask(frame, (x, y, x + img.width, y + img.height))
    if mask is None:
        print(f"  premium: no subject mask for '{e.get('text', '')}', kept in front", file=sys.stderr)
        return img
    out = tuck(img, x, y, mask)
    if out is None:
        print(f"  premium: '{e.get('text', '')}' would lose >{1 - MIN_VISIBLE:.0%} of a letter, kept in front",
              file=sys.stderr)
    return img if out is None else out
