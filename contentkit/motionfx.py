"""Edit transitions and scene effects the way short-form editors use them.

Cut transitions (`transition: whip-left` on a scene, or for the whole recipe):
  whip-left|right|up|down  a fast pan with motion blur across the cut (travel, sport, energy)
  zoom-punch               zoom into the last frames, land zoomed-out on the next shot (the TikTok zoom)
  flash                    a white flash over the cut (beat drops, reveals)
  dip                      a quick dip through black (calmer brands)
  glitch                   RGB split + jitter + noise (tech, gaming, high energy)
  shake                    the next shot lands with a camera shake (impacts, punchlines)
  blur                     defocus out, refocus in (soft, beauty, food)
  light-leak / film-burn   a warm light washes over the cut (lifestyle, weddings, heritage)

They are not crossfades: each one is drawn into the last frames of the outgoing clip and the
first frames of the incoming clip, so the cut itself stays a cut and stays on the beat.
Each brings its own sound (whip, zoom-in, flash, glitch-short, impact, swish, film-burn) unless the recipe
sets `transition_sfx: null`, or a beat-synced edit lets the music carry the cut.

Scene effects (`fx: [deep-fry, {name: shake, at: 1.2, until: 1.6}]`):
  bw, sepia, deep-fry, vhs, glitch, rgb-split, shake, blur, vignette, bars, flash, warm, cool
"""
# name -> (seconds out, seconds in, default sound)
EDGE = {
    "whip-left": (0.18, 0.2, "whip"), "whip-right": (0.18, 0.2, "whip"),
    "whip-up": (0.18, 0.2, "whip"), "whip-down": (0.18, 0.2, "whip"),
    "zoom-punch": (0.24, 0.2, "zoom-in"),
    "flash": (0.1, 0.22, "flash"),
    "dip": (0.15, 0.2, None),
    "glitch": (0.14, 0.14, "glitch-short"),
    "shake": (0.0, 0.34, "impact"),
    "blur": (0.2, 0.24, "swish"),
    "light-leak": (0.35, 0.4, "swish"),
    "film-burn": (0.3, 0.4, "film-burn"),
}

_WHIP = {"whip-left": ("horizontal", 0.07), "whip-right": ("horizontal", -0.07),
         "whip-up": ("vertical", 0.07), "whip-down": ("vertical", -0.07)}
_LEAK = {"light-leak": ("0xffb347", "0xff5e3a"), "film-burn": ("0xfff1c1", "0xff7a00")}


def is_edge(name):
    return name in EDGE


def edge_sound(name):
    return EDGE[name][2] if name in EDGE else None


def _chain(name, side, d, w, h, fps):
    """Filter chain for one edge segment of length d (segment-local time starts at 0)."""
    n = max(round(d * fps) - 1, 1)
    if name in _WHIP:
        axis, speed = _WHIP[name]
        blur = f"avgblur=sizeX={max(w // 14, 2)}:sizeY=1" if axis == "horizontal" else f"avgblur=sizeX=1:sizeY={max(h // 14, 2)}"
        return f"scroll={axis}={speed},tmix=frames=3,{blur}"
    if name == "zoom-punch":
        p = f"(on/{n})" if side == "out" else f"(1-on/{n})"
        return (f"zoompan=z='1+0.7*pow({p},2)':x='iw/2-iw/zoom/2':y='ih/2-ih/zoom/2':d=1:s={w}x{h}:fps={fps},"
                f"gblur=sigma=5")
    if name == "flash":
        return (f"fade=t=out:st=0:d={d:.3f}:color=white" if side == "out"
                else f"fade=t=in:st=0:d={d:.3f}:color=white")
    if name == "dip":
        return (f"fade=t=out:st=0:d={d:.3f}" if side == "out" else f"fade=t=in:st=0:d={d:.3f}")
    if name == "glitch":
        j = max(w // 60, 4)
        return (f"rgbashift=rh=-{j * 2}:bh={j * 2}:gv={j // 2},noise=alls=45:allf=t+u,"
                f"crop={w - 2 * j}:{h}:'{j}+{j}*sin(n*2.7)':0,scale={w}:{h}")
    if name == "shake":
        j = max(w // 40, 6)
        return (f"crop={w - 2 * j}:{h - 2 * j}:'{j}+{j}*sin(n*2.1)*exp(-n/{fps * 0.12:.2f})':"
                f"'{j}+{j}*cos(n*1.7)*exp(-n/{fps * 0.12:.2f})',scale={w}:{h}")
    if name == "blur":
        return "gblur=sigma=18"
    if name in _LEAK:
        c0, c1 = _LEAK[name]
        k = f"min(T/{d:.3f},1)" if side == "out" else f"max(1-T/{d:.3f},0)"
        return ("format=gbrp[__a];"
                f"gradients=s={w}x{h}:c0={c0}:c1={c1}:x0=0:y0={h}:x1={w}:y1=0:d={d + 0.1:.3f}:speed=0.04:rate={fps},format=gbrp[__g];"
                f"[__a][__g]blend=all_expr='A+B*{k}*(1-A/255)'")
    raise SystemExit(f"unknown transition '{name}'")


def edges(graph, last, scene, w, h, fps, dur, tag):
    """Draw the transition edges into one scene's video. Returns the new label."""
    fin, fout = scene.get("_fx_in"), scene.get("_fx_out")
    din = EDGE[fin][1] if fin in EDGE else 0.0
    dout = EDGE[fout][0] if fout in EDGE else 0.0
    if not din and not dout:
        return last
    room = max(dur - 0.12, 0.0)
    if din + dout > room:                       # very short scene: shrink both edges
        k = room / (din + dout) if din + dout else 0
        din, dout = din * k, dout * k
    din, dout = round(din * fps) / fps, round(dout * fps) / fps
    if din <= 0 and dout <= 0:
        return last
    norm = f"scale={w}:{h},setsar=1,format=rgb24"
    parts, segs = [], []
    k = sum(1 for x in (din, dout) if x > 0) + 1
    graph.append(f"{last}{norm},split={k}" + "".join(f"[{tag}s{j}]" for j in range(k)))
    j = 0
    if din > 0:
        c = _chain(fin, "in", din, w, h, fps).replace("__", f"{tag}i")
        graph.append(f"[{tag}s{j}]trim=0:{din:.4f},setpts=PTS-STARTPTS,{c},{norm}[{tag}h]")
        segs.append(f"[{tag}h]")
        j += 1
    graph.append(f"[{tag}s{j}]trim={din:.4f}:{dur - dout:.4f},setpts=PTS-STARTPTS[{tag}b]")
    segs.append(f"[{tag}b]")
    j += 1
    if dout > 0:
        c = _chain(fout, "out", dout, w, h, fps).replace("__", f"{tag}o")
        graph.append(f"[{tag}s{j}]trim={dur - dout:.4f},setpts=PTS-STARTPTS,{c},{norm}[{tag}t]")
        segs.append(f"[{tag}t]")
    graph.append(f"{''.join(segs)}concat=n={len(segs)}:v=1:a=0[{tag}e]")
    return f"[{tag}e]"


# --- scene effects ---------------------------------------------------------------------

FX_SOUNDS = {"flash": "flash", "glitch": "glitch-short", "shake": "impact", "deep-fry": "vine-boom"}


def _fx(name, w, h, fps, on):
    en = f":enable='{on}'"
    j = max(w // 45, 6)
    return {
        "bw": f"hue=s=0{en}",
        "sepia": f"colorchannelmixer=.393:.769:.189:0:.349:.686:.168:0:.272:.534:.131{en}",
        "warm": f"colorbalance=rs=.08:gs=.02:bs=-.08:rm=.06:bm=-.05{en}",
        "cool": f"colorbalance=rs=-.06:bs=.08:rm=-.04:bm=.06{en}",
        "deep-fry": f"eq=saturation=3:contrast=1.7:brightness=0.04{en},unsharp=7:7:2.5{en},noise=alls=22:allf=t{en}",
        "vhs": f"rgbashift=rh=6:bh=-6{en},eq=saturation=1.35:contrast=1.1{en},noise=alls=16:allf=t{en}",
        "glitch": f"rgbashift=rh=-{j * 2}:bh={j * 2}{en},noise=alls=40:allf=t+u{en}",
        "rgb-split": f"rgbashift=rh=-{j}:bh={j}{en}",
        "blur": f"gblur=sigma=14{en}",
        "vignette": f"vignette=angle=PI/4{en}",
        "bars": f"drawbox=x=0:y=0:w=iw:h=ih*0.11:color=black:t=fill{en},drawbox=x=0:y=ih*0.89:w=iw:h=ih*0.11:color=black:t=fill{en}",
        "flash": f"drawbox=x=0:y=0:w=iw:h=ih:color=white@0.85:t=fill{en}",
        "shake": (f"crop={w - 2 * j}:{h - 2 * j}:'if({on},{j}+{j}*sin(n*2.3),{j})':'if({on},{j}+{j}*cos(n*1.9),{j})',"
                  f"scale={w}:{h}"),
    }[name]


FX_NAMES = ("bw", "sepia", "warm", "cool", "deep-fry", "vhs", "glitch", "rgb-split", "blur", "vignette", "bars",
            "flash", "shake")


def scene_fx(scene, w, h, fps, dur):
    """Comma-joined filters for `fx:` on a scene, or ''. Times are seconds into the scene."""
    out = []
    for f in scene.get("fx") or []:
        f = {"name": f} if isinstance(f, str) else dict(f)
        if f["name"] not in FX_NAMES:
            raise SystemExit(f"unknown fx '{f['name']}'. Choose from: {', '.join(FX_NAMES)}")
        default_len = {"flash": 0.1, "glitch": 0.3, "shake": 0.4}.get(f["name"], dur)
        a = float(f.get("at", 0))
        b = float(f.get("until", a + default_len))
        out.append(_fx(f["name"], w, h, fps, f"between(t,{a:.3f},{b:.3f})"))
    return ",".join(out)


def fx_cues(scene):
    """Sounds that come with scene effects: (name, seconds into scene, volume)."""
    cues = []
    for f in scene.get("fx") or []:
        f = {"name": f} if isinstance(f, str) else f
        snd = f.get("sfx", FX_SOUNDS.get(f["name"]))
        if snd:
            cues.append((snd, float(f.get("at", 0)), float(f.get("sfx_volume", 0.7))))
    return cues
