"""Rasterise icon SVGs to RGBA without native libraries.

Covers what single-colour icon sets use (Material Design Icons, Tabler, Lucide, Phosphor, Carbon, Iconoir ...):
<path>, <rect>, <circle>, <ellipse>, <line>, <polyline>, <polygon> inside <g>, with fill / stroke /
stroke-width / fill-rule / opacity / transform (matrix, translate, scale, rotate). Gradients, masks, clip paths,
text and filters are not drawn: multi-colour artwork (emoji, illustrations) should come as PNG instead.

If the optional `resvg_py` package is installed it is used instead (full SVG support).
"""
import math
import re
import xml.etree.ElementTree as ET
from io import BytesIO

from PIL import Image, ImageChops, ImageDraw

SS = 4          # supersampling
CURVE_STEPS = 18


def render(svg, size=512, color="#ffffff"):
    """SVG text -> RGBA image `size` px on its long side. currentColor becomes `color`."""
    svg = svg.replace("currentColor", color)
    try:
        import resvg_py   # optional
        png = resvg_py.svg_to_bytes(svg_string=svg, width=size)
        return Image.open(BytesIO(bytes(png))).convert("RGBA")
    except ImportError:
        pass
    root = ET.fromstring(svg)
    vb = [float(v) for v in re.split(r"[\s,]+", (root.get("viewBox") or f"0 0 {_num(root.get('width'), 24)} "
                                                  f"{_num(root.get('height'), 24)}").strip())]
    vx, vy, vw, vh = vb
    k = size / max(vw, vh)
    W, H = max(round(vw * k), 1), max(round(vh * k), 1)
    canvas = Image.new("RGBA", (W * SS, H * SS), (0, 0, 0, 0))
    base = _mul((SS * k, 0, 0, SS * k, -vx * SS * k, -vy * SS * k), (1, 0, 0, 1, 0, 0))
    _walk(root, canvas, base, {"fill": "#000000", "stroke": "none", "stroke-width": "1", "fill-rule": "nonzero",
                               "opacity": "1", "stroke-linecap": "butt", "stroke-linejoin": "miter"})
    return canvas.resize((W, H), Image.LANCZOS)


def _num(v, default=0.0):
    m = re.match(r"\s*(-?[\d.]+)", str(v or ""))
    return float(m.group(1)) if m else default


def _tag(el):
    return el.tag.split("}")[-1]


def _mul(a, b):
    """Affine matrices (a, b, c, d, e, f) as in SVG: x' = a x + c y + e, y' = b x + d y + f; returns a*b."""
    a1, b1, c1, d1, e1, f1 = a
    a2, b2, c2, d2, e2, f2 = b
    return (a1 * a2 + c1 * b2, b1 * a2 + d1 * b2, a1 * c2 + c1 * d2, b1 * c2 + d1 * d2,
            a1 * e2 + c1 * f2 + e1, b1 * e2 + d1 * f2 + f1)


def _transform(text):
    m = (1, 0, 0, 1, 0, 0)
    for name, args in re.findall(r"(\w+)\s*\(([^)]*)\)", text or ""):
        v = [float(x) for x in re.findall(r"-?[\d.]+(?:e-?\d+)?", args)]
        if name == "matrix" and len(v) == 6:
            t = tuple(v)
        elif name == "translate":
            t = (1, 0, 0, 1, v[0], v[1] if len(v) > 1 else 0)
        elif name == "scale":
            t = (v[0], 0, 0, v[1] if len(v) > 1 else v[0], 0, 0)
        elif name == "rotate":
            r = math.radians(v[0])
            t = (math.cos(r), math.sin(r), -math.sin(r), math.cos(r), 0, 0)
            if len(v) == 3:
                t = _mul(_mul((1, 0, 0, 1, v[1], v[2]), t), (1, 0, 0, 1, -v[1], -v[2]))
        else:
            continue
        m = _mul(m, t)
    return m


def _apply(m, pts):
    a, b, c, d, e, f = m
    return [(a * x + c * y + e, b * x + d * y + f) for x, y in pts]


def _style(el, inherited):
    st = dict(inherited)
    for k in ("fill", "stroke", "stroke-width", "fill-rule", "opacity", "fill-opacity", "stroke-linecap",
              "stroke-linejoin"):
        if el.get(k) is not None:
            st[k] = el.get(k)
    for decl in (el.get("style") or "").split(";"):
        k, _, v = decl.partition(":")
        if k.strip() and v.strip():
            st[k.strip()] = v.strip()
    return st


def _walk(el, canvas, m, st):
    for child in el:
        tag = _tag(child)
        if tag in ("defs", "mask", "clipPath", "linearGradient", "radialGradient", "title", "desc", "style"):
            continue
        cm = _mul(m, _transform(child.get("transform")))
        cs = _style(child, st)
        if tag == "g" or tag == "svg":
            _walk(child, canvas, cm, cs)
            continue
        subpaths, closed = _shape(child, tag)
        if subpaths:
            _paint(canvas, [_apply(cm, sp) for sp in subpaths], closed, cs, math.sqrt(abs(cm[0] * cm[3] - cm[1] * cm[2])))


def _shape(el, tag):
    g = lambda k, d=0.0: _num(el.get(k), d)
    if tag == "path":
        return _path(el.get("d") or "")
    if tag == "rect":
        x, y, w, h = g("x"), g("y"), g("width"), g("height")
        rx = g("rx", g("ry")) if el.get("rx") or el.get("ry") else 0
        if not rx:
            return [[(x, y), (x + w, y), (x + w, y + h), (x, y + h)]], [True]
        rx = min(rx, w / 2, h / 2)
        pts = []
        for cx, cy, a0 in ((x + w - rx, y + rx, -90), (x + w - rx, y + h - rx, 0), (x + rx, y + h - rx, 90),
                           (x + rx, y + rx, 180)):
            pts += [(cx + rx * math.cos(math.radians(a0 + i * 90 / 8)), cy + rx * math.sin(math.radians(a0 + i * 90 / 8)))
                    for i in range(9)]
        return [pts], [True]
    if tag in ("circle", "ellipse"):
        cx, cy = g("cx"), g("cy")
        rx, ry = (g("r"), g("r")) if tag == "circle" else (g("rx"), g("ry"))
        return [[(cx + rx * math.cos(t * math.tau / 48), cy + ry * math.sin(t * math.tau / 48)) for t in range(48)]], [True]
    if tag == "line":
        return [[(g("x1"), g("y1")), (g("x2"), g("y2"))]], [False]
    if tag in ("polyline", "polygon"):
        v = [float(x) for x in re.findall(r"-?[\d.]+(?:e-?\d+)?", el.get("points") or "")]
        return [list(zip(v[::2], v[1::2]))], [tag == "polygon"]
    return [], []


def _path(d):
    toks = re.findall(r"[MmLlHhVvCcSsQqTtAaZz]|-?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?", d)
    subs, closed, cur = [], [], []
    x = y = sx = sy = 0.0
    last_c = last_q = None
    cmd = None
    i = 0

    def nums(n):
        nonlocal i
        out = [float(t) for t in toks[i:i + n]]
        i += n
        return out

    while i < len(toks):
        if re.match(r"[A-Za-z]", toks[i]):
            cmd = toks[i]
            i += 1
            if cmd in "Zz":
                if cur:
                    subs.append(cur), closed.append(True)
                cur, x, y = [], sx, sy
                last_c = last_q = None
                continue
        if cmd is None:
            break
        rel = cmd.islower()
        c = cmd.upper()
        ox, oy = (x, y) if rel else (0.0, 0.0)
        if c == "M":
            px, py = nums(2)
            if cur:
                subs.append(cur), closed.append(False)
            x, y = px + ox, py + oy
            sx, sy, cur = x, y, [(x, y)]
            cmd = "l" if rel else "L"
            last_c = last_q = None
        elif c == "L":
            px, py = nums(2)
            x, y = px + ox, py + oy
            cur.append((x, y))
            last_c = last_q = None
        elif c == "H":
            x = nums(1)[0] + (x if rel else 0)
            cur.append((x, y))
            last_c = last_q = None
        elif c == "V":
            y = nums(1)[0] + (y if rel else 0)
            cur.append((x, y))
            last_c = last_q = None
        elif c in "CS":
            if c == "C":
                x1, y1, x2, y2, px, py = nums(6)
                p1 = (x1 + ox, y1 + oy)
            else:
                x2, y2, px, py = nums(4)
                p1 = (2 * x - last_c[0], 2 * y - last_c[1]) if last_c else (x, y)
            p2, p3 = (x2 + ox, y2 + oy), (px + ox, py + oy)
            cur += _bezier((x, y), p1, p2, p3)
            last_c, last_q = p2, None
            x, y = p3
        elif c in "QT":
            if c == "Q":
                x1, y1, px, py = nums(4)
                p1 = (x1 + ox, y1 + oy)
            else:
                px, py = nums(2)
                p1 = (2 * x - last_q[0], 2 * y - last_q[1]) if last_q else (x, y)
            p2 = (px + ox, py + oy)
            cur += [((1 - t) ** 2 * x + 2 * (1 - t) * t * p1[0] + t * t * p2[0],
                     (1 - t) ** 2 * y + 2 * (1 - t) * t * p1[1] + t * t * p2[1])
                    for t in (j / CURVE_STEPS for j in range(1, CURVE_STEPS + 1))]
            last_q, last_c = p1, None
            x, y = p2
        elif c == "A":
            rx, ry, rot, large, sweep, px, py = nums(7)
            p2 = (px + ox, py + oy)
            cur += _arc((x, y), rx, ry, rot, int(large), int(sweep), p2)
            x, y = p2
            last_c = last_q = None
    if cur:
        subs.append(cur), closed.append(False)
    return subs, closed


def _bezier(p0, p1, p2, p3):
    out = []
    for j in range(1, CURVE_STEPS + 1):
        t = j / CURVE_STEPS
        u = 1 - t
        out.append((u ** 3 * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t ** 3 * p3[0],
                    u ** 3 * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t ** 3 * p3[1]))
    return out


def _arc(p1, rx, ry, rot, large, sweep, p2):
    """SVG endpoint arc -> points (implementation notes F.6.5 of the SVG spec)."""
    if rx == 0 or ry == 0 or p1 == p2:
        return [p2]
    phi = math.radians(rot)
    cp, sp = math.cos(phi), math.sin(phi)
    dx, dy = (p1[0] - p2[0]) / 2, (p1[1] - p2[1]) / 2
    x1, y1 = cp * dx + sp * dy, -sp * dx + cp * dy
    rx, ry = abs(rx), abs(ry)
    lam = x1 ** 2 / rx ** 2 + y1 ** 2 / ry ** 2
    if lam > 1:
        rx, ry = rx * math.sqrt(lam), ry * math.sqrt(lam)
    num = rx * rx * ry * ry - rx * rx * y1 * y1 - ry * ry * x1 * x1
    den = rx * rx * y1 * y1 + ry * ry * x1 * x1
    co = math.sqrt(max(num / den, 0)) * (-1 if large == sweep else 1)
    cx1, cy1 = co * rx * y1 / ry, -co * ry * x1 / rx
    cx, cy = cp * cx1 - sp * cy1 + (p1[0] + p2[0]) / 2, sp * cx1 + cp * cy1 + (p1[1] + p2[1]) / 2

    def ang(ux, uy, vx, vy):
        a = math.atan2(ux * vy - uy * vx, ux * vx + uy * vy)
        return a

    t1 = ang(1, 0, (x1 - cx1) / rx, (y1 - cy1) / ry)
    dt = ang((x1 - cx1) / rx, (y1 - cy1) / ry, (-x1 - cx1) / rx, (-y1 - cy1) / ry)
    if not sweep and dt > 0:
        dt -= math.tau
    elif sweep and dt < 0:
        dt += math.tau
    n = max(int(abs(dt) / (math.pi / 16)), 2)
    out = []
    for j in range(1, n + 1):
        t = t1 + dt * j / n
        out.append((cx + rx * math.cos(t) * cp - ry * math.sin(t) * sp, cy + rx * math.cos(t) * sp + ry * math.sin(t) * cp))
    return out


def _color(v):
    from PIL import ImageColor
    try:
        return ImageColor.getrgb(v)
    except ValueError:
        return (0, 0, 0)


def _area(pts):
    return sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(pts, pts[1:] + pts[:1])) / 2


def _paint(canvas, subpaths, closed, st, scale):
    W, H = canvas.size
    op = float(st.get("opacity", 1))
    fill = st.get("fill", "#000000")
    if fill not in ("none", "transparent") and not fill.startswith("url("):
        if st.get("fill-rule", "nonzero") == "evenodd":
            mask = Image.new("L", (W, H), 0)
            for sp in subpaths:
                if len(sp) > 2:
                    m = Image.new("L", (W, H), 0)
                    ImageDraw.Draw(m).polygon(sp, fill=255)
                    mask = ImageChops.logical_xor(mask.convert("1"), m.convert("1")).convert("L")
        else:   # nonzero: true winding number, each simple sub-path adds +1 or -1 by its direction
            import numpy as np
            wind = np.zeros((H, W), np.int16)
            for sp in subpaths:
                if len(sp) > 2:
                    m = Image.new("L", (W, H), 0)
                    ImageDraw.Draw(m).polygon(sp, fill=1)
                    wind += np.asarray(m, np.int16) * (1 if _area(sp) >= 0 else -1)
            mask = Image.fromarray(((wind != 0) * 255).astype(np.uint8), "L")
        _composite(canvas, mask, _color(fill), op * float(st.get("fill-opacity", 1)))
    stroke = st.get("stroke", "none")
    if stroke not in ("none", "transparent") and not stroke.startswith("url("):
        width = max(_num(st.get("stroke-width"), 1) * scale, 1)
        mask = Image.new("L", (W, H), 0)
        d = ImageDraw.Draw(mask)
        rnd = st.get("stroke-linecap") == "round" or st.get("stroke-linejoin") == "round"
        for sp, cl in zip(subpaths, closed):
            pts = sp + [sp[0]] if cl and len(sp) > 1 else sp
            if len(pts) >= 2:
                d.line(pts, fill=255, width=round(width), joint="curve")
            if rnd:
                r = width / 2
                for px, py in pts:
                    d.ellipse((px - r, py - r, px + r, py + r), fill=255)
        _composite(canvas, mask, _color(stroke), op)


def _composite(canvas, mask, rgb, opacity):
    layer = Image.new("RGBA", canvas.size, rgb + (0,))
    layer.putalpha(mask.point(lambda v: int(v * opacity)))
    canvas.alpha_composite(layer)
