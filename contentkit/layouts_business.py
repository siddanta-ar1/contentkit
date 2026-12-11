"""Business-post layouts: what ranks at the top of Canva's business Instagram-post search, rebuilt on our grid.

Measured from 54 top-ranked Canva business templates (research/canva_business_post_templates.csv, 17 post types;
looked at, never downloaded or copied). What those posts do that our editorial layouts did not:

  1. Billboard type     the key word is set as large as the width allows, one line per word, often running
                        into the edge (MEGA / SALE, SUPPORT / SMALL BUSINESS). Headline : body ratio >= 6:1.
  2. Mixed headline     a heavy grotesk plus one word in a contrasting face (serif italic or script):
                        "Sale BLACK FRIDAY", "GRAND Opening", "MEET OUR Team". ~1 in 3 templates.
  3. Offer device       the number never sits in running text: a box, circle or pill holds "UP TO 50% OFF".
  4. CTA as a button    SHOP NOW / APPLY NOW / ORDER NOW / RESERVE is a filled or outlined pill, never a link.
  5. Info chips         the date or place sits in a small pill ("12 MAY", "10 DECEMBER").
  6. Contact strip      phone, web and address on a solid band at the foot (hiring, food, real estate, services).
  7. Floating card      a paper card with rounded corners over a blurred or dimmed photo (testimonial, coming
                        soon, just sold, countdown).
  8. Lists as rows      hiring requirements, services, event dates, "to enter" steps: short rows with a marker.
  9. Centred stacks     about half are centred and symmetric; the rest flush left. Both keep 8-10% margins.
 10. One ornament       sparkles, a ghost word behind the headline, or repeated outline text; never several.

Layouts: promo (sale / offer / launch), announce (coming soon / opening / event / thank you / greeting),
card (testimonial / spotlight / just sold / quote), checklist (hiring / services / schedule / menu / steps).
Every measure derives from `u` (1% of the short side), so they work at any size like the others.
"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

from . import imagefx as fx
from . import typo
from .typo import Style


def _alpha(fg, bg, a):
    f = [int(fg.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4)]
    g = [int(bg.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4)]
    return "#" + "".join(f"{round(x * a + y * (1 - a)):02x}" for x, y in zip(f, g))


def _lum(h):
    r, g, b = (int(h.lstrip("#")[i:i + 2], 16) / 255 for i in (0, 2, 4))
    f = lambda c: c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b)


def contrast(a, b):
    la, lb = sorted((_lum(a), _lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def on(bg, *candidates):
    """The candidate colour that reads best on bg."""
    return max(candidates, key=lambda c: contrast(c, bg))


def _em_style(b, base_font, size, color, accent, tracking=-30, leading=0.92, upper=False):
    """Mixed headline: *word* switches to the brand's contrasting face when it has one, else to the accent colour."""
    em_font = b.display_em if b.display_em and b.display_em != base_font else None
    em_color = accent if accent and contrast(accent, "#ffffff") != contrast(color, "#ffffff") else None
    return Style(base_font, size, tracking=tracking, leading=leading, color=color, upper=upper,
                 em_font=em_font, em_color=em_color if em_font is None else (em_color or color))


# --- primitives ---------------------------------------------------------------------

def pill(p, text, x, top, fill=None, fg="#ffffff", outline=None, size=None, align="left", width=None):
    """A button or chip. Returns its box. align centres/rights it inside [x, x+width]."""
    u = p.u
    st = Style(p.brand.text_strong, size or max(2.3 * u, 12), tracking=70, upper=True, color=fg, balance=False)
    blk = typo.layout(text, st, 10_000)
    cap = typo.cap_height(st.font, st.size)
    padx, pady = 3.2 * u, 1.9 * u
    w, h = blk.width + 2 * padx, cap + 2 * pady
    if align == "center":
        x = x + ((width or 0) - w) / 2
    elif align == "right":
        x = x + (width or 0) - w
    box = (x, top, x + w, top + h)
    p.draw.rounded_rectangle(box, radius=h / 2, fill=fill, outline=outline,
                             width=max(p.hair * 2, round(0.25 * u)) if outline else 0)
    typo.draw(p.draw, blk, x + padx, top + pady)
    return box


def rounded_photo(p, path, rect, radius, focus=(0.5, 0.5), look=None, blur=0, dim=0.0, dim_color=None):
    x0, y0, x1, y1 = (round(v) for v in rect)
    img = fx.cover(Image.open(path), x1 - x0, y1 - y0, focus, p.zoom)
    img = fx.grade(img, look if look is not None else p.brand.look)
    if blur:
        img = img.filter(ImageFilter.GaussianBlur(blur))
    if dim:
        img = Image.blend(img, Image.new("RGB", img.size, dim_color or p.brand.ink), dim)
    mask = Image.new("L", img.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, img.width - 1, img.height - 1), radius=radius, fill=255)
    p.img.paste(img, (x0, y0), mask if radius else None)
    return (x0, y0, x1, y1)


def background_photo(p, path, focus=(0.5, 0.5), look=None, blur=0, dim=0.0):
    """Full bleed, evenly dimmed (centred type needs an even ground, not an edge gradient)."""
    return rounded_photo(p, path, (0, 0, p.W, p.H), 0, focus, look, blur, dim)


def sparkle(p, cx, cy, r, color):
    """Four-point star, the most used ornament in the reference set."""
    k = r * 0.22
    pts = [(cx, cy - r), (cx + k, cy - k), (cx + r, cy), (cx + k, cy + k), (cx, cy + r), (cx - k, cy + k),
           (cx - r, cy), (cx - k, cy - k)]
    p.draw.polygon(pts, fill=color)


def stars(p, n, x, top, size, color, total=5, align="left", width=None):
    import math
    gap = size * 0.28
    full = total * size + (total - 1) * gap
    if align == "center":
        x += ((width or 0) - full) / 2
    for i in range(total):
        cx, cy, r = x + i * (size + gap) + size / 2, top + size / 2, size / 2
        pts = [(cx + (r if j % 2 == 0 else r * 0.45) * math.sin(math.pi * j / 5),
                cy - (r if j % 2 == 0 else r * 0.45) * math.cos(math.pi * j / 5)) for j in range(10)]
        if i < n:
            p.draw.polygon(pts, fill=color)
        else:
            p.draw.polygon(pts, outline=color, width=max(1, round(size / 14)))
    return top + size


def badge(p, cx, cy, r, big, small_top="", small_bottom="", fill=None, fg=None, shape="circle"):
    """Offer badge: UP TO / 50% / OFF in a circle or a starburst."""
    import math
    b = p.brand
    fill = fill or b.accent
    fg = fg or on(fill, b.paper, b.ink, "#ffffff")
    if shape == "burst":
        n = 14
        pts = [(cx + (r if j % 2 == 0 else r * 0.86) * math.cos(math.pi * j / n),
                cy + (r if j % 2 == 0 else r * 0.86) * math.sin(math.pi * j / n)) for j in range(2 * n)]
        p.draw.polygon(pts, fill=fill)
        r *= 0.84
    else:
        p.draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=fill)
    inner = r * 1.5
    lab = Style(b.text_strong, max(r * 0.17, 10), tracking=80, upper=True, color=fg, balance=False)
    big_st = Style(b.heavy, r * 0.75, tracking=-30, leading=0.9, color=fg)
    blk = typo.fit(big, big_st, inner, max_lines=1)
    top_blk = typo.layout(small_top, lab, inner) if small_top else None
    bot_blk = typo.layout(small_bottom, lab, inner) if small_bottom else None
    gap = r * 0.12
    total = blk.height + sum(x.height + gap for x in (top_blk, bot_blk) if x)
    y = cy - total / 2
    if top_blk:
        y = typo.draw(p.draw, top_blk, cx - inner / 2, y, inner, "center") + gap
    y = typo.draw(p.draw, blk, cx - inner / 2, y, inner, "center")
    if bot_blk:
        typo.draw(p.draw, bot_blk, cx - inner / 2, y + gap, inner, "center")


def contact_bar(p, items, bg, fg):
    """Solid band at the foot with phone / web / place, separated by thin bars. Returns the band's top."""
    u = p.u
    items = [str(i) for i in items if i]
    if not items:
        return p.y0 + p.h
    st = Style(p.brand.text_strong, max(2.1 * u, 11), tracking=20, color=fg, balance=False)
    cap = typo.cap_height(st.font, st.size)
    band_h = max(cap + 5.6 * u, p.y0 + p.h - p.bottom + cap + 3.2 * u)
    top = p.y0 + p.h - band_h
    p.fill(bg, (0, top, p.W, p.H))
    sep = 2.4 * u
    blocks = [typo.layout(t, st, p.inner_w) for t in items]
    while len(blocks) > 1 and sum(b.width for b in blocks) + sep * 2 * (len(blocks) - 1) > p.inner_w:
        blocks.pop()                        # drop the last item rather than shrink type below legibility
    total = sum(b.width for b in blocks) + sep * 2 * (len(blocks) - 1)
    x = p.left + (p.inner_w - total) / 2
    ty = top + ((min(band_h, cap + 5.6 * u) if p.tall else band_h) - cap) / 2   # 9:16: stay above the app's UI
    for i, blk in enumerate(blocks):
        typo.draw(p.draw, blk, x, ty)
        x += blk.width
        if i < len(blocks) - 1:
            p.draw.rectangle((x + sep - p.hair, ty - 0.4 * u, x + sep + p.hair, ty + cap + 0.4 * u),
                             fill=_alpha(fg, bg, 0.5))
            x += sep * 2
    return top


def billboard(p, text, x, top, width, color, max_h, font=None, max_lines=3, em_color=None, align="left"):
    """One line per word group, each line as wide as the column: the 'MEGA / SALE' stack. Returns bottom."""
    b, u = p.brand, p.u
    font = font or b.heavy
    words = str(text).replace("*", "").split()
    if not words:
        return top
    if len(words) > 4 or len(" ".join(words)) > 24:
        # a sentence is not a billboard: one heavy size for every line, still as big as the space allows
        st = Style(font, 22 * u, tracking=-35, leading=0.9, upper=True, color=color, em_font=font, em_color=em_color)
        blk = typo.fit(text, st, width, height=max_h, max_lines=max_lines + 1, min_size=round(3 * u))
        return typo.draw(p.draw, blk, x, top, width, align)
    # group words into lines so short words share a line (balanced at a nominal size)
    probe = typo.layout(" ".join(words), Style(font, 20 * u, tracking=-30, upper=True), width)
    groups = [" ".join(w.text for w in line) for line in probe.lines][:max_lines]
    if len(probe.lines) > max_lines:
        groups = [" ".join(w.text for w in line) for line in probe.lines[:max_lines - 1]]
        groups.append(" ".join(w.text for line in probe.lines[max_lines - 1:] for w in line))
    emph = {w.strip("*.,!").upper() for w in str(text).split() if w.startswith("*")}
    gap = 1.2 * u
    blocks = []
    for g in groups:
        st = Style(font, 60 * u, tracking=-35, leading=0.86, upper=True, color=color, balance=False)
        if em_color and g.upper() in emph:
            st.color = em_color
        blocks.append(typo.fit(g, st, width, max_lines=1, min_size=round(4 * u)))
    total = sum(bl.height for bl in blocks) + gap * (len(blocks) - 1)
    if total > max_h:                        # too tall: scale every line down by the same factor
        k = max_h / total
        blocks = [typo.layout(g, bl.style.scaled(bl.style.size * k), width) for g, bl in zip(groups, blocks)]
    y = top
    for bl in blocks:
        y = typo.draw(p.draw, bl, x, y, width, align) + gap
    return y - gap


def _logo_lum(img):
    px = [(r, g, b_) for r, g, b_, a in img.getdata() if a > 128]
    if not px:
        return 0.5
    m = [sum(ch) / len(px) for ch in zip(*px)]
    return _lum("#" + "".join(f"{round(x):02x}" for x in m))


def logo(p, x, top, height, ground, align="left", width=None, color=None):
    """The brand logo, or its name as a wordmark. A logo that would vanish on the ground (dark logo on a dark
    photo) sits on a small paper chip instead of being recoloured."""
    b = p.brand
    if b.logo and Path(b.logo).exists():
        im = Image.open(b.logo).convert("RGBA")
        im.thumbnail((10_000, round(height * 1.25)), Image.LANCZOS)
        lx = {"left": x, "center": x + ((width or 0) - im.width) / 2, "right": x + (width or 0) - im.width}[align]
        l_logo = _logo_lum(im)
        l_ground = _lum(ground)
        if (max(l_logo, l_ground) + 0.05) / (min(l_logo, l_ground) + 0.05) < 2.2:
            pad = height * 0.45
            p.draw.rounded_rectangle((lx - pad, top - pad * 0.7, lx + im.width + pad, top + im.height + pad * 0.7),
                                     radius=(im.height + pad * 1.4) / 2, fill=b.paper)
        p.img.paste(im, (round(lx), round(top)), im)
        return
    if b.name:
        blk = typo.layout(b.name, Style(b.display, height * 1.3, tracking=-5, color=color or on(ground, b.paper, b.ink)),
                          width or p.inner_w)
        typo.draw(p.draw, blk, x, top, width or blk.width, align)


def _wordmark_center(p, top, color, height, ground=None):
    b = p.brand
    if b.logo and Path(b.logo).exists():
        return logo(p, p.left, top, height, ground or b.paper, "center", p.inner_w)
    elif b.name:
        blk = typo.layout(b.name, Style(b.display, height * 1.3, tracking=-5, color=color), p.inner_w)
        typo.draw(p.draw, blk, p.left, top, p.inner_w, "center")


def _cta(c):
    return (c.get("cta") or "").strip()


def _contact(p, c):
    if c.get("contact") is not None:
        return [x for x in c["contact"] if x]
    return [x for x in (p.brand.handle, p.brand.url) if x]


# --- layouts --------------------------------------------------------------------------

def promo(p, c):
    """Sale / offer / launch. Without a photo: accent ground, billboard headline, offer box, button.
    With a photo: paper ground, billboard headline, rounded photo with a circular offer badge on its corner."""
    b, u = p.brand, p.u
    offer = (c.get("offer") or c.get("price") or "").strip()
    has_img = bool(c.get("image"))
    bg = b.paper if has_img else b.accent
    fg = on(bg, b.ink, b.paper, "#ffffff")
    p.fill(bg)
    contact = _contact(p, c)
    # header row: wordmark left, date/kicker right (tracked caps, the reference's 3-slot top line)
    p.wordmark(p.left, p.top, fg, height=2.8 * u, width=p.span(0, 6))
    p.label(c.get("date") or c.get("kicker"), p.col(6), p.top, fg, p.span(6, 12), "right")
    head_top = p.top + 9 * u
    if c.get("date") and c.get("kicker"):
        head_top = p.label(c["kicker"], p.left, p.top + 7 * u, b.accent if has_img else fg, p.inner_w) + 3.5 * u
    head_color = b.accent if has_img and contrast(b.accent, bg) >= 3 else fg
    bottom = contact_bar(p, contact, b.ink if has_img else fg, b.paper if has_img else bg) if c.get("contact_bar") \
        else p.bottom
    max_head = p.h * (0.3 if has_img else 0.36)
    head_bottom = billboard(p, c["title"], p.left, head_top, p.inner_w, head_color, max_head,
                            em_color=None if has_img else on(bg, b.ink, b.paper))
    btn_h = typo.cap_height(b.text_strong, max(2.3 * u, 12)) + 3.8 * u
    foot_top = bottom - (4 * u if c.get("contact_bar") else 0) - btn_h
    if has_img:
        ph_top, ph_bottom = head_bottom + 4.5 * u, foot_top - 5 * u
        rounded_photo(p, c["image"], (p.left, ph_top, p.right, ph_bottom), 2.4 * u, c.get("focus", (0.5, 0.5)),
                      c.get("look"))
        if offer:
            r = min(p.span(0, 4) / 2, (ph_bottom - ph_top) * 0.3)
            label_top, label_bottom = _offer_words(c)
            badge(p, p.right - r * 0.9, ph_top + r * 0.9, r, offer, label_top, label_bottom, fill=b.accent,
                  shape=c.get("badge", "circle"))
    else:
        mid_top, mid_bottom = head_bottom + 6 * u, foot_top - 6 * u
        x_body = p.left
        if offer:                            # offer box: paper rectangle, small label over the big number
            box_w = p.span(0, 7)
            label_top, label_bottom = _offer_words(c)
            lab = Style(b.text_strong, 2.4 * u, tracking=70, upper=True, color=bg, balance=False)
            big = typo.fit(offer, Style(b.heavy, 16 * u, tracking=-40, leading=0.9, color=bg), box_w - 6 * u,
                           height=(mid_bottom - mid_top) * 0.6, max_lines=1)
            parts = [typo.layout(t, lab, box_w - 6 * u) for t in (label_top, label_bottom) if t]
            box_h = big.height + sum(x.height + 2.2 * u for x in parts) + 7 * u
            by = mid_top + max(0, (mid_bottom - mid_top - box_h) / 2)
            p.fill(fg, (p.left, by, p.left + box_w, by + box_h))
            y = by + 3.5 * u
            if label_top:
                y = typo.draw(p.draw, parts[0], p.left + 3 * u, y) + 2.2 * u
            y = typo.draw(p.draw, big, p.left + 3 * u, y)
            if label_bottom:
                typo.draw(p.draw, parts[-1], p.left + 3 * u, y + 2.2 * u)
            x_body = p.col(7) + p.gut / 2
            mid_top = by
        if c.get("body"):
            w = p.right - x_body
            st = Style(b.text_strong, 2.6 * u, tracking=10, leading=1.3, color=fg, balance=False,
                       upper=bool(offer))
            blk = typo.fit(c["body"], st, w, height=max(mid_bottom - mid_top, 6 * u), min_size=round(1.9 * u))
            typo.draw(p.draw, blk, x_body, mid_top + (1.5 * u if offer else 0), w, "right" if offer else "left")
    if _cta(c):
        pill(p, _cta(c), p.left, foot_top, fill=fg, fg=bg)
    if not c.get("contact_bar") and contact:
        p.label(contact[0], p.col(6), foot_top + btn_h / 2 - 0.8 * u, fg, p.span(6, 12), "right")


def _offer_words(c):
    """'Up to 50% off' -> ('UP TO', 'OFF') around the number the badge shows big."""
    return (c.get("offer_label") or "").strip(), (c.get("offer_note") or "").strip()


def announce(p, c):
    """Coming soon, grand opening, event, thank you, greeting. Centred stack: label, mixed headline, date chip,
    one line of body, button. On a photo the whole picture is dimmed evenly; on paper a ghost word sits behind."""
    b, u = p.brand, p.u
    has_img = bool(c.get("image"))
    if has_img:
        background_photo(p, c["image"], c.get("focus", (0.5, 0.5)), c.get("look"), dim=c.get("dim", 0.56))
        bg_ref, fg = b.ink, b.paper
    else:
        p.fill(b.paper)
        bg_ref, fg = b.paper, b.ink
    accent = b.accent if contrast(b.accent, bg_ref) >= 3 else fg
    label_color = fg if has_img else accent          # small type on a photo stays in the light colour
    contact = _contact(p, c)
    ghost = (c.get("ghost") or "").strip()
    if not has_img and ghost:                # one huge tinted word behind the headline, running off both sides
        st = Style(b.heavy, 46 * u, tracking=-40, leading=0.85, upper=True, color=_alpha(b.ink, b.paper, 0.045))
        blk = typo.fit(ghost, st, p.w * 1.2, max_lines=1)
        typo.draw(p.draw, blk, p.x0 - p.w * 0.1, p.y0 + p.h * 0.47 - blk.height / 2, p.w * 1.2, "center")
    if not has_img and c.get("ornament", "sparkle") == "sparkle":
        sparkle(p, p.left + 2 * u, p.top + 14 * u, 3.2 * u, b.accent)
        sparkle(p, p.left + 5.2 * u, p.top + 18.5 * u, 1.2 * u, b.accent)
        sparkle(p, p.right - 3 * u, p.bottom - 20 * u, 4 * u, b.accent)
    _wordmark_center(p, p.top, fg, 3 * u, ground=bg_ref)
    foot = p.bottom
    if contact:
        p.label("  ·  ".join(contact[:2]), p.left, p.bottom - 1.6 * u, fg, p.inner_w, "center")
        foot = p.bottom - 7 * u
    # measure the stack, then centre it in the space between the wordmark and the footer
    col = p.span(1, 11)
    kick = c.get("kicker")
    head_st = _em_style(b, b.display, 22 * u, fg, accent, tracking=-25, leading=0.95)
    head = typo.fit(c["title"], head_st, col, height=p.h * 0.36, max_lines=4)
    body = None
    if c.get("body"):
        body = typo.fit(c["body"], Style(b.text, 2.7 * u, leading=1.4, color=_alpha(fg, bg_ref, 0.85), balance=True),
                        p.span(2, 10), height=12 * u, min_size=round(2 * u))
    chip_h = typo.cap_height(b.text_strong, 2.2 * u) + 3.8 * u
    lab = p.label_style(label_color)
    parts = [(typo.cap_height(lab.font, lab.size) + 4 * u) if kick else 0, head.height,
             (chip_h + 5 * u) if c.get("date") else 0, (body.height + 5 * u) if body else 0,
             (chip_h + 6 * u) if _cta(c) else 0]
    total = sum(parts)
    space_top, space_bottom = p.top + 10 * u, foot - 4 * u
    y = space_top + max(0, (space_bottom - space_top - total) / 2)
    if kick:
        y = p.label(kick, p.left, y, label_color, p.inner_w, "center") + 4 * u
    y = typo.draw(p.draw, head, p.left + (p.inner_w - col) / 2, y, col, "center")
    if c.get("date"):
        pill(p, c["date"], p.left, y + 5 * u, fill=None, outline=fg, fg=fg, size=2.2 * u, align="center",
             width=p.inner_w)
        y += chip_h + 5 * u
    if body:
        y = typo.draw(p.draw, body, p.col(2), y + 5 * u, p.span(2, 10), "center")
    if _cta(c):
        pill(p, _cta(c), p.left, y + 6 * u, fill=accent if has_img else b.ink,
             fg=on(accent if has_img else b.ink, b.paper, b.ink), align="center", width=p.inner_w)


def card(p, c):
    """Testimonial / spotlight / just sold / quote: a rounded paper card floats over the blurred photo.
    The sharp photo sits in the card's top when there is one; stars only when a real rating is given."""
    b, u = p.brand, p.u
    has_img = bool(c.get("image"))
    if has_img:
        background_photo(p, c["image"], c.get("focus", (0.5, 0.5)), c.get("look"), blur=3.2 * u, dim=0.35)
    else:
        p.fill(b.accent)
    ground = b.ink if has_img else b.accent
    over = on(ground, b.paper, b.ink, "#ffffff")
    logo(p, p.left, p.top, 2.8 * u, ground, width=p.span(0, 6), color=over)
    p.label(c.get("kicker"), p.col(6), p.top, over, p.span(6, 12), "right")
    contact = _contact(p, c)
    if contact:
        p.label(contact[0], p.left, p.bottom - 1.6 * u, over, p.inner_w, "center")
    cx0, cx1 = p.left + 2 * u, p.right - 2 * u
    cy0, cy1 = p.top + 9 * u, p.bottom - 8 * u
    pad = 5 * u
    inner_w = cx1 - cx0 - 2 * pad
    ink = b.ink
    # measure content first so the card hugs it (centred vertically)
    show_photo = has_img and c.get("photo_in_card", True)
    photo_h = (cy1 - cy0) * 0.4 if show_photo else 0
    rating = c.get("rating")
    star_h = 3.6 * u if rating else 0
    head = typo.fit(c["title"], _em_style(b, b.display, 7.5 * u, ink, b.accent, tracking=-15, leading=1.02), inner_w,
                    height=(cy1 - cy0) * 0.22, max_lines=3)
    body = None
    if c.get("body"):
        body = typo.fit(c["body"], Style(b.text, 2.7 * u, leading=1.45, color=_alpha(ink, b.paper, 0.82),
                                         balance=True), inner_w, height=(cy1 - cy0) * 0.26, min_size=round(2 * u))
    chip_h = typo.cap_height(b.text_strong, 2.1 * u) + 3.8 * u
    who = c.get("author") or _cta(c)
    content = (photo_h + 4.5 * u if show_photo else 0) + (star_h + 3.5 * u if rating else 0) + head.height + \
        ((body.height + 3.5 * u) if body else 0) + ((chip_h + 4.5 * u) if who else 0)
    card_h = min(cy1 - cy0, content + 2 * pad)
    top = cy0 + (cy1 - cy0 - card_h) / 2
    shadow = Image.new("L", (p.W, p.H), 0)
    ImageDraw.Draw(shadow).rounded_rectangle((cx0, top + 1.2 * u, cx1, top + card_h + 1.6 * u), radius=3 * u, fill=90)
    shadow = shadow.filter(ImageFilter.GaussianBlur(2.2 * u))
    p.img.paste(Image.new("RGB", p.img.size, "#000000"), (0, 0), shadow)
    p.draw = ImageDraw.Draw(p.img)
    p.draw.rounded_rectangle((cx0, top, cx1, top + card_h), radius=3 * u, fill=b.paper)
    y = top + pad
    if show_photo:
        rounded_photo(p, c["image"], (cx0 + pad, y, cx1 - pad, y + photo_h), 2 * u, c.get("focus", (0.5, 0.5)),
                      c.get("look"))
        y += photo_h + 4.5 * u
    if rating:
        stars(p, int(rating), cx0 + pad, y, star_h, b.accent if contrast(b.accent, b.paper) >= 2 else ink,
              align="center", width=inner_w)
        y += star_h + 3.5 * u
    y = typo.draw(p.draw, head, cx0 + pad, y, inner_w, "center")
    if body:
        y = typo.draw(p.draw, body, cx0 + pad, y + 3.5 * u, inner_w, "center")
    if who:
        pill(p, who, cx0 + pad, y + 4.5 * u, outline=ink, fg=ink, size=2.1 * u, align="center", width=inner_w)
    if not has_img:
        sparkle(p, cx1 - 0.5 * u, top + 0.5 * u, 3.4 * u, over)
        sparkle(p, cx0 + 0.5 * u, top + card_h - 0.5 * u, 2.4 * u, over)


def checklist(p, c):
    """Hiring, services, opening hours, event dates, menu, 'how to enter'. Heavy headline, rows with a marker,
    a button, and the contact strip at the foot. Rows written 'date | text' get a date column."""
    b, u = p.brand, p.u
    ink, paper = b.ink, b.paper
    p.fill(paper)
    accent_text = b.accent if contrast(b.accent, paper) >= 3 else ink
    p.wordmark(p.left, p.top, ink, height=2.8 * u, width=p.span(0, 6))
    p.label(c.get("kicker"), p.col(6), p.top, accent_text, p.span(6, 12), "right")
    contact = _contact(p, c)
    bar_top = contact_bar(p, contact, ink, paper) if contact else p.bottom
    has_img = bool(c.get("image"))
    text_cols = (0, 7) if has_img else (0, 12)
    tw = p.span(*text_cols)
    head = typo.fit(c["title"], _em_style(b, b.heavy, 15 * u, ink, b.accent, tracking=-40, leading=0.92), tw,
                    height=p.h * 0.28, max_lines=4)
    y = typo.draw(p.draw, head, p.left, p.top + 9 * u)
    if c.get("body"):
        bs = Style(b.text, 2.6 * u, leading=1.4, color=_alpha(ink, paper, 0.78), balance=False)
        blk = typo.fit(c["body"], bs, tw, height=9 * u, min_size=round(2 * u))
        y = typo.draw(p.draw, blk, p.left, y + 4 * u)
    rows = [str(x) for x in (c.get("points") or []) if str(x).strip()][:6]
    btn_h = typo.cap_height(b.text_strong, max(2.3 * u, 12)) + 3.8 * u
    rows_bottom = bar_top - 6 * u - (btn_h + 4.5 * u if _cta(c) else 0)
    list_top = y + 6 * u
    if has_img:
        rounded_photo(p, c["image"], (p.col(7) + p.gut, p.top + 9 * u, p.x0 + p.w, rows_bottom), 0,
                      c.get("focus", (0.5, 0.5)), c.get("look"))
    if rows:
        dated = all("|" in r for r in rows)
        avail = rows_bottom - list_top
        row_h = min(avail / len(rows), 12 * u)
        st = Style(b.text_strong, min(3.4 * u, row_h * 0.36), leading=1.2, color=ink, balance=False)
        ls = Style(b.heavy, st.size, tracking=-10, color=accent_text)
        if dated:                            # the lead column is as wide as its longest entry (at most 40%)
            widest = max(typo.layout(r.partition("|")[0].strip(), ls, tw).width for r in rows)
            marker_w = min(widest + 3 * u, tw * 0.4)
        else:
            marker_w = 5 * u
        for i, r in enumerate(rows):
            ry = list_top + i * row_h
            p.rule(p.left, ry, tw, _alpha(ink, paper, 0.2))
            lead, _, text = r.partition("|") if dated else ("", "", r)
            blk = typo.fit(text.strip(), st, tw - marker_w, height=row_h - 2 * u, max_lines=2, min_size=round(1.9 * u))
            ty = ry + (row_h - blk.height) / 2
            if dated:
                lb = typo.fit(lead.strip(), ls, marker_w - 2 * u, max_lines=1, min_size=round(1.9 * u))
                typo.draw(p.draw, lb, p.left, ty + (blk.cap - lb.cap))
            else:
                d = 2.6 * u
                cy = ry + row_h / 2
                p.draw.ellipse((p.left, cy - d / 2, p.left + d, cy + d / 2), fill=b.accent)
            typo.draw(p.draw, blk, p.left + marker_w, ty)
        p.rule(p.left, list_top + len(rows) * row_h, tw, _alpha(ink, paper, 0.2))
    if _cta(c):
        pill(p, _cta(c), p.left, bar_top - 6 * u - btn_h, fill=b.accent, fg=on(b.accent, paper, ink, "#ffffff"))


LAYOUTS = {"promo": promo, "announce": announce, "card": card, "checklist": checklist}
REQUIRED = {"promo": ("title",), "announce": ("title",), "card": ("title",), "checklist": ("title",)}
