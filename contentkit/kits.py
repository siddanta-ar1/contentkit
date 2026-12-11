"""Meme kits: one word on a scene expands into the edit, the effects, the stickers and the sound.

  - video: media/clip.mp4
    kit: to-be-continued              # or {name: fail, text: "me after one gym day"}

Kits (all sounds are contentkit's own or CC0, no copyrighted meme audio):
  dramatic-zoom     snap zoom on the face + vignette + "dun dun dunnn"
  reaction          zoom + shake + vine boom (the "wait what" moment)
  to-be-continued   freeze the last 1.5 s, sepia, an arrow sticker, record scratch
  fail              freeze + black and white + a red cross + sad trombone
  win               confetti + a "W" sticker + airhorn
  deep-fry          deep-fried colour, shake and a boom at the punchline
  glitch-hit        two glitch hits on the beat
  slowmo            half speed, cinema bars, low boom (the "dramatic walk")
  plot-twist        white flash + shake + "PLOT TWIST" sticker + boom
  pov               "POV: <text>" header bar over the clip
  nobody-me         "Nobody: / Me: <text>" header bar
  time-skip         a "<text> later..." title card with a tick-tock

Values you set on the scene win over the kit's; lists (fx, elements, sfx, texts) are added together.
"""


def _kit(name, dur, text):
    hold = round(min(1.5, dur * 0.55), 3)
    end = max(dur - hold - 0.1, 0.1)       # the freeze frame must exist: the scene only reads dur - hold of source
    k = {
        "dramatic-zoom": {"zoom_to": {"at": min(0.6, dur * 0.3), "scale": 2.2, "hold": max(dur - 0.8, 0.6),
                                      "sfx": "dramatic"},
                          "fx": [{"name": "vignette", "at": min(0.6, dur * 0.3), "until": dur}]},
        "reaction": {"zoom_to": {"at": min(0.5, dur * 0.3), "scale": 1.9, "hold": max(dur - 0.7, 0.5)},
                     "fx": [{"name": "shake", "at": min(0.5, dur * 0.3), "until": min(0.5, dur * 0.3) + 0.35, "sfx": None}]},
        "to-be-continued": {"freeze": {"at": end, "hold": hold},
                            "fx": [{"name": "sepia", "at": end, "until": dur}],
                            "elements": [{"type": "sticker", "text": text or "To be continued", "at": end + 0.1,
                                          "pos": [0.32, 0.82], "anim": "slide", "tilt": 0, "sfx": None}]},
        "fail": {"freeze": {"at": end, "hold": hold, "sfx": "sad-trombone"},
                 "fx": [{"name": "bw", "at": end, "until": dur}],
                 "elements": [{"type": "cross", "text": text or "", "at": end + 0.15, "pos": [0.5, 0.5], "sfx": None}]},
        "win": {"elements": [{"type": "confetti", "at": min(0.3, dur * 0.2), "until": dur},
                             {"type": "sticker", "text": text or "W", "at": min(0.4, dur * 0.25), "pos": [0.5, 0.42],
                              "size": 0.4, "sfx": "airhorn"}]},
        "deep-fry": {"fx": [{"name": "deep-fry", "at": dur * 0.45, "until": dur},
                            {"name": "shake", "at": dur * 0.45, "until": dur * 0.45 + 0.4, "sfx": None}]},
        "glitch-hit": {"fx": [{"name": "glitch", "at": dur * 0.3}, {"name": "glitch", "at": dur * 0.65}]},
        "slowmo": {"speed": 0.5, "fx": [{"name": "bars", "at": 0, "until": dur}],
                   "sfx": [{"name": "boom", "at": 0.05, "volume": 0.6}]},
        "plot-twist": {"fx": [{"name": "flash", "at": dur * 0.4},
                              {"name": "shake", "at": dur * 0.4, "until": dur * 0.4 + 0.4, "sfx": None}],
                       "elements": [{"type": "sticker", "text": text or "PLOT TWIST", "at": dur * 0.4 + 0.05,
                                     "pos": [0.5, 0.3], "sfx": "vine-boom"}]},
        "pov": {"header": f"POV: {text}" if text else "POV: "},
        "nobody-me": {"header": f"Nobody:\n\nMe: {text}"},
        "time-skip": {"title": f"{text or '3 hours'} later...", "sfx": [{"name": "tick", "at": k * 0.5, "volume": 0.5}
                                                                     for k in range(int(dur / 0.5))]},
    }
    if name not in k:
        raise SystemExit(f"unknown kit '{name}'. Choose from: {', '.join(sorted(k))}")
    return k[name]


NAMES = ("dramatic-zoom", "reaction", "to-be-continued", "fail", "win", "deep-fry", "glitch-hit", "slowmo",
         "plot-twist", "pov", "nobody-me", "time-skip")


def expand(scene):
    """Scene with its kit applied (needs the planned duration)."""
    kit = scene.get("kit")
    if not kit:
        return scene
    kit = {"name": kit} if isinstance(kit, str) else dict(kit)
    base = _kit(kit["name"], float(scene["duration"]), kit.get("text", ""))
    out = dict(scene)
    for key, val in base.items():
        if key in ("fx", "elements", "sfx", "texts"):
            out[key] = list(val) + list(scene.get(key) or [])
        elif key not in scene:
            out[key] = val
    if "header" in out and not out.get("video"):
        out.pop("header")                            # header only applies to video scenes
    return out
