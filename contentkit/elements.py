"""Animated graphic elements for video scenes: the stickers, badges and icons editors drop on a reel.

  elements:
    - {type: emoji, char: "🔥", at: 0.4, pos: [0.78, 0.3], size: 0.2}
    - {type: sticker, text: "NEW", at: 0.2, anim: pop, tilt: -8}
    - {type: price, text: "Rs 1,999", was: "Rs 2,499", at: 1.0}
    - {type: arrow, at: 0.8, pos: [0.4, 0.55], angle: 225}     # points down-left
    - {type: check, text: "Free delivery", at: 0.6}            # also: cross
    - {type: stars, rating: 4.8, text: "120 reviews"}
    - {type: pin, text: "Thamel, Kathmandu"}
    - {type: follow, text: "@yourshop"}                         # also: subscribe, like
    - {type: speech, text: "wait for it…"}
    - {type: countdown, from: 3, at: 0, step: 0.6}
    - {type: sparkles} · {type: confetti} · {type: rec}
    - {type: icon, icon: "mdi:truck-fast", text: "Free delivery"}  # any of 200k Iconify icons (sources/icons.py)
    - {type: emoji, char: "🔥", set: noto-animated}               # moving emoji (Noto Animated, CC BY)
    - {type: gif, file: dance.gif}                               # any animated GIF/WebP with transparency
    - {type: logo, file: googleplay.svg, text: "Available on Google Play"}   # a brand mark in its own colours
    - {type: hero, text: "a *taste of*\nkathmandu", style: gold, behind: true}   # premium type: see premium.py
      (also connector, caption, pill, lightline, glints)

Emoji come from an open set so they look the same everywhere: fluent-3d (default), noto, twemoji, openmoji,
noto-animated, or `system` for the installed colour-emoji font. Recipes can set `emoji_set:` once.

Common keys: at / until (seconds into the scene), pos [x, y] (centre, 0-1 of the frame), size (share of
the frame width), anim (pop | slide | bounce | fade | shake | float | none), sfx (a sound name, or null).
Colours come from the brand (accent, ink, paper) unless `color` is given.
Every element comes with a matching sound (pop, cha-ching, ding, buzzer, sparkle, click, tick ...).
"""
import math
import random
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from . import premium, typo
from .formats import safe_zone
from .layouts import Page

SOUNDS = {"logo": "pop", "icon": "pop", "gif": "pop", "emoji": "pop", "sticker": "pop", "price": "cha-ching", "arrow": "swish", "check": "ding",
          "cross": "buzzer", "stars": "sparkle", "pin": "pop", "follow": "click", "subscribe": "click",
          "like": "pop", "speech": "pop", "sparkles": "sparkle", "confetti": "confetti", "countdown": "tick",
          "rec": None}
DEFAULT_POS = {"logo": (0.5, 0.78), "icon": (0.76, 0.3), "gif": (0.72, 0.32), "emoji": (0.78, 0.3), "sticker": (0.74, 0.22), "price": (0.7, 0.62), "arrow": (0.5, 0.5),
               "check": (0.5, 0.62), "cross": (0.5, 0.62), "stars": (0.5, 0.68), "pin": (0.5, 0.2),
               "follow": (0.5, 0.74), "subscribe": (0.5, 0.74), "like": (0.82, 0.6), "speech": (0.5, 0.3),
               "countdown": (0.5, 0.45)}
DEFAULT_SIZE = {"logo": 0.2, "icon": 0.16, "gif": 0.3, "emoji": 0.18, "sticker": 0.3, "price": 0.42, "arrow": 0.22, "check": 0.7, "cross": 0.7,
                "stars": 0.62, "pin": 0.62, "follow": 0.5, "subscribe": 0.5, "like": 0.16, "speech": 0.6,
                "countdown": 0.4}
EMOJI_FONTS = ["/System/Library/Fonts/Apple Color Emoji.ttc", "/usr/share/fonts/truetype/noto/NotoColorEmoji.ttf",
               "/usr/share/fonts/noto/NotoColorEmoji.ttf", "C:/Windows/Fonts/seguiemj.ttf"]


def _rgba(c, a=255):
    c = c.lstrip("#")
    return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4)) + (a,)


def _font(brand, size, w, h, strong=True):
    st = Page(w, h, brand).body_style("#ffffff", size, strong=strong)
    return typo.load(st.font, st.size)


def _text_size(d, text, font):
    b = d.textbbox((0, 0), text, font=font, anchor="ls")
    return b[2] - b[0], -b[1]


def _pill(text, font, fg, bg, pad, radius=None, outline=None, icon=None, icon_img=None):
    tmp = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    tw, th = _text_size(tmp, text, font)
    iw = th * 1.3 if icon or icon_img else 0
    W, H = int(tw + iw + pad * 2.4), int(th + pad * 2)
    img = Image.new("RGBA", (W + 8, H + 8), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    r = radius if radius is not None else H / 2
    d.rounded_rectangle((4, 4, 4 + W, 4 + H), r, fill=bg, outline=outline, width=max(2, int(pad / 5)) if outline else 0)
    x = 4 + pad * 1.2
    if icon:
        icon(d, x, 4 + H / 2, th)
        x += iw
    elif icon_img:
        ic = icon_img.resize((round(th * 1.05), round(th * 1.05 * icon_img.height / icon_img.width)), Image.LANCZOS)
        img.alpha_composite(ic, (int(x), int(4 + H / 2 - ic.height / 2)))
        x += iw
    d.text((x, 4 + H / 2 + th / 2), text, font=font, fill=fg, anchor="ls")
    return img


def _check_icon(color):
    def draw(d, x, cy, s):
        d.line([(x, cy), (x + s * 0.35, cy + s * 0.35), (x + s * 0.95, cy - s * 0.4)], fill=color, width=max(3, int(s / 6)),
               joint="curve")
    return draw


def _cross_icon(color):
    def draw(d, x, cy, s):
        k, wd = s * 0.38, max(3, int(s / 6))
        d.line([(x, cy - k), (x + 2 * k, cy + k)], fill=color, width=wd)
        d.line([(x, cy + k), (x + 2 * k, cy - k)], fill=color, width=wd)
    return draw


def _star(img, cx, cy, r, fill, frac=1.0, empty=(255, 255, 255, 90)):
    pts = []
    for k in range(10):
        a = -math.pi / 2 + k * math.pi / 5
        rr = r if k % 2 == 0 else r * 0.45
        pts.append((cx + rr * math.cos(a), cy + rr * math.sin(a)))
    ImageDraw.Draw(img).polygon(pts, fill=empty)
    if frac > 0:
        layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
        ImageDraw.Draw(layer).polygon(pts, fill=fill)
        clip = Image.new("RGBA", img.size, (0, 0, 0, 0))
        clip.paste(layer.crop((0, 0, int(cx - r + 2 * r * frac), img.height)), (0, 0))
        img.alpha_composite(clip)


def _emoji(char, px, emoji_set="fluent-3d"):
    if emoji_set and emoji_set != "system":
        try:
            from .sources import emoji as emoji_src
            f = emoji_src.get(char, emoji_set)
            if f.suffix == ".svg":
                from .svgraster import render
                img = render(f.read_text(), px * 2)
            else:
                img = Image.open(f).convert("RGBA")
            box = img.getbbox()
            img = img.crop(box) if box else img
            return img.resize((px, max(1, round(px * img.height / img.width))), Image.LANCZOS)
        except Exception:   # offline or not in that set: the installed emoji font
            pass
    for path in EMOJI_FONTS:
        if Path(path).exists():
            for size in (160, 137, 109, 96, 64):          # bitmap emoji fonts only render at their strike sizes
                try:
                    f = ImageFont.truetype(path, size)
                    img = Image.new("RGBA", (size * 2, size * 2), (0, 0, 0, 0))
                    ImageDraw.Draw(img).text((size // 2, size // 2), char, font=f, embedded_color=True)
                    box = img.getbbox()
                    if box:
                        img = img.crop(box)
                        return img.resize((px, max(1, round(px * img.height / img.width))), Image.LANCZOS)
                except OSError:
                    continue
    raise SystemExit("no colour emoji font found (install Noto Color Emoji); use a sticker instead")


def _logo_image(path, px):
    path = Path(path)
    if path.suffix.lower() == ".svg":
        from .svgraster import render
        return render(path.read_text(), px, "#000000")
    img = Image.open(path).convert("RGBA")
    img.thumbnail((px, px), Image.LANCZOS)
    return img


def _logo(e, w, h, brand, u, size):
    """A brand mark in its own colours (svgl.app SVG or any PNG): alone, or beside a line on a paper pill."""
    if not e.get("file"):
        raise SystemExit("a logo element needs `file:` (an .svg or .png)")
    if e.get("text"):
        k = float(e.get("scale", 1))
        return _pill(e["text"], _font(brand, 4.4 * u * k, w, h), _rgba(brand.ink), _rgba(e.get("bg", brand.paper), 240),
                     2 * u * k, icon_img=_logo_image(e["file"], 256))
    return _logo_image(e["file"], round(w * size))


def draw(e, w, h, brand):
    """The element as an RGBA image (before animation)."""
    t = e["type"]
    if t in premium.TYPES:
        return premium.draw(e, w, h, brand)
    u = w / 100
    size = float(e.get("size", DEFAULT_SIZE.get(t, 0.3)))
    accent, ink, paper = e.get("color", brand.accent), brand.ink, brand.paper
    if t == "emoji":
        return _emoji(e.get("char", "🔥"), round(w * size), e.get("set", "fluent-3d"))
    if t == "logo":
        return _logo(e, w, h, brand, u, size)
    if t == "icon":
        from .sources import icons
        name = e.get("icon", "mdi:star")
        if e.get("text"):
            k = float(e.get("scale", 1))   # 1.5-2 for a pill that must read on a phone in a fast montage
            f = _font(brand, 4.4 * u * k, w, h)
            ic = icons.png(name, 256, e.get("icon_color", accent))
            return _pill(e["text"], f, _rgba(ink), _rgba(e.get("bg", paper), 240), 2 * u * k, icon_img=ic)
        s_ = round(w * size)
        if e.get("badge", True):   # white icon on an accent disc
            out = Image.new("RGBA", (s_, s_), (0, 0, 0, 0))
            ImageDraw.Draw(out).ellipse((0, 0, s_ - 1, s_ - 1), fill=_rgba(e.get("bg", accent)))
            ic = icons.png(name, round(s_ * 0.56), e.get("icon_color", "#ffffff"))
            out.alpha_composite(ic, ((s_ - ic.width) // 2, (s_ - ic.height) // 2))
            return out
        return icons.png(name, s_, e.get("icon_color", accent))
    if t in ("sticker", "price", "follow", "subscribe", "check", "cross", "pin", "speech"):
        f = _font(brand, 5.2 * u * size / DEFAULT_SIZE.get(t, 0.3) ** 0.5 if t == "sticker" else 4.4 * u, w, h)
        if t == "sticker":
            img = _pill(e.get("text", "NEW").upper(), _font(brand, 6 * u, w, h), _rgba(paper), _rgba(accent), 2.2 * u,
                        radius=1.6 * u, outline=_rgba(paper))
            return img.rotate(float(e.get("tilt", -7)), expand=True, resample=Image.BICUBIC)
        if t == "price":
            big = _font(brand, 7.5 * u, w, h)
            img = _pill(e.get("text", "Rs 999"), big, _rgba(ink), _rgba(accent if accent != ink else paper), 2.4 * u,
                        radius=1.2 * u)
            if e.get("was"):
                small = _font(brand, 3.6 * u, w, h, strong=False)
                d0 = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
                sw, sh = _text_size(d0, e["was"], small)
                out = Image.new("RGBA", (max(img.width, int(sw + 4 * u)), img.height + int(sh + 3 * u)), (0, 0, 0, 0))
                d = ImageDraw.Draw(out)
                d.text((2 * u, sh + u), e["was"], font=small, fill=_rgba(paper), anchor="ls", stroke_width=2,
                       stroke_fill=_rgba(ink))
                d.line([(1.5 * u, sh * 0.6 + u), (2.5 * u + sw, sh * 0.6 + u)], fill=_rgba("#ff2b2b"), width=max(3, int(u / 2)))
                out.alpha_composite(img, (0, int(sh + 2 * u)))
                img = out
            return img.rotate(float(e.get("tilt", -4)), expand=True, resample=Image.BICUBIC)
        if t in ("check", "cross"):
            col = "#1fbf5a" if t == "check" else "#ff3b30"
            icon = (_check_icon if t == "check" else _cross_icon)(_rgba("#ffffff"))
            badge = _pill(e.get("text", ""), f, _rgba(ink), _rgba(paper), 2.2 * u, icon=None)
            s = badge.height - 8
            out = Image.new("RGBA", (badge.width + s + int(u), badge.height), (0, 0, 0, 0))
            d = ImageDraw.Draw(out)
            d.ellipse((4, 4, 4 + s, 4 + s), fill=_rgba(col))
            icon(d, 4 + s * 0.24, 4 + s / 2 + s * 0.02, s * 0.5)
            out.alpha_composite(badge, (s + int(u), 0))
            return out if e.get("text") else out.crop((0, 0, s + 8, out.height))
        if t == "pin":
            def pin(d, x, cy, s):
                d.ellipse((x, cy - s * 0.75, x + s, cy + s * 0.25), fill=_rgba(accent))
                d.polygon([(x + s * 0.12, cy + s * 0.05), (x + s * 0.88, cy + s * 0.05), (x + s / 2, cy + s * 0.75)], fill=_rgba(accent))
                d.ellipse((x + s * 0.32, cy - s * 0.43, x + s * 0.68, cy - s * 0.07), fill=_rgba(paper))
            return _pill(e.get("text", "Kathmandu"), f, _rgba(ink), _rgba(paper, 240), 2 * u, icon=pin)
        if t in ("follow", "subscribe"):
            bg = "#ff0033" if t == "subscribe" else accent
            def plus(d, x, cy, s):
                k = s * 0.4
                d.line([(x + k, cy - k), (x + k, cy + k)], fill=_rgba("#ffffff"), width=max(3, int(s / 6)))
                d.line([(x, cy), (x + 2 * k, cy)], fill=_rgba("#ffffff"), width=max(3, int(s / 6)))
            return _pill(e.get("text", "Subscribe" if t == "subscribe" else "Follow"), f, _rgba("#ffffff"), _rgba(bg),
                         2.2 * u, icon=plus)
        if t == "speech":
            img = _pill(e.get("text", "…"), f, _rgba(ink), _rgba("#ffffff"), 2.4 * u, radius=3 * u)
            out = Image.new("RGBA", (img.width, img.height + int(4 * u)), (0, 0, 0, 0))
            out.alpha_composite(img, (0, 0))
            d = ImageDraw.Draw(out)
            bx = img.width * 0.22
            d.polygon([(bx, img.height - 6), (bx + 4 * u, img.height - 6), (bx - u, img.height + 3.5 * u)], fill=_rgba("#ffffff"))
            return out
    if t == "like":
        s = round(w * size)
        img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        r = s * 0.27
        d.ellipse((s * 0.08, s * 0.12, s * 0.08 + 2 * r, s * 0.12 + 2 * r), fill=_rgba("#ff2d55"))
        d.ellipse((s * 0.92 - 2 * r, s * 0.12, s * 0.92, s * 0.12 + 2 * r), fill=_rgba("#ff2d55"))
        d.polygon([(s * 0.1, s * 0.42), (s * 0.9, s * 0.42), (s * 0.5, s * 0.9)], fill=_rgba("#ff2d55"))
        return img
    if t == "stars":
        rating = float(e.get("rating", 5))
        r = w * size / 12
        img = Image.new("RGBA", (int(r * 11.5), int(r * 2.4 + (6 * u if e.get("text") else 0))), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        for k in range(5):
            _star(img, r * 1.15 + k * r * 2.25, r * 1.2, r, _rgba("#ffc107"), frac=min(max(rating - k, 0), 1))
        if e.get("text"):
            f = _font(brand, 3.6 * u, w, h)
            d.text((img.width / 2, r * 2.4 + 4.6 * u), e["text"], font=f, fill=_rgba("#ffffff"), anchor="ms",
                   stroke_width=max(2, int(u / 3)), stroke_fill=_rgba(ink))
        return img
    if t == "arrow":
        s = round(w * size)
        img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        col, wd = _rgba(e.get("color", "#ff2b2b")), max(6, s // 11)
        pts = [(s * 0.15 + s * 0.6 * k / 12, s * 0.5 - s * 0.18 * math.sin(math.pi * k / 12)) for k in range(13)]
        d.line(pts, fill=col, width=wd, joint="curve")
        tip = pts[-1]
        d.polygon([(tip[0] + s * 0.14, tip[1]), (tip[0] - s * 0.04, tip[1] - s * 0.13), (tip[0] - s * 0.04, tip[1] + s * 0.13)], fill=col)
        return img.rotate(-float(e.get("angle", 0)), expand=True, resample=Image.BICUBIC)
    if t == "countdown":
        f = _font(brand, w * size * 0.8, w, h)
        img = Image.new("RGBA", (round(w * size), round(w * size)), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.ellipse((0, 0, img.width - 1, img.height - 1), fill=_rgba(accent, 235))
        d.text((img.width / 2, img.height / 2), str(e.get("text", "3")), font=f, fill=_rgba(paper), anchor="mm")
        return img
    if t == "sparkles":
        rnd = random.Random(e.get("seed", 3))
        img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        for _ in range(int(e.get("count", 9))):
            cx, cy, r = rnd.uniform(0.1, 0.9) * w, rnd.uniform(0.15, 0.75) * h, rnd.uniform(1.2, 3.4) * u
            d.polygon([(cx, cy - r), (cx + r * 0.22, cy - r * 0.22), (cx + r, cy), (cx + r * 0.22, cy + r * 0.22),
                       (cx, cy + r), (cx - r * 0.22, cy + r * 0.22), (cx - r, cy), (cx - r * 0.22, cy - r * 0.22)],
                      fill=_rgba(e.get("color", "#fff6c9")))
        return img
    if t == "confetti":
        rnd = random.Random(e.get("seed", 5))
        img = Image.new("RGBA", (w, int(h * 1.6)), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        cols = [brand.accent, "#ffd23f", "#3bceac", "#ee4266", "#540d6e", "#ffffff"]
        for _ in range(int(e.get("count", 140))):
            x, y, s = rnd.uniform(0, w), rnd.uniform(0, img.height), rnd.uniform(0.8, 1.8) * u
            a = rnd.uniform(0, math.pi)
            pts = [(x + s * math.cos(a + k * math.pi / 2) * (1 if k % 2 else 0.45),
                    y + s * math.sin(a + k * math.pi / 2) * (1 if k % 2 else 0.45)) for k in range(4)]
            d.polygon(pts, fill=_rgba(rnd.choice(cols)))
        return img
    if t == "rec":
        z = safe_zone(w, h, "universal")
        img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        m, L, wd = 6 * u, 9 * u, max(3, int(u / 2))
        top, bot = max(z["top"], m * 2), h - max(z["bottom"], m * 2)
        for (x, y, sx, sy) in ((m, top, 1, 1), (w - m, top, -1, 1), (m, bot, 1, -1), (w - m, bot, -1, -1)):
            d.line([(x, y + sy * L), (x, y), (x + sx * L, y)], fill=_rgba("#ffffff"), width=wd)
        f = _font(brand, 3.6 * u, w, h)
        d.ellipse((m + 2 * u, top + 3 * u, m + 4.6 * u, top + 5.6 * u), fill=_rgba("#ff2b2b"))
        d.text((m + 5.8 * u, top + 5.4 * u), e.get("text", "REC"), font=f, fill=_rgba("#ffffff"), anchor="ls")
        return img
    raise SystemExit(f"unknown element type '{t}'")


def _expand(elements, dur):
    """countdown -> one number per step."""
    out = []
    for e in elements:
        e = dict(e)
        if e["type"] == "countdown" and "text" not in e:
            start, step = float(e.get("at", 0)), float(e.get("step", 0.6))
            for k, n in enumerate(range(int(e.get("from", 3)), 0, -1)):
                out.append({**e, "text": str(n), "at": start + k * step, "until": start + (k + 1) * step})
            continue
        out.append(e)
    return out


def _anim(e, at):
    """(scale expr or None, x offset expr, y offset expr) in overlay/scale time t."""
    T = f"max(t-{at:.3f},0)"
    a = e.get("anim", {"sparkles": "fade", "confetti": "fall", "rec": "none", "arrow": "slide",
                       **premium.DEFAULT_ANIM}.get(e["type"], "pop"))
    if a == "pop":
        return f"if(lt({T},0.12),0.35+0.85*{T}/0.12,if(lt({T},0.22),1.2-2*({T}-0.12),1))", "0", "0"
    if a == "slide":
        p = f"min({T}/0.28,1)"
        return None, f"W*0.5*(1-(3*pow({p},2)-2*pow({p},3)))", "0"
    if a == "bounce":
        return None, "0", f"0-H*0.05*abs(sin({T}*11))*exp(-{T}*4.5)"
    if a == "shake":
        return None, f"W*0.012*sin({T}*70)*exp(-{T}*3)", "0"
    if a == "float":
        return "if(lt(" + T + ",0.12),0.35+0.85*" + T + "/0.12,if(lt(" + T + ",0.22),1.2-2*(" + T + "-0.12),1))", "0", \
            f"H*0.006*sin({T}*3.2)"
    return None, "0", "0"


def _moving_file(e):
    """The animated file behind an element, or None: gif elements, and emoji from the noto-animated set."""
    if e["type"] == "gif":
        if not e.get("file"):
            raise SystemExit("a gif element needs `file:` (an animated .gif or .webp with transparency)")
        return str(e["file"])
    if e["type"] == "emoji" and e.get("set") == "noto-animated":
        try:
            from .sources import emoji as emoji_src
            return str(emoji_src.get(e.get("char", "🔥"), "noto-animated", "gif"))
        except Exception:
            return None
    return None


def overlay_graph(scene, w, h, fps, dur, brand, platform, work, i, last, n_in):
    """Animated elements for one scene. Returns (inputs, graph parts, last label, next input index)."""
    inputs, graph = [], []
    for k, e in enumerate(_expand(scene.get("elements") or [], dur)):
        if e["type"] == "emoji" and "set" not in e and scene.get("emoji_set"):
            e = {**e, "set": scene["emoji_set"]}
        if e["type"] in premium.TYPES and "style" not in e and scene.get("premium"):
            e = {**e, "style": scene["premium"]}
        at = float(e.get("at", 0))
        until = min(float(e.get("until", dur)), dur)
        moving = _moving_file(e)
        if moving:   # animated GIF / WebP: looped, sized, and started when the element appears
            px = round(w * float(e.get("size", DEFAULT_SIZE.get(e["type"], 0.3))))
            inputs += ["-ignore_loop", 0, "-t", dur, "-i", moving]
            f = f"[{n_in}:v]fps={fps},setpts=PTS-STARTPTS+{at:.3f}/TB,format=rgba,scale={px}:-2"
        else:
            img = draw(e, w, h, brand)
            if e.get("behind"):
                img = premium.behind(img, e, scene, at, w, h)
            png = Path(work) / f"el_{i:03d}_{k}.png"
            img.save(png)
            inputs += ["-loop", 1, "-framerate", fps, "-t", dur, "-i", png]
            f = f"[{n_in}:v]format=rgba"
        sc, dx, dy = _anim(e, at)
        if e.get("anim", premium.DEFAULT_ANIM.get(e["type"])) == "fade" or e["type"] == "sparkles":
            f += f",fade=t=in:st={at:.3f}:d=0.25:alpha=1"
        if until < dur - 0.05:
            f += f",fade=t=out:st={max(until - 0.12, at):.3f}:d=0.12:alpha=1"
        if sc:   # last: frame-size-changing scale must come after every fixed-size filter
            f += f",scale=w='max(2,trunc(iw*({sc})/2)*2)':h=-2:eval=frame"
        f += f"[el{n_in}]"
        if e["type"] in ("sparkles", "rec", *premium.FULL_FRAME):
            x, y = "0", "0"
            enable = f"between(t,{at:.3f},{until:.3f})" + (f"*lt(mod(t-{at:.3f},0.9),0.6)" if e["type"] == "sparkles" else "")
        elif e["type"] == "confetti":
            x, y = "0", f"-h+(H+h)*min(max(t-{at:.3f},0)/{max(until - at, 0.5):.3f},1)"
            enable = f"between(t,{at:.3f},{until:.3f})"
        else:
            px, py = e.get("pos", DEFAULT_POS.get(e["type"], premium.DEFAULT_POS.get(e["type"], (0.5, 0.5))))
            x, y = f"{px}*W-w/2+({dx})", f"{py}*H-h/2+({dy})"
            enable = f"between(t,{at:.3f},{until:.3f})"
        graph.append(f"{f};{last}[el{n_in}]overlay=x='{x}':y='{y}':eval=frame:enable='{enable}'[elo{n_in}]")
        last, n_in = f"[elo{n_in}]", n_in + 1
    return inputs, graph, last, n_in


def cues(scene, dur):
    """Sounds that come with elements: (name, seconds into scene, volume)."""
    out = []
    for e in _expand(scene.get("elements") or [], dur):
        snd = e.get("sfx", SOUNDS.get(e["type"]))
        if snd:
            out.append((snd, float(e.get("at", 0)), float(e.get("sfx_volume", 0.6))))
    return out
