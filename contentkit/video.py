"""Recipe -> finished, delivery-ready social video.

Pipeline
  1. voiceover   TTS or recording, cleaned (EQ, de-ess, compression), words timed once
  2. scenes      each rendered to an identical intermediate (H.264 + PCM, BT.709):
                   image  - graded with the brand look, eased camera move around a focal point
                   video  - trimmed, crop-to-fill on a focal point, graded via the look's LUT
                   layout - any poster layout (stat, quote, swiss ...) as a full-frame scene
                   card   - a typographic title card
                 + animated title / lower third overlays
  3. join        hard cuts (lossless concat) or xfade transitions with matching audio crossfades
  4. mix         scene audio + voice + ducked music + timed SFX -> two-pass -14 LUFS master
  5. finish      captions (style presets, kept inside platform safe zones), film grain,
                 progress bar, H.264 High / BT.709 tags / faststart
  6. deliver     the same edit for every format in `deliver:`, plus SRT, thumbnail, cover
                 and a manifest.json describing every file

See examples/video/*.yaml for every option.
"""
import functools
import hashlib
import json
import os
import random
import re
import shutil
import tempfile
from .script_direction import has_direction, plain
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from . import audio, edits, ff, typo
from . import imagefx as fx
from .brand import load_brand
from .captions import STYLES, align_script, snap_to_script, transcribe, write_ass, write_srt
from .fonts import FONT_DIR
from .formats import ENCODE, get_format, safe_zone
from .layouts import Page, _alpha, compose_page
from .sfx import sfx_path
from .voice import synthesize
from . import elements as els, kits, motionfx, sfx_policy, smart

XFADES = {"fade", "fadeblack", "fadewhite", "dissolve", "slideleft", "slideright", "slideup", "slidedown",
          "wipeleft", "wiperight", "wipeup", "wipedown", "smoothleft", "smoothright", "smoothup", "smoothdown",
          "circleopen", "circleclose", "zoomin", "hblur", "pixelize", "radial", "squeezeh", "squeezev"}
MOVES = {"none", "in", "out", "left", "right", "up", "down"}
TRAVEL = 0.12          # Ken Burns travel; more than ~15% reads as a slideshow effect


def _ease(p):
    """Smoothstep as an ffmpeg expression: moves start and land softly, like a real camera."""
    return f"(3*pow({p},2)-2*pow({p},3))"


def _luma(hex_color):
    h = hex_color.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


# --- stills for scenes ---------------------------------------------------------------

def _insets(w, h, platform, caption_band=0):
    z = safe_zone(w, h, platform)
    return {**z, "bottom": max(z["bottom"], caption_band)}


def _card(scene, w, h, brand, platform, caption_band=0):
    """Typographic title card on the grid. Text colour follows the background's lightness."""
    bg = scene.get("color", brand.ink)
    fg = brand.ink if _luma(bg) > 0.55 else brand.paper
    p = Page(w, h, brand, insets=_insets(w, h, platform, caption_band))
    p.fill(bg)
    u = p.u
    scale = float(scene.get("title_scale", 1))   # >1 for kinetic one-word cards that should fill the frame
    st = p.display_style(fg, (17 if p.tall else 11) * u * scale, em_color=brand.accent if bg != brand.accent else fg)
    title = typo.fit(scene.get("title", ""), st, p.span(0, 11), height=(p.bottom - p.top) * 0.45, max_lines=5)
    body = None
    if scene.get("body"):
        body = typo.layout(scene["body"], p.body_style(_alpha(fg, bg, 0.8), 3.0 * u), p.span(0, 10))
    lab = p.label_style(fg)
    kick_h = typo.cap_height(lab.font, lab.size) + 4 * u if scene.get("kicker") else 0
    block = kick_h + title.height + (5 * u + body.height if body else 0)
    y = p.top + (p.bottom - p.top - block) * 0.45
    if scene.get("kicker"):
        kc = brand.accent if abs(_luma(brand.accent) - _luma(bg)) > 0.25 else fg
        p.label(scene["kicker"], p.left, y, kc)
        y += kick_h
    y = typo.draw(p.draw, title, p.left, y)
    if body:
        typo.draw(p.draw, body, p.left, y + 5 * u)
    return p.img


def _alpha_ramp(h, top, bottom, strength=0.6):
    """Vertical alpha for a soft local scrim behind overlay text (eased both ends)."""
    y = np.arange(h, dtype=np.float32)
    pad = (bottom - top) * 0.6 + h * 0.05
    a = np.clip(np.minimum((y - (top - pad)) / pad, ((bottom + pad) - y) / pad), 0, 1)
    return (fx._smooth(a) * 255 * strength).astype(np.uint8)


def _title_overlay(scene, w, h, brand, platform, out):
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    p = Page(w, h, brand, insets=safe_zone(w, h, platform))
    u = p.u
    st = p.display_style(brand.paper, (12 if p.tall else 9) * u, em_color=brand.paper)
    title = typo.fit(scene["title"], st, p.span(0, 11), height=(p.bottom - p.top) * 0.3, max_lines=3)
    lab = p.label_style(brand.paper)
    kick_h = typo.cap_height(lab.font, lab.size) + 3.6 * u if scene.get("kicker") else 0
    block = kick_h + title.height
    pos = scene.get("title_position", "top")
    top = {"top": p.top + 2 * u, "center": (p.top + p.bottom - block) / 2,
           "bottom": p.bottom - block - (22 * u if p.tall else 4 * u)}[pos]
    shade = Image.new("RGBA", (w, h), brand.ink)
    shade.putalpha(Image.fromarray(np.repeat(_alpha_ramp(h, top, top + block)[:, None], w, axis=1)))
    img.alpha_composite(shade)
    d = ImageDraw.Draw(img)
    if scene.get("kicker"):
        cap = typo.cap_height(lab.font, lab.size)
        d.rectangle((p.left, top + cap / 2 - p.hair, p.left + 3.2 * u, top + cap / 2 + p.hair), fill=brand.accent)
        typo.draw(d, typo.layout(scene["kicker"], lab, p.inner_w), p.left + 4.6 * u, top)
    typo.draw(d, title, p.left, top + kick_h)
    img.save(out)
    return out


def _lower_third(lt, w, h, brand, platform, out):
    """Name + role plate. Returns (png, x, y)."""
    p = Page(w, h, brand, insets=safe_zone(w, h, platform))
    u = p.u
    ns = p.body_style(brand.paper, (4.4 if p.tall else 3.4) * u, strong=True)
    name = typo.layout(lt.get("name", ""), ns, p.inner_w * 0.8)
    lab = p.label_style(_alpha(brand.paper, brand.ink, 0.72), (2.3 if p.tall else 1.75) * u)
    role = typo.layout(lt.get("role", ""), lab, p.inner_w * 0.8) if lt.get("role") else None
    pad, bar = 2.4 * u, max(3, round(0.55 * u))
    inner_h = name.height + (2.6 * u + role.height if role else 0)
    pw = round(max(name.width, role.width if role else 0) + 2 * pad + bar + pad * 0.6)
    ph = round(inner_h + 2 * pad)
    img = Image.new("RGBA", (pw, ph), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rectangle((0, 0, pw, ph), fill=brand.ink + "e6")
    d.rectangle((0, 0, bar - 1, ph), fill=brand.accent)
    x = bar + pad * 0.9
    y = typo.draw(d, name, x, pad)
    if role:
        typo.draw(d, role, x, y + 2.6 * u)
    img.save(out)
    y_pos = h * 0.56 - ph if p.tall else p.bottom - ph - 9 * u  # vertical: above the caption band
    return out, round(p.left), round(y_pos)


# --- scenes ---------------------------------------------------------------------------

def _scene_kind(scene):
    if scene.get("video"):
        return "video"
    if scene.get("layout"):
        return "layout"
    if scene.get("image"):
        return "image"
    return "card"


def _move_expr(move, frames, focus):
    p = f"min(on/{max(frames - 1, 1)},1)"
    e = _ease(p)
    fx_, fy_ = focus
    if move == "in":
        return f"1+{TRAVEL}*{e}", f"(iw-iw/zoom)*{fx_}", f"(ih-ih/zoom)*{fy_}"
    if move == "out":
        return f"{1 + TRAVEL}-{TRAVEL}*{e}", f"(iw-iw/zoom)*{fx_}", f"(ih-ih/zoom)*{fy_}"
    if move in ("left", "right", "up", "down"):
        t = e if move in ("right", "down") else f"(1-{e})"
        x = f"(iw-iw/zoom)*{t}" if move in ("left", "right") else f"(iw-iw/zoom)*{fx_}"
        y = f"(ih-ih/zoom)*{t}" if move in ("up", "down") else f"(ih-ih/zoom)*{fy_}"
        return f"{1 + TRAVEL}", x, y
    return None


def _render_scene_uncached(i, scene, fmt, brand, work, lut, platform, look, caption_band=0):
    w, h, fps = fmt["w"], fmt["h"], fmt["fps"]
    dur = float(scene["duration"])
    frames = round(dur * fps)
    out = work / f"scene_{i:03d}.mkv"
    kind = _scene_kind(scene)
    focus = tuple(scene.get("focus", (0.5, 0.5)))
    inputs, keep_audio = [], False

    pre_graph, n_in = [], 1
    if kind == "video":
        src = scene["video"]
        hdr = round(h * (0.24 if h > w else 0.18)) if scene.get("header") else 0
        vh = h - hdr
        src_secs = edits.source_seconds(scene, dur)
        inputs += ["-ss", scene.get("start", 0), "-t", f"{src_secs:.3f}", "-i", src]
        fixes = [f for f in (edits.stabilize_prepass(scene, src, scene.get("start", 0), src_secs, work, i),
                             edits.denoise_filter(scene)) if f]
        timing = ",".join(fixes + edits.timing_video(scene, fps))
        if scene.get("split"):
            pre_graph.append(f"[0:v]{timing}[raw]")
            s_in, s_graph, base, n_in = edits.split_graph(scene, w, vh, fps, dur, "[raw]", n_in, brand, work, i,
                                                          focus)
            inputs += s_in
            pre_graph += s_graph
            vf = f"{base}null"
        else:
            rf = None
            if scene.get("reframe") == "auto":
                sv = next(st for st in ff.probe(src)["streams"] if st["codec_type"] == "video")
                rf = edits.reframe_expr(scene, src, scene.get("start", 0), src_secs, int(sv["width"]),
                                        int(sv["height"]), w, vh, fps)
            if rf:  # follow the face: crop a w:vh window that pans with it, then scale
                cw, ch, xexpr = rf
                vf = (f"[0:v]{timing},crop={cw}:{ch}:'{xexpr}':(ih-{ch})/2,"
                      f"scale={w}:{vh}:flags=lanczos,setsar=1")
            else:
                vf = (f"[0:v]{timing},scale={w}:{vh}:force_original_aspect_ratio=increase:flags=lanczos,"
                      f"crop={w}:{vh}:(iw-{w})*{focus[0]}:(ih-{vh})*{focus[1]},setsar=1")
        zoom = edits.zoom_filter(scene, w, vh, fps)
        if zoom:
            vf += "," + zoom
        scene_lut = fx.lut_for(scene["look"], work) if scene.get("look") else lut  # per-scene look
        if scene_lut and scene.get("grade", True):
            vf += f",lut3d=file='{scene_lut}':interp=tetrahedral"
        if hdr:
            png = edits.header_png(scene["header"], w, hdr, brand, work / f"header_{i:03d}.png")
            vf += f",pad={w}:{h}:0:{hdr}:color=white[hb];"
            inputs += ["-loop", 1, "-framerate", fps, "-t", dur, "-i", png]
            vf += f"[hb][{n_in}:v]overlay=0:0"
            n_in += 1
        keep_audio = scene.get("keep_audio", False) and ff.has_audio(src)
    else:
        still = work / f"still_{i:03d}.png"
        if kind == "image":
            img = Image.open(scene["image"])
            # grade the still once in numpy instead of every zoompan frame in ffmpeg
            img = fx.grade(img, scene.get("look", look)) if scene.get("grade", True) else img.convert("RGB")
            img.save(still)
        elif kind == "layout":
            compose_page({**scene, "brand": None}, w, h, brand=brand,
                         insets=_insets(w, h, platform, caption_band)).save(still)
        else:
            _card(scene, w, h, brand, platform, caption_band).save(still)
        default_move = "in" if kind == "image" else "none"
        move = scene.get("move", {"in": "in", "out": "out", "none": "none"}.get(scene.get("zoom"), default_move))
        if move not in MOVES:
            raise SystemExit(f"Unknown move '{move}'. Choose from: {', '.join(sorted(MOVES))}")
        expr = _move_expr(move, frames, focus)
        if expr:
            z, x, y = expr
            inputs += ["-i", still]
            # 2x oversample so sub-pixel motion stays smooth
            vf = (f"[0:v]scale={w * 2}:{h * 2}:force_original_aspect_ratio=increase:flags=lanczos,"
                  f"crop={w * 2}:{h * 2}:(iw-{w * 2})*{focus[0]}:(ih-{h * 2})*{focus[1]},"
                  f"zoompan=z='{z}':x='{x}':y='{y}':d={frames}:s={w}x{h}:fps={fps}")
        else:
            inputs += ["-loop", 1, "-framerate", fps, "-t", dur, "-i", still]
            vf = (f"[0:v]scale={w}:{h}:force_original_aspect_ratio=increase:flags=lanczos,"
                  f"crop={w}:{h}:(iw-{w})*{focus[0]}:(ih-{h})*{focus[1]},setsar=1")

    if scene.get("fade"):
        vf += f",fade=t=in:st=0:d=0.3,fade=t=out:st={dur - 0.3}:d=0.3"
    sfx_chain = motionfx.scene_fx(scene, w, h, fps, dur)
    if sfx_chain:
        vf += f",scale={w}:{h},setsar=1," + sfx_chain
    graph, last = pre_graph + [vf + "[base]"], "[base]"
    rise = round(min(w, h) * 0.025)
    p_in, p_graph, last, n_in = edits.pip_graph(scene, w, h, fps, dur, platform, last, n_in)
    inputs += p_in
    graph += p_graph
    if scene.get("title") and kind in ("image", "video"):
        png = _title_overlay(scene, w, h, brand, platform, work / f"title_{i:03d}.png")
        inputs += ["-loop", 1, "-framerate", fps, "-t", dur, "-i", png]
        p = "min(max(t-0.15,0)/0.6,1)"
        graph.append(f"[{n_in}:v]format=rgba,fade=t=in:st=0.15:d=0.5:alpha=1[t{n_in}];"
                     f"{last}[t{n_in}]overlay=x=0:y='{rise}*(1-{_ease(p)})'[o{n_in}]")
        last, n_in = f"[o{n_in}]", n_in + 1
    if scene.get("lower_third"):
        png, lx, ly = _lower_third(scene["lower_third"], w, h, brand, platform, work / f"lt_{i:03d}.png")
        inputs += ["-loop", 1, "-framerate", fps, "-t", dur, "-i", png]
        start, hold = 0.4, max(dur - 0.9, 0.8)
        p = f"min(max(t-{start},0)/0.5,1)"
        graph.append(f"[{n_in}:v]format=rgba,fade=t=in:st={start}:d=0.4:alpha=1,"
                     f"fade=t=out:st={start + hold - 0.4}:d=0.35:alpha=1[l{n_in}];"
                     f"{last}[l{n_in}]overlay=x='{lx}-{rise * 2}*(1-{_ease(p)})':y={ly}[o{n_in}]")
        last, n_in = f"[o{n_in}]", n_in + 1
    m_in, m_graph, last, n_in = edits.placement_graph(scene, w, h, fps, dur, platform, work, i, last, n_in)
    inputs += m_in
    graph += m_graph
    o_in, o_graph, last, n_in = edits.overlay_graph(scene, w, h, fps, dur, brand, platform, work, i, last, n_in)
    inputs += o_in
    graph += o_graph
    e_in, e_graph, last, n_in = els.overlay_graph(scene, w, h, fps, dur, brand, platform, work, i, last, n_in)
    inputs += e_in
    graph += e_graph
    last = motionfx.edges(graph, last, scene, w, h, fps, dur, f"x{i}")
    # RGB stills -> BT.709 limited range explicitly; swscale's default is BT.601, which
    # shifts colours once platforms re-encode.
    graph.append(f"{last}scale={w}:{h}:out_color_matrix=bt709:out_range=tv,format=yuv420p,setsar=1[v]")

    if keep_audio:
        graph += edits.timing_audio(scene, "[0:a]", dur, ENCODE["audio_rate"])
    else:
        inputs += ["-f", "lavfi", "-t", dur, "-i", f"anullsrc=r={ENCODE['audio_rate']}:cl=stereo"]
        graph.append(f"[{n_in}:a]anull[a]")
    ff.run([*inputs, "-filter_complex", ";".join(graph), "-map", "[v]", "-map", "[a]", "-t", dur, "-r", fps,
            "-c:v", "libx264", "-preset", "veryfast", "-crf", 14, "-pix_fmt", "yuv420p",
            "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
            "-c:a", "pcm_s16le", out])
    return out


# --- scene cache ----------------------------------------------------------------------
# A scene clip depends only on its (expanded) spec, the files it reads, the frame format, the brand, the look/LUT,
# the transition edges drawn into it (already in the spec as _fx_in/_fx_out) and contentkit's own code. Hash all of
# that; an unchanged scene is linked from the cache instead of rendered, so a one-word fix re-renders one scene.

CACHE_VERSION = 1
CACHE_DIR = Path(os.environ.get("CONTENTKIT_CACHE") or Path.home() / ".contentkit" / "cache") / "scenes"
CACHE_MB = float(os.environ.get("CONTENTKIT_CACHE_MB", "4000"))   # oldest clips are removed above this
LAST_SCENES = {"rendered": 0, "cached": 0}                        # the last render_format's counts
_IGNORED = {"id", "note", "notes"}                                # scene keys that never change the picture
_FILE_SIGS = {}


@functools.lru_cache(maxsize=1)
def _code_version():
    """Hash of contentkit's source: any code change starts a fresh cache (safe beats clever)."""
    h = hashlib.sha256(str(CACHE_VERSION).encode())
    root = Path(__file__).resolve().parent
    for f in sorted(root.rglob("*.py")):
        h.update(f.relative_to(root).as_posix().encode())
        h.update(f.read_bytes())
    return h.hexdigest()


def _file_sig(value):
    """(path, size, mtime) for a string that names an existing file, else None."""
    if not isinstance(value, (str, Path)) or not str(value) or len(str(value)) > 1024 or "\n" in str(value):
        return None
    try:
        p = Path(value)
        if not p.is_file():
            return None
        st = p.stat()
        return [str(p.resolve()), st.st_size, st.st_mtime_ns]
    except (OSError, ValueError):
        return None


def _files_in(node, found):
    if isinstance(node, dict):
        for v in node.values():
            _files_in(v, found)
    elif isinstance(node, (list, tuple)):
        for v in node:
            _files_in(v, found)
    else:
        sig = _file_sig(node)
        if sig:
            found.append(sig)
    return found


def _lut_sig(lut):
    if not lut:
        return None
    p = Path(lut)
    try:
        st = p.stat()
    except OSError:
        return str(lut)
    key = (str(p), st.st_size, st.st_mtime_ns)
    if key not in _FILE_SIGS:
        _FILE_SIGS[key] = hashlib.sha256(p.read_bytes()).hexdigest()
    return _FILE_SIGS[key]


def scene_key(scene, fmt, brand, lut, platform, look, caption_band=0):
    """Stable hash of everything _render_scene_uncached reads."""
    spec = {k: v for k, v in scene.items() if k not in _IGNORED}
    brand_d = dict(vars(brand)) if not isinstance(brand, dict) else dict(brand)
    payload = {"v": CACHE_VERSION, "code": _code_version(), "scene": spec, "files": _files_in(spec, []),
               "fmt": fmt, "brand": brand_d, "brand_files": _files_in(brand_d, []), "lut": _lut_sig(lut),
               "platform": platform, "look": look, "band": caption_band}
    blob = json.dumps(payload, sort_keys=True, default=str, ensure_ascii=False)
    return hashlib.sha256(blob.encode()).hexdigest()[:32]


def _cache_trim(keep=None):
    """Remove the least recently used clips once the cache is over CONTENTKIT_CACHE_MB."""
    try:
        files = [(f.stat(), f) for f in CACHE_DIR.glob("*.mkv")]
    except OSError:
        return
    total = sum(st.st_size for st, _ in files)
    cap = CACHE_MB * 1e6
    for st, f in sorted(files, key=lambda x: x[0].st_mtime):
        if total <= cap:
            break
        if f == keep:
            continue
        f.unlink(missing_ok=True)
        total -= st.st_size


def _place(src, dest):
    """Hard link (or copy) a cached clip into the work folder."""
    dest.unlink(missing_ok=True)
    try:
        os.link(src, dest)
    except OSError:
        shutil.copy2(src, dest)


def cache_enabled(flag=True):
    return flag is not False and os.environ.get("CONTENTKIT_NO_CACHE", "") in ("", "0")


def render_scene_cached(i, scene, fmt, brand, work, lut, platform, look, caption_band=0, cache=True):
    """_render_scene_uncached through the scene cache. Returns (clip, reused)."""
    out = Path(work) / f"scene_{i:03d}.mkv"
    if not cache_enabled(cache):
        out.unlink(missing_ok=True)     # may be a hard link into the cache: never write through it
        return _render_scene_uncached(i, scene, fmt, brand, work, lut, platform, look, caption_band), False
    try:
        key = scene_key(scene, fmt, brand, lut, platform, look, caption_band)
    except Exception:                    # an unhashable spec just renders
        key = None
    hit = CACHE_DIR / f"{key}.mkv" if key else None
    if hit and hit.is_file() and hit.stat().st_size > 0:
        os.utime(hit)                    # most recently used
        _place(hit, out)
        return out, True
    out.unlink(missing_ok=True)
    clip = _render_scene_uncached(i, scene, fmt, brand, work, lut, platform, look, caption_band)
    if hit:
        try:
            CACHE_DIR.mkdir(parents=True, exist_ok=True)
            tmp = CACHE_DIR / f".{key}.{os.getpid()}.tmp"
            shutil.copy2(clip, tmp)
            os.replace(tmp, hit)
            _cache_trim(keep=hit)
        except OSError:
            pass                         # a full disk never fails the render
    return clip, False


def _render_scene(i, scene, fmt, brand, work, lut, platform, look, caption_band=0, cache=True):
    """One scene's clip (cached). Kept for callers such as the studio's Remotion prep."""
    return render_scene_cached(i, scene, fmt, brand, work, lut, platform, look, caption_band, cache)[0]


# --- timeline -------------------------------------------------------------------------

def _style(recipe):
    """The recipe's edit style when `transition:` names one (energetic, smooth, cinematic ... or auto)."""
    t = recipe.get("transition")
    if isinstance(t, dict) and t.get("style"):
        t = t["style"]
    if smart.is_style(t):
        return t
    if t and not isinstance(t, (str, dict)):
        raise SystemExit(f"transition: expected a name or a mapping, got {t!r}")
    return None


def _transition(recipe, scene, pick=None):
    t = scene.get("transition", pick or recipe.get("transition", "cut"))
    t = {"type": t} if isinstance(t, str) else dict(t or {"type": "cut"})
    if smart.is_style(t["type"]):
        raise SystemExit(f"'{t['type']}' is an edit style: set it once as the recipe's transition, not on a scene")
    match = t["type"] == "whip"                 # direction chosen from the footage's motion at render time
    if match:
        t["type"] = "whip-right"
    if motionfx.is_edge(t["type"]):         # whip, zoom-punch, flash ...: a cut with the effect drawn on its edges
        return {"type": "cut", "edge": t["type"], "duration": 0.0, **({"match": True} if match else {}),
                **{k: v for k, v in t.items() if k == "sfx"}}
    if t["type"] != "cut" and t["type"] not in XFADES:
        raise SystemExit(f"Unknown transition '{t['type']}'. Use cut, one of: {', '.join(sorted(XFADES))}, "
                         f"{', '.join(sorted(motionfx.EDGE))}, whip, or an edit style: {', '.join(smart.STYLES)}")
    t.setdefault("duration", 0.4)
    return t


def music_grid(recipe, log=print):
    """Analyse the music once (shared by every format): where to start it and its beat grid.
    music.start: seconds, or "hook" / "auto" for the most energetic part of the song."""
    music = recipe.get("music")
    if not music or isinstance(music, str):
        return None
    start = music.get("start", 0)
    if not (music.get("sync") or music.get("pulse") or start in ("auto", "hook")):
        return None
    from .beats import analyze
    seconds = float(recipe.get("duration") or 20)
    info = analyze(music["file"], 0, 240, music.get("bpm"), hook_window=min(max(seconds, 10), 30))
    start = info["hook"] if start in ("auto", "hook") else float(start)
    offset = (info["first_beat"] - start) % info["beat"]   # first beat inside the edit
    log(f"music: {info['bpm']:.1f} BPM, starting at {start:.2f}s"
        + (" (hook)" if music.get("start") in ("auto", "hook") else ""))
    return {"bpm": info["bpm"], "beat": info["beat"], "offset": offset, "start": start}


def plan(recipe, voice_end, fps=30, grid=None):
    """Fill open durations so the edit covers the voiceover (or the beat grid), and compute
    scene start times."""
    scenes = [dict(s) for s in recipe["scenes"]]
    for s in scenes:  # `beats: 4` sizes a scene musically (needs music with a beat grid)
        if s.get("beats") and not s.get("duration"):
            if not grid:
                raise SystemExit("`beats:` on a scene needs music with sync/pulse/start: hook")
            s["duration"] = float(s["beats"]) * grid["beat"]
    style = _style(recipe)
    picks = smart.sequence(style, len(scenes) - 1, seed=recipe.get("title", ""), vertical=False) if style else []
    if style:   # matched whips: a picked whip becomes `whip`, steered by the footage when it can be read
        picks = ["whip" if p.startswith("whip-") and recipe.get("match_motion", True) else p for p in picks]
    trans = [None] + [_transition(recipe, s, picks[k] if style else None) for k, s in enumerate(scenes[1:])]
    # With any xfade in the edit the whole join goes through xfade, where a hard cut is a
    # one-frame fade: it overlaps by one frame, so the timeline must count it.
    mixed = any(t["type"] != "cut" for t in trans[1:])
    for t in trans[1:]:
        if t["type"] == "cut":
            t["duration"] = 1 / fps if mixed else 0.0
    overlap = sum(t["duration"] for t in trans[1:])
    fixed = sum(float(s["duration"]) for s in scenes if s.get("duration"))
    open_scenes = [s for s in scenes if not s.get("duration")]
    music = recipe.get("music") if isinstance(recipe.get("music"), dict) else {}
    sync = grid and music.get("sync")
    if open_scenes:
        if voice_end:
            share = max((voice_end + 0.6 - fixed + overlap) / len(open_scenes), 1.2)
        elif sync:
            share = grid["beat"] * float(music.get("beats_per_cut", 4 if sync == "bar" else 2))
        else:
            share = float(recipe.get("scene_duration", 2.5))
        for s in open_scenes:
            s["duration"] = round(share, 3)
    snap = lambda v: round(float(v) * fps) / fps
    for t in trans[1:]:
        t["duration"] = max(snap(t["duration"]), 1 / fps) if t["duration"] else 0.0
    if sync:
        # Cut on the beat: each scene lasts a whole number of beats (bars with sync: bar).
        # Cut times are placed on the exact grid first and only then rounded to frames, so
        # rounding never accumulates into drift; overlapping transitions are added back so
        # every incoming scene still starts on its beat.
        unit = grid["beat"] * (4 if sync == "bar" else 1)
        counts = [max(1, round(float(s["duration"]) / unit)) for s in scenes]
        cut = [grid["offset"]]
        for c in counts:
            cut.append(cut[-1] + c * unit)
        cut[0] = 0.0                     # the edit opens on frame 0
        frames = [round(c * fps) for c in cut]
        for i, s in enumerate(scenes):
            over = trans[i + 1]["duration"] if i + 1 < len(scenes) else 0.0
            s["duration"] = (frames[i + 1] - frames[i]) / fps + over
    # Snap everything to whole frames: rendered clips are frame-exact, the plan must be too.
    for s in scenes:
        s["duration"] = snap(s["duration"])
    starts, t = [], 0.0
    for i, s in enumerate(scenes):
        if i:
            t += float(scenes[i - 1]["duration"]) - trans[i]["duration"]
        starts.append(t)
    total = starts[-1] + float(scenes[-1]["duration"])
    return scenes, trans, starts, total


def _join(clips, trans, starts, fmt, work):
    joined = work / "joined.mkv"
    if all(t is None or t["type"] == "cut" for t in trans):
        lst = work / "concat.txt"
        lst.write_text("".join(f"file '{c.name}'\n" for c in clips))
        ff.run(["-f", "concat", "-safe", 0, "-i", lst, "-c", "copy", joined], cwd=work)
        return joined
    inputs, graph = [], []
    for c in clips:
        inputs += ["-i", c.name]
    v, a = "[0:v]", "[0:a]"
    for i in range(1, len(clips)):
        t = trans[i]
        kind, d = ("fade" if t["type"] == "cut" else t["type"]), t["duration"]
        graph.append(f"{v}[{i}:v]xfade=transition={kind}:duration={d:.4f}:offset={starts[i]:.4f}[v{i}]")
        graph.append(f"{a}[{i}:a]acrossfade=d={d:.4f}:c1=tri:c2=tri[a{i}]")
        v, a = f"[v{i}]", f"[a{i}]"
    ff.run([*inputs, "-filter_complex", ";".join(graph), "-map", v, "-map", a, "-c:v", "libx264",
            "-preset", "veryfast", "-crf", 14, "-pix_fmt", "yuv420p", "-c:a", "pcm_s16le", joined], cwd=work)
    return joined


# --- audio ----------------------------------------------------------------------------

def prepare_voice(recipe, work, log=print):
    """Synthesize/clean the voiceover and time its words once (shared by every deliverable)."""
    vo = recipe.get("voiceover") or {}
    script = vo.get("text")
    if not (vo.get("file") or script):
        return None, 0.0, 0.0, None
    engine = ""
    if vo.get("file"):
        raw = Path(vo["file"])
    else:
        raw, engine = synthesize(script, work / "voice_raw.wav", vo.get("engine", "auto"), vo.get("voice"),
                                 vo.get("speed", 1.0), vo.get("style"), vo.get("pitch", 0), vo.get("takes"), log=log)
        log(f"voiceover: {engine}")
    if script and has_direction(script):     # [emotion] tags, *emphasis*, (pause N): spoken, never captioned
        script = plain(script)
    voice = raw
    # recordings get the full chain; TTS a light one; the Swar voices none (every chain lowered their realism score)
    clean = vo.get("clean", "normal" if vo.get("file") else False if engine.startswith("nepali") else "light")
    if clean:
        voice = audio.clean_voice(raw, work / "voice.wav", clean)
    length = ff.duration(voice)
    delay = float(vo.get("delay", 0.3))

    cap = recipe.get("captions", True)
    cap = {"enabled": cap} if isinstance(cap, bool) else cap
    words = None
    if cap.get("enabled", True) or recipe.get("srt") or recipe.get("deliver"):
        if cap.get("source", "auto") in ("auto", "whisper"):
            words = transcribe(voice, cap.get("model", "small"), cap.get("language"))
            if words:
                log("captions: faster-whisper word timing")
                if script and (not vo.get("file") or vo.get("exact")):   # known script (ours, or a file made from it)
                    words = snap_to_script(words, script)
        if not words and script:
            words = align_script(script, length)
            log("captions: script timing (pip install faster-whisper for exact timing)")
        if words:
            words = [(s + delay, e + delay, t) for s, e, t in words]
    return voice, length, delay, words


def _mix(recipe, joined, voice, delay, cues, total, work, grid=None, music_stop=None):
    inputs, graph, mix, n = ["-i", joined], [], ["[0:a]"], 1
    rate = ENCODE["audio_rate"]
    fmt = f"aformat=sample_rates={rate}:channel_layouts=stereo"
    vo = recipe.get("voiceover") or {}
    duck_key = None
    if voice:
        ms = round(delay * 1000)
        inputs += ["-i", Path(voice).resolve()]
        # the key is levelled so the ducking depth is the same for every voice (audio.DUCK_KEY_LUFS)
        kg = audio.duck_key_gain(voice, float(vo.get("volume", 1.0)))
        graph.append(f"[{n}:a]{fmt},adelay={ms}|{ms},volume={vo.get('volume', 1.0)},asplit=2[vo][k0];"
                     f"[k0]volume={kg:.2f}dB[key]")
        mix.append("[vo]")
        duck_key, n = "[key]", n + 1
    music = recipe.get("music")
    if music:
        music = {"file": music} if isinstance(music, str) else music
        start = grid["start"] if grid else float(music.get("start", 0) or 0)
        inputs += ["-stream_loop", -1, "-ss", f"{start:.3f}", "-i", Path(music["file"]).resolve()]
        # synced edits start on a downbeat: a long fade-in would smear the first hit
        fade_in = music.get("fade_in", 0.02 if grid else 0.6)
        # a scene with `mute_music: true` cuts the music dead (80 ms) as it starts: the
        # silence before a punchline sound is what makes it land
        end = f"afade=t=out:st={max(music_stop - 0.08, 0):.3f}:d=0.08" if music_stop is not None \
            else f"afade=t=out:st={max(total - 1.8, 0)}:d=1.8"
        chain = (f"[{n}:a]{fmt},atrim=0:{total},volume={music.get('volume', 0.3)},"
                 f"afade=t=in:d={fade_in},{end}")
        if duck_key and music.get("duck", True):
            graph.append(f"{chain}[mraw];[mraw]{duck_key}{audio.DUCK}[mus]")
            duck_key = None
        else:
            graph.append(f"{chain}[mus]")
        mix.append("[mus]")
        n += 1
    if duck_key:
        graph.append(f"{duck_key}anullsink")
    vary = recipe.get("sfx_variation", True)
    policy, bus = sfx_policy.enabled(recipe), []
    for k, (name, at, vol) in enumerate(cues):
        f = sfx_path(name, variant=k).resolve()
        inputs += ["-i", f]
        ms = round(max(at, 0) * 1000)
        tone = ""
        if vary:   # no two hits identical: +-4 % pitch, +-12 % level, the way a real editor's library sounds
            r = random.Random(f"{name}{k}")
            tone = f"asetrate={rate}*{r.uniform(0.96, 1.04):.4f},aresample={rate},"
            vol = float(vol) * r.uniform(0.88, 1.1)
        if policy:   # no cue louder than the SFX ceiling (-18 dBFS) from its file's own peak
            vol = sfx_policy.cap_volume(vol, sfx_policy.file_peak_db(f))
        graph.append(f"[{n}:a]{fmt},{tone}adelay={ms}|{ms},volume={vol:.4f}[s{n}]")
        (bus if policy else mix).append(f"[s{n}]")
        n += 1
    if bus:   # the SFX bus: summed, then limited to the ceiling so overlaps can't pass it
        graph.append(f"{''.join(bus)}amix=inputs={len(bus)}:duration=longest:normalize=0,"
                     f"{sfx_policy.bus_limiter()}[sfxbus]")
        mix.append("[sfxbus]")
    graph.append(f"{''.join(mix)}amix=inputs={len(mix)}:duration=first:normalize=0,alimiter=limit=0.95[aout]")
    raw = work / "mix_raw.wav"
    ff.run([*inputs, "-filter_complex", ";".join(graph), "-map", "[aout]", "-t", total, "-ar", rate,
            "-c:a", "pcm_s24le", raw], cwd=work)
    return raw


def _cues(recipe, scenes, trans, starts, grid=None, log=print, raw=False):
    """(name, at, volume) cues for the edit; raw=True: the cue dicts as collected, before any policy or tidy."""
    cues = []   # dicts: kind "transition" (a scene change) or "scene"; the SFX policy keeps the first kind first
    # on a beat-synced edit the song is the transition; a whoosh only fights it
    tsfx = recipe.get("transition_sfx", None if grid else "whoosh")
    add = lambda name, at, vol, i, kind="scene": cues.append(
        {"name": name, "at": at, "volume": vol, "kind": kind, "scene": i})
    for i, scene in enumerate(scenes):
        edge = trans[i].get("edge") if i else None
        if edge:   # the effect's own sound (whip, flash, glitch...) unless the recipe or the transition says otherwise
            snd = trans[i].get("sfx", recipe.get("transition_sfx", motionfx.edge_sound(edge)))
            if snd:
                lead = motionfx.EDGE[edge][0] * 0.7
                add(snd, starts[i] - lead, recipe.get("transition_volume", 0.4 if grid else 0.5), i, "transition")
        elif i and tsfx:
            lead = 0.3 if trans[i]["type"] == "cut" else 0.2
            add(tsfx, starts[i] - lead, recipe.get("transition_volume", 0.45), i, "transition")
        for cue in scene.get("sfx", []):
            cue = {"name": cue} if isinstance(cue, str) else cue
            add(cue["name"], starts[i] + float(cue.get("at", 0)), cue.get("volume", 0.8), i,
                "transition" if cue.get("transition") else "scene")
        for name, at, vol in edits.auto_cues(scene) + motionfx.fx_cues(scene) + els.cues(scene, float(scene["duration"])):
            add(name, starts[i] + at, vol, i)
    if raw:
        return cues
    if sfx_policy.enabled(recipe):   # budget, spacing, no repeats, no harsh hits (contentkit/sfx_policy.py)
        kept, dropped = sfx_policy.apply(cues, recipe, len(scenes))
        if log and (dropped or kept):
            log("  " + sfx_policy.summary(kept, dropped))
        return [(c["name"], c["at"], c["volume"]) for c in kept]
    cues = [(c["name"], c["at"], c["volume"]) for c in cues]
    if recipe.get("sfx_tidy", True):   # one sound per moment, at most 3 a second
        cues = smart.tidy_cues(cues, per_second=int(recipe.get("sfx_per_second", 3)))
    return cues


# --- render ---------------------------------------------------------------------------

def _caption_cfg(recipe, brand, scenes=()):
    # premium `caption` elements already carry the words: whisper captions on top would be a second layer
    premium_caps = any(isinstance(e, dict) and e.get("type") == "caption" for s in scenes for e in s.get("elements") or [])
    cap = recipe.get("captions", not premium_caps)
    cap = {"enabled": cap} if isinstance(cap, bool) else dict(cap)
    return {**(brand.captions or {}), **cap}


WHIP_FOR = {"left": "whip-left", "right": "whip-right", "up": "whip-up", "down": "whip-down"}


def _read_footage(recipe, scenes, trans, w, h, log=print):
    """Decisions that need to look at the clips: whip direction, face-aimed zooms, elements at `pos: auto`."""
    flip = 0
    for k in range(1, len(scenes)):
        t, prev = trans[k], scenes[k - 1]
        if not t.get("match"):
            continue
        way = None
        if _scene_kind(prev) == "video":
            end = float(prev.get("start", 0)) + edits.source_seconds(prev, float(prev["duration"]))
            way = smart.motion_direction(prev["video"], end)
        if not way:   # nothing to follow: swing back and forth
            way, flip = ("left", "right")[flip % 2], flip + 1
        t["edge"] = WHIP_FOR[way]
    for i, sc in enumerate(scenes):
        kind = _scene_kind(sc)
        if kind not in ("video", "image"):
            continue
        hdr = round(h * (0.24 if h > w else 0.18)) if sc.get("header") else 0
        vh = h - hdr
        focus = tuple(sc.get("focus", (0.5, 0.5)))
        z = sc.get("zoom_to")
        if kind == "video" and isinstance(z, dict) and z.get("focus", "face") == "face" and not sc.get("reframe"):
            at = float(z.get("at", 1.0)) * float(sc.get("speed", 1.0))
            ff_ = smart.face_focus(sc["video"], float(sc.get("start", 0)) + at, w, vh, focus)
            sc["zoom_to"] = {**z, "focus": ff_ or (0.5, 0.4)}
            if ff_:
                log(f"  scene {i + 1}: zoom aimed at the face ({ff_[0]:.2f}, {ff_[1]:.2f})")
        autos = [e for e in sc.get("elements", []) if isinstance(e, dict) and e.get("pos") == "auto"]
        if not autos:
            continue
        taken = [tuple(e["pos"]) for e in sc.get("elements", []) if isinstance(e, dict)
                 and isinstance(e.get("pos"), (list, tuple))]
        avoid = []
        if sc.get("title") or sc.get("kicker"):   # keep elements off the title block
            avoid.append({"top": (0.0, 0.34), "center": (0.33, 0.62), "bottom": (0.6, 0.9)}.get(
                sc.get("title_position", "top"), (0.0, 0.34)))
        for e in autos:
            try:
                if kind == "video":
                    t0 = float(sc.get("start", 0)) + float(e.get("at", 0.3)) * float(sc.get("speed", 1.0))
                    rgb = smart.framed(sc["video"], t0, w, vh, focus)
                else:
                    from PIL import Image as _I
                    im = _I.open(sc["image"]).convert("RGB")
                    s_ = max(w / im.width, vh / im.height) * 360 / w
                    im = im.resize((max(round(im.width * s_), 1), max(round(im.height * s_), 1)))
                    cw, ch = 360, round(360 * vh / w)
                    ox, oy = round((im.width - cw) * focus[0]), round((im.height - ch) * focus[1])
                    import numpy as _np
                    rgb = _np.asarray(im.crop((ox, oy, ox + cw, oy + ch)))
                spot = smart.quiet_spot(rgb, size=float(e.get("size", els.DEFAULT_SIZE.get(e["type"], 0.3))),
                                        taken=taken, avoid=avoid)
            except Exception:
                spot = els.DEFAULT_POS.get(e["type"], (0.5, 0.4))
            e["pos"] = [spot[0], spot[1]]
            taken.append(tuple(spot))


def render_format(recipe, fmt_name, out, work, brand, voice_pack, log=print, grid=None):
    fmt = get_format(fmt_name)
    w, h = fmt["w"], fmt["h"]
    voice, voice_len, delay, words = voice_pack
    platform = recipe.get("platform", "universal")
    look = recipe.get("look", brand.look)
    lut = fx.lut_for(look, work)
    scenes, trans, starts, total = plan(recipe, voice_len + delay if voice else 0, fmt["fps"], grid)
    scenes = [kits.expand(s) for s in scenes]
    for s in scenes:
        s.setdefault("emoji_set", recipe.get("emoji_set", "fluent-3d"))
        if recipe.get("premium"):   # premium type style for the whole recipe (premium.py)
            s.setdefault("premium", recipe["premium"])
    _read_footage(recipe, scenes, trans, w, h, log)
    for k in range(1, len(scenes)):           # edge transitions are drawn into both neighbouring clips
        if trans[k].get("edge"):
            scenes[k - 1]["_fx_out"] = trans[k]["edge"]
            scenes[k]["_fx_in"] = trans[k]["edge"]
    if voice and voice_len + delay > total + 0.05:
        log(f"warning: voiceover ({voice_len:.1f}s) runs past the edit ({total:.1f}s) and will be cut")

    cap = _caption_cfg(recipe, brand, scenes)
    if words and "captions" not in recipe and not cap["enabled"]:
        log(f"  [{fmt_name}] auto captions off: premium caption elements carry the text (set `captions:` to force)")
    show_caps = bool(cap.get("enabled", True) and words)
    style = cap.get("style", "pop")
    cap_size = round(w * STYLES[style]["size"])
    zone = safe_zone(w, h, platform)
    cap_pos = cap.get("position", 1 - (zone["bottom"] + cap_size * 1.6) / h if zone["bottom"] else 0.86)
    # layouts and cards keep their type above the caption band (two caption lines + air)
    band = round(h * (1 - cap_pos) + cap_size * 2.4) if show_caps else 0

    clips, reused = [], 0
    use_cache = recipe.get("cache", True) is not False
    for i, scene in enumerate(scenes):
        clip, hit = render_scene_cached(i, scene, fmt, brand, work, lut, platform, look, band, cache=use_cache)
        clips.append(clip)
        reused += hit
        log(f"  [{fmt_name}] scene {i + 1}/{len(scenes)}  {_scene_kind(scene):<6} {float(scene['duration']):.2f}s"
            + ("  cached" if hit else ""))
    LAST_SCENES.update(rendered=len(scenes) - reused, cached=reused)
    log(f"  [{fmt_name}] scene cache: {len(scenes) - reused} rendered, {reused} cached")
    joined = _join(clips, trans, starts, fmt, work)
    got = ff.duration(joined)
    if abs(got - total) > 2 / fmt["fps"]:
        raise RuntimeError(f"joined timeline is {got:.2f}s, expected {total:.2f}s (transition longer than a scene?)")

    stop = next((starts[k] for k, sc in enumerate(scenes) if sc.get("mute_music")), None)
    raw = _mix(recipe, joined, voice, delay, _cues(recipe, scenes, trans, starts, grid), total, work, grid, stop)
    loud = audio.master(raw, work / "mix.wav")

    vf = []
    pulse = (recipe.get("music") or {}).get("pulse") if isinstance(recipe.get("music"), dict) else None
    if pulse and grid:
        # zoom kick on every beat, decaying over ~100 ms; captions are added after, so they stay still
        amt = 0.035 if pulse is True else float(pulse)
        z = f"(1+{amt}*exp(-mod(t-{grid['offset']:.4f}+{grid['beat']:.5f}*8,{grid['beat']:.5f})*14))"
        vf.append(f"scale=w='trunc(iw*{z}/2)*2':h='trunc(ih*{z}/2)*2':eval=frame:flags=bicubic,crop={w}:{h}")
    if show_caps:
        write_ass(words, work / "captions.ass", w, h, font=cap.get("font"), color=cap.get("color", "#ffffff"),
                  accent=cap.get("accent", brand.accent), words_per_line=cap.get("words"),
                  position=cap_pos, uppercase=cap.get("uppercase"), style=style, box_color=brand.ink,
                  size=round(w * float(cap["size"])) if cap.get("size") else None)   # size: fraction of width
        vf.append(f"ass=captions.ass:fontsdir='{FONT_DIR}'")
    grain = recipe.get("grain", brand.grain)
    if grain:
        vf.append(f"noise=c0s={min(round(grain * 160), 16)}:c0f=t")
    if recipe.get("progress"):
        bar = max(4, round(h / 320))
        y = 0 if recipe["progress"] != "bottom" else h - bar
        # A full-width bar slid in by overlay (x follows time). drawbox can't do this: in its expressions `t` is the
        # line thickness, and FFmpeg 7+ rejects the zero width it evaluates to at startup.
        vf.append(f"split[pbase][pb];[pb]crop=iw:{bar}:0:{y},drawbox=x=0:y=0:w=iw:h=ih:color={brand.accent}@1:t=fill[pbar];"
                  f"[pbase][pbar]overlay=x='-W+W*t/{total:.3f}':y={y}:eval=frame")
    vf.append("setsar=1,format=yuv420p")   # square pixels always: a stray SAR makes players letterbox the reel

    out = Path(out).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    ff.run(["-i", joined, "-i", work / "mix.wav", "-map", "0:v", "-map", "1:a", "-vf", ",".join(vf),
            "-c:v", "libx264", "-profile:v", "high", "-preset", recipe.get("preset", "medium"),
            "-crf", recipe.get("crf", ENCODE["crf"]), "-maxrate", ENCODE["maxrate"], "-bufsize", ENCODE["bufsize"],
            "-pix_fmt", "yuv420p", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
            "-color_range", "tv", "-c:a", "aac", "-b:a", ENCODE["audio_bitrate"], "-ar", ENCODE["audio_rate"],
            "-movflags", "+faststart", "-t", f"{total:.3f}", out], cwd=work)
    log(f"  [{fmt_name}] {out.name}  {total:.1f}s  {w}x{h}  {loud['integrated_lufs']} LUFS / "
        f"{loud['true_peak_dbtp']} dBTP")
    return {"file": out.name, "format": fmt_name, "width": w, "height": h, "fps": fmt["fps"],
            "duration_s": round(total, 3), "size_mb": round(out.stat().st_size / 1e6, 2), **loud}


def _thumbnail(recipe, brand, out_dir, stem, formats):
    """Poster-layout thumbnail (16:9) and vertical cover from the same spec."""
    spec = recipe.get("thumbnail")
    if not spec:
        return []
    if spec is True:
        first = next((s for s in recipe["scenes"] if s.get("image")), None)
        if not first:
            return []
        spec = {"layout": "editorial", "image": first["image"], "focus": first.get("focus", (0.5, 0.5)),
                "title": recipe.get("title") or first.get("title", ""), "kicker": first.get("kicker")}
    spec = dict(spec)
    spec.setdefault("layout", "editorial")
    made = []
    targets = [("thumbnail", f"{stem}-thumbnail.jpg")]
    if "reel" in formats:
        targets.append(("reel", f"{stem}-cover.jpg"))
    for fmt_name, name in targets:
        fmt = get_format(fmt_name)
        img = compose_page({**spec, "brand": None}, fmt["w"], fmt["h"], brand=brand,
                           platform=recipe.get("platform", "universal"))
        img.save(out_dir / name, quality=93, subsampling=0)
        made.append(name)
    return made


def placeholders(node, path=""):
    """`<...>` values left in a recipe (template slots, `<rewrite: ...>` lines)."""
    if isinstance(node, dict):
        return [p for k, v in node.items() for p in placeholders(v, f"{path}.{k}" if path else k)]
    if isinstance(node, list):
        return [p for i, v in enumerate(node) for p in placeholders(v, f"{path}[{i}]")]
    return [f"{path}: {node}"] if isinstance(node, str) and re.search(r"<[^<>\n]{2,}>", node) else []


VIDEO_EXTS = (".mp4", ".mov", ".m4v", ".mkv")


def render_video(recipe, out, workdir=None, log=print):
    """Render one video, or every format in `deliver:` (out is then a folder or base name).
    Intermediates (~200 MB per minute of video) go to `workdir` if given and are kept;
    otherwise to a temporary folder that is removed when the render ends or fails."""
    left = placeholders(recipe)
    if left:
        raise SystemExit("Fill these before rendering:\n  " + "\n  ".join(left[:20]))
    out = Path(out)
    if not recipe.get("deliver") and out.suffix.lower() not in VIDEO_EXTS:   # fail now, not at the final mux
        out = out.with_name(out.name + ".mp4")
        log(f"output: {out}")
    if workdir:
        return _render_video(recipe, out, Path(workdir).resolve(), log)
    with tempfile.TemporaryDirectory(prefix="contentkit-") as tmp:
        return _render_video(recipe, out, Path(tmp), log)


def _pick(hits, kind, want_secs=0.0, vertical=True):
    """The best hit: right orientation, long enough (video), biggest."""
    def score(a):
        tall = a.height >= a.width if a.width and a.height else True
        long_enough = (a.duration or 0) >= want_secs if kind == "video" else True
        return (tall == vertical, long_enough, min(a.width or 0, 2160) * (a.height or 1))
    return max(hits, key=score)


def resolve_sources(recipe, log=print):
    """`video: {search: "steam rising from momo"}`, `image: {search: ..., source: wikimedia}`,
    `music: {search: "upbeat acoustic"}` -> local files from the free sources, checked against `use:`
    (client | meme | personal, default client). Returns the sourced paths."""
    from . import sources
    use = recipe.get("use", "client")
    vertical = get_format(recipe.get("format", "reel"))["h"] >= get_format(recipe.get("format", "reel"))["w"]
    used = []

    def one(spec, kind, secs=0.0):
        try:
            hits = sources.find(kind, spec["search"], n=12, use=spec.get("use", use), source=spec.get("source"),
                                **({"orientation": "portrait" if vertical else "landscape"}
                                   if spec.get("source") in ("pexels", "unsplash") else {}))
        except sources.SourceError as e:
            raise SystemExit(str(e))
        if not hits:
            raise SystemExit(f"no {kind} found for '{spec['search']}' that `use: {use}` allows")
        path, a, last = None, None, None
        best = _pick(hits, kind, secs, vertical)
        for cand in [best] + [h for h in hits if h is not best]:
            try:
                path, a = str(sources.get(cand)), cand
                break
            except sources.SourceError as e:   # refused / gone: the next hit
                last = e
        if not path:
            raise SystemExit(f"could not download any {kind} for '{spec['search']}': {last}")
        log(f"  {kind}: '{spec['search']}' -> {a.source} \"{a.title[:40]}\" ({a.license})")
        used.append(path)
        return path

    for sc in recipe.get("scenes", []):
        for kind in ("video", "image"):
            v = sc.get(kind)
            if isinstance(v, dict) and v.get("search"):
                sc[kind] = one(v, kind, float(sc.get("duration") or 3) + float(v.get("start", 0)))
                if v.get("start") is not None:
                    sc.setdefault("start", v["start"])
        for e in sc.get("elements") or []:
            if isinstance(e, dict) and e.get("type") == "gif" and isinstance(e.get("file"), dict):
                e["file"] = one({**e["file"], "use": e["file"].get("use", "meme")}, "gif")
    m = recipe.get("music")
    if isinstance(m, dict) and m.get("search") and not m.get("file"):
        m["file"] = one(m, "audio", float(recipe.get("duration") or 20))
    return used


def _write_credits(recipe, out, log):
    from .sources import credits_for
    lines = credits_for(recipe.get("_sourced", []))
    if lines:
        f = Path(out).with_suffix(".credits.txt") if Path(out).suffix else Path(out) / "credits.txt"
        f.write_text("\n".join(lines) + "\n")
        log(f"credits needed ({len(lines)}): put them in the caption or description -> {f}")


def _render_video(recipe, out, base_work, log):
    recipe["_sourced"] = resolve_sources(recipe, log)
    brand = load_brand(recipe.get("brand"))
    base_work.mkdir(parents=True, exist_ok=True)
    voice_pack = prepare_voice(recipe, base_work, log)
    grid = music_grid(recipe, log)
    out = Path(out)
    formats = recipe.get("deliver")

    if not formats:
        render_format(recipe, recipe.get("format", "reel"), out, base_work, brand, voice_pack, log, grid)
        _write_credits(recipe, out, log)
        if recipe.get("srt") and voice_pack[3]:
            write_srt(voice_pack[3], out.with_suffix(".srt"))
        return out.resolve()

    out_dir = out if not out.suffix else out.parent / out.stem
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = recipe.get("name") or (out.stem if out.suffix else out.name)
    stem = re.sub(r"[^\w.-]+", "-", stem).strip("-").lower()  # "hotel-Yak & Yeti" -> "hotel-yak-yeti"
    files = []
    for fmt_name in formats:
        work = base_work / fmt_name
        work.mkdir(exist_ok=True)
        files.append(render_format(recipe, fmt_name, out_dir / f"{stem}-{fmt_name}.mp4", work, brand,
                                   voice_pack, log, grid))
    extras = {}
    if voice_pack[3]:
        extras["captions_srt"] = write_srt(voice_pack[3], out_dir / f"{stem}.srt").name
    images = _thumbnail(recipe, brand, out_dir, stem, formats)
    if images:
        extras["images"] = images
    manifest = {"name": stem, "brand": brand.name, "look": recipe.get("look", brand.look),
                "music": {k: round(v, 3) for k, v in grid.items()} if grid else None,
                "videos": files, **extras,
                "spec": {"video": "H.264 High, yuv420p, BT.709, CRF 18 capped at 16 Mb/s (VBV 16M), faststart",
                         "audio": "AAC 256 kb/s, 48 kHz, two-pass loudnorm to -14 LUFS / -1 dBTP"}}
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2))
    _write_credits(recipe, out_dir, log)
    log(f"delivered {len(files)} videos + {len(extras.get('images', []))} images to {out_dir}")
    return out_dir.resolve()
