"""An editor's eye for the effects in motionfx / elements / kits: decisions made from the footage.

  sequence(style, n)        a transition per cut from an edit style (energetic, smooth, cinematic ...):
                            no back-to-back repeats, the strongest hit on the first cut after the hook and
                            on every 4th cut (the bar), something calmer into the last shot (the CTA)
  motion_direction(...)     which way the picture is moving at the end of a clip (phase correlation), so a
                            `whip` continues the camera move instead of fighting it
  face_focus(...)           where the main face sits in the framed shot, so a zoom_to / dramatic-zoom lands
                            on it instead of the frame centre
  quiet_spot(...)           the emptiest of a few safe spots for an element (`pos: auto`): low detail,
                            away from faces and the caption band
  tidy_cues(cues)           one sound per moment: cues closer than 0.15 s collapse into the strongest,
                            and no more than 3 sounds in any second (sound clutter reads as amateur)

Everything degrades quietly: without OpenCV's face model a zoom keeps its focus, an unreadable clip keeps
its whip direction, and so on.
"""
import random
import zlib

import numpy as np

# style -> (weighted pool for ordinary cuts, accents for the strong cuts, the cut into the last shot)
STYLES = {
    "energetic": ({"whip": 4, "zoom-punch": 3, "flash": 2, "shake": 1, "glitch": 1}, ["flash", "zoom-punch"], "zoom-punch"),
    "punchy": ({"whip": 4, "shake": 2, "flash": 2, "cut": 2}, ["shake", "flash"], "flash"),
    "playful": ({"zoom-punch": 4, "whip": 3, "shake": 1, "cut": 1}, ["zoom-punch"], "zoom-punch"),
    "glitchy": ({"glitch": 4, "whip": 2, "flash": 1, "shake": 1}, ["glitch", "flash"], "glitch"),
    "smooth": ({"blur": 4, "dip": 1, "cut": 2}, ["light-leak"], "blur"),
    "cinematic": ({"light-leak": 2, "dip": 2, "blur": 2, "cut": 2}, ["film-burn", "light-leak"], "dip"),
    "clean": ({"cut": 6, "dip": 1, "blur": 1}, ["cut"], "cut"),
}
WHIPS = ("whip-left", "whip-right", "whip-up", "whip-down")


def is_style(name):
    return isinstance(name, str) and (name in STYLES or name == "auto")


def sequence(style, n, seed="", accent_every=4, vertical=False):
    """Transition names for n cuts (cut k sits before scene k+1). 'whip' is left for motion matching."""
    style = "energetic" if style == "auto" else style
    pool, accents, last = STYLES[style]
    rng = random.Random(zlib.crc32(f"{style}:{seed}".encode()))
    names, weights = list(pool), list(pool.values())
    forced = {k: accents[(k // accent_every) % len(accents)] for k in range(n)
              if accent_every and (k + 1) % accent_every == 0}
    if n:
        forced[0] = accents[0]
    if n > 1:
        forced[n - 1] = last
    out = []
    for k in range(n):
        prev, nxt = (out[-1] if out else None), forced.get(k + 1)
        if k in forced:
            pick = forced[k]
            if pick == prev and pick != "cut":   # two strong hits back to back: use another accent or the pool
                pick = next((a for a in accents + names if a not in (prev, nxt)), pick)
        else:
            pick = rng.choices(names, weights)[0]
            for _ in range(12):   # no two identical cuts in a row (a run of hard cuts is fine)
                if pick == "cut" or pick not in (prev, nxt):
                    break
                pick = rng.choices(names, weights)[0]
        out.append(pick)
    flip = 0   # whips without footage evidence alternate, like an editor swinging back and forth
    for k, p in enumerate(out):
        if p == "whip":
            out[k] = ("whip-up", "whip-down")[flip % 2] if vertical and rng.random() < 0.3 else ("whip-left", "whip-right")[flip % 2]
            flip += 1
    return out


# --- footage ---------------------------------------------------------------------------------

def _gray(rgb, width=192):
    from PIL import Image
    im = Image.fromarray(rgb).convert("L")
    im = im.resize((width, max(round(im.height * width / im.width), 8)))
    return np.asarray(im, np.float32)


def phase_shift(a, b):
    """(dx, dy) in pixels that content moved from frame a to frame b (phase correlation)."""
    ga, gb = a - a.mean(), b - b.mean()
    win = np.outer(np.hanning(ga.shape[0]), np.hanning(ga.shape[1]))
    fa, fb = np.fft.fft2(ga * win), np.fft.fft2(gb * win)
    r = fb * np.conj(fa)
    r /= np.abs(r) + 1e-9
    corr = np.fft.ifft2(r).real
    y, x = np.unravel_index(np.argmax(corr), corr.shape)
    h, w = corr.shape
    dy, dx = (y - h if y > h // 2 else y), (x - w if x > w // 2 else x)
    peak = corr.max() / (np.abs(corr).mean() + 1e-9)
    return float(dx), float(dy), float(peak)


def motion_direction(src, t_end, span=0.2, min_px=1.0):
    """Which way the picture moves at t_end: 'left', 'right', 'up', 'down' or None (static / unreadable)."""
    from . import vision
    try:
        a = _gray(vision.frame_at(src, max(t_end - span, 0), width=320))
        b = _gray(vision.frame_at(src, max(t_end - 0.02, 0), width=320))
    except Exception:
        return None
    if a.shape != b.shape:
        return None
    dx, dy, peak = phase_shift(a, b)
    if peak < 8 or max(abs(dx), abs(dy)) < min_px:
        return None
    if abs(dx) >= abs(dy):
        return "right" if dx > 0 else "left"
    return "down" if dy > 0 else "up"


def to_frame(px, py, sw, sh, w, h, focus=(0.5, 0.5)):
    """A point in the source (0-1) -> the same point in the cover-scaled, focus-cropped w x h frame (0-1)."""
    s = max(w / sw, h / sh)
    ox, oy = (sw * s - w) * focus[0], (sh * s - h) * focus[1]
    return (px * sw * s - ox) / w, (py * sh * s - oy) / h


def framed(src, t, w, h, focus=(0.5, 0.5), width=360):
    """The frame at t as the scene shows it (cover scale + focus crop), small, as RGB numpy."""
    from PIL import Image
    from . import vision
    rgb = vision.frame_at(src, t, width=width * 2)
    im = Image.fromarray(rgb)
    s = max(w / im.width, h / im.height) * width / w
    im = im.resize((max(round(im.width * s), 1), max(round(im.height * s), 1)))
    cw, ch = width, round(width * h / w)
    ox, oy = round((im.width - cw) * focus[0]), round((im.height - ch) * focus[1])
    return np.asarray(im.crop((ox, oy, ox + cw, oy + ch)).convert("RGB"))


def face_boxes(rgb):
    """Faces as (cx, cy, fw, fh) in 0-1 of this image, biggest first; [] when none or no detector."""
    from . import vision
    found = vision.faces(rgb)
    if not found:
        return []
    return [(float(x + fw / 2), float(y + fh / 2), float(fw), float(fh)) for x, y, fw, fh, *_ in found]


def face_focus(src, t, w, h, focus=(0.5, 0.5), min_size=0.06):
    """Centre of the biggest face in the framed shot at t (0-1), aimed slightly above the eyes' middle."""
    try:
        boxes = face_boxes(framed(src, t, w, h, focus))
    except Exception:
        return None
    boxes = [b for b in boxes if b[2] >= min_size]   # a face this small is background, or a false hit
    if not boxes:
        return None
    cx, cy, fw, fh = (float(v) for v in boxes[0])
    return round(min(max(cx, 0.05), 0.95), 3), round(min(max(cy - fh * 0.08, 0.05), 0.95), 3)


SPOTS = [(0.28, 0.2), (0.72, 0.2), (0.5, 0.3), (0.26, 0.42), (0.74, 0.42), (0.28, 0.6), (0.72, 0.6), (0.5, 0.66)]


def quiet_spot(rgb, size=0.3, caption_top=0.78, spots=SPOTS, faces=None, taken=(), avoid=()):
    """The spot (x, y) whose neighbourhood has the least detail, avoiding faces, the caption band and spots
    already used by another element in the same scene."""
    g = _gray(rgb, width=min(rgb.shape[1], 270))
    H, W = g.shape
    gy, gx = np.gradient(g)
    energy = np.hypot(gx, gy)
    faces = face_boxes(rgb) if faces is None else faces
    best, best_cost = spots[0], None
    for sx, sy in spots:
        if sy + size * 0.35 > caption_top:
            continue
        r = max(int(size * W / 2), 4)
        x0, x1 = max(int(sx * W) - r, 0), min(int(sx * W) + r, W)
        y0, y1 = max(int(sy * H) - r // 2, 0), min(int(sy * H) + r // 2, H)
        cost = float(energy[y0:y1, x0:x1].mean()) if x1 > x0 and y1 > y0 else 1e9
        for fx, fy, fw, fh in faces:   # never cover a face
            if abs(sx - fx) < (fw + size) / 2 and abs(sy - fy) < (fh + size * 0.4) / 2:
                cost += 1e6
        for y0, y1 in avoid:   # bands with type on them (the scene's title)
            if y0 - 0.06 <= sy <= y1 + 0.06:
                cost += 1e6
        for tx, ty in taken:
            if abs(sx - tx) < size * 0.8 and abs(sy - ty) < 0.12:
                cost += 1e5
        if best_cost is None or cost < best_cost:
            best, best_cost = (sx, sy), cost
    return best


# --- sound -----------------------------------------------------------------------------------

def tidy_cues(cues, window=0.15, per_second=3):
    """(name, at, volume) cues -> fewer, cleaner ones. Same-moment cues merge into the loudest (the others are
    kept at a third of their level only when they are a different kind of sound); then at most `per_second`
    sounds in any one-second span, keeping the loudest."""
    cues = sorted(cues, key=lambda c: c[1])
    out = []
    for name, at, vol in cues:
        near = [k for k, (n2, a2, v2) in enumerate(out) if abs(a2 - at) < window]
        if not near:
            out.append((name, at, vol))
            continue
        k = max(near, key=lambda j: out[j][2])
        n2, a2, v2 = out[k]
        if name == n2:
            out[k] = (n2, a2, max(v2, vol))
        elif vol > v2:
            out[k] = (name, at, vol)
            out.append((n2, a2, v2 * 0.35))
        else:
            out.append((name, at, vol * 0.35))
    out.sort(key=lambda c: c[1])
    keep = []
    for c in sorted(out, key=lambda c: -c[2]):   # loudest first; drop a cue if any 1 s span would exceed the cap
        times = sorted([d[1] for d in keep] + [c[1]])
        if all(sum(1 for u in times if t0 <= u < t0 + 1.0) <= per_second
               for t0 in times if c[1] - 1.0 < t0 <= c[1]):
            keep.append(c)
    return sorted(keep, key=lambda c: c[1])
