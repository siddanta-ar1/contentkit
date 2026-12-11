"""Measure one video or poster into named numbers (plus its palette).

Videos: edit rhythm (shots, cut rate, first cut, on-beat share), hook (text / face / motion in the first
second), text and face presence across shots, loudness, tempo, loop, and the visual descriptor averaged
over sampled frames. Posters: the visual descriptor + text coverage, position and faces.
Visual descriptor: brightness, contrast, saturation, colourfulness, warmth, sharpness, edge density,
flat-colour share, symmetry and a 3x3 layout energy grid.
OCR runs on at most 3 frames per video so 10k references stay affordable (~10-20 s each).
"""
import json
import math
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image

from .. import ff, vision

VISUAL = ["luma", "contrast", "saturation", "colorful", "warmth", "sharp", "edges", "flat_share", "symmetry",
          *[f"grid{i}" for i in range(9)]]
TEXT = ["has_text", "text_cover", "text_top", "text_center", "text_bottom", "text_chars", "faces", "face_size"]
VIDEO = ["duration", "shots", "avg_shot", "shot_cv", "first_cut", "cuts_per_10s", "on_beat", "bpm", "lufs",
         "hook_text", "hook_face", "hook_motion", "loops", "motion", "motion_p90", "face_shots", "closeup_shots",
         "text_frames", "aspect"]
POSTER = ["aspect"]
KEYS = {"video": VIDEO + VISUAL + TEXT, "poster": POSTER + VISUAL + TEXT}

# what a person reads in a note, and how to print the value
NAMES = {"duration": ("length", "{:.1f} s"), "shots": ("shot count", "{:.0f}"), "avg_shot": ("average shot", "{:.2f} s"),
         "first_cut": ("first cut", "{:.2f} s"), "cuts_per_10s": ("cuts per 10 s", "{:.1f}"),
         "on_beat": ("cuts on the beat", "{:.0%}"), "lufs": ("loudness", "{:.1f} LUFS"),
         "hook_text": ("text on the first frame", "{:.0%}"), "hook_face": ("face on the first frame", "{:.0%}"),
         "hook_motion": ("movement in the first second", "{:.1f}"), "motion": ("movement", "{:.1f}"),
         "face_shots": ("shots with a face", "{:.0%}"), "text_frames": ("frames with text", "{:.0%}"),
         "luma": ("brightness", "{:.2f}"), "contrast": ("contrast", "{:.2f}"), "saturation": ("saturation", "{:.2f}"),
         "colorful": ("colourfulness", "{:.2f}"), "warmth": ("warmth", "{:+.2f}"), "sharp": ("sharpness", "{:.1f}"),
         "flat_share": ("one flat colour covers", "{:.0%}"), "text_cover": ("text area", "{:.0%}"),
         "text_chars": ("characters of text", "{:.0f}"), "faces": ("faces", "{:.0f}")}


def _hex(c):
    return "#%02x%02x%02x" % tuple(int(v) for v in c)


def palette(rgb, k=5, iters=8):
    """Dominant colours by k-means on a small thumbnail: [(hex, share)], largest first."""
    small = np.asarray(Image.fromarray(rgb).resize((64, max(8, int(64 * rgb.shape[0] / rgb.shape[1])))), np.float32)
    px = small.reshape(-1, 3)
    rng = np.random.default_rng(0)
    c = px[rng.choice(len(px), k, replace=False)]
    for _ in range(iters):
        lab = np.argmin(((px[:, None] - c[None]) ** 2).sum(-1), 1)
        c = np.array([px[lab == j].mean(0) if (lab == j).any() else c[j] for j in range(k)])
    share = np.bincount(lab, minlength=k) / len(px)
    order = np.argsort(-share)
    return [(_hex(c[j]), round(float(share[j]), 3)) for j in order]


def visual(rgb):
    f = rgb.astype(np.float32) / 255
    y = f @ np.array([0.299, 0.587, 0.114], np.float32)
    mx, mn = f.max(-1), f.min(-1)
    rg, yb = f[..., 0] - f[..., 1], 0.5 * (f[..., 0] + f[..., 1]) - f[..., 2]
    gy, gx = np.abs(np.diff(y, axis=0))[:, :-1], np.abs(np.diff(y, axis=1))[:-1]
    edge = (gx + gy) > 0.12
    h, w = edge.shape
    grid = [float(edge[i * h // 3:(i + 1) * h // 3, j * w // 3:(j + 1) * w // 3].mean()) for i in range(3) for j in range(3)]
    tot = sum(grid) or 1
    pal = palette(rgb)
    return {"luma": float(y.mean()), "contrast": float(y.std()),
            "saturation": float(((mx - mn) / np.maximum(mx, 1e-3)).mean()),
            "colorful": float(math.hypot(rg.std(), yb.std()) + 0.3 * math.hypot(rg.mean(), yb.mean())),
            "warmth": float((f[..., 0] - f[..., 2]).mean()), "sharp": math.log1p(vision.sharpness(rgb) or 0),
            "edges": float(edge.mean()), "flat_share": pal[0][1],
            "symmetry": float(1 - np.abs(y - y[:, ::-1]).mean()),
            **{f"grid{i}": g / tot for i, g in enumerate(grid)}}, pal


def text_faces(rgb, ocr=True):
    t = vision.text(rgb) if ocr else None
    fc = vision.faces(rgb)
    box = (t or {}).get("box")
    pos = (t or {}).get("position")
    return {"has_text": float(bool(t and t["text"])) if t is not None else math.nan,
            "text_cover": float(box[2] * box[3]) if box else (0.0 if t is not None else math.nan),
            "text_top": float(pos == "top"), "text_center": float(pos == "center"), "text_bottom": float(pos == "bottom"),
            "text_chars": float(len((t or {}).get("text") or "")) if t is not None else math.nan,
            "faces": float(len(fc)) if fc is not None else math.nan,
            "face_size": float(fc[0][3]) if fc else 0.0}, (t or {}).get("text") or ""


def _mean(dicts):
    keys = dicts[0].keys()
    return {k: float(np.nanmean([d[k] for d in dicts])) if any(not math.isnan(d[k]) for d in dicts) else math.nan
            for k in keys}


def poster(path):
    img = Image.open(path).convert("RGB")
    w, h = img.size
    rgb = np.asarray(img.resize((640, max(1, round(640 * h / w)))))
    vis, pal = visual(rgb)
    tf, words = text_faces(rgb)
    return {"kind": "poster", "num": {"aspect": h / w, **vis, **tf}, "palette": pal, "text": words[:300]}


def video(path, max_frames=8):
    from ..analyze import cuts
    info = ff.probe(path)
    v = next(s for s in info["streams"] if s["codec_type"] == "video")
    dur = float(info["format"]["duration"])
    w, h = int(v["width"]), int(v["height"])
    cut_t = [t for t in cuts(path) if 0.04 < t < dur - 0.04]
    bounds = [0.0] + cut_t + [dur]
    shots = [(a, b) for a, b in zip(bounds, bounds[1:]) if b - a >= 0.04]
    lens = np.array([b - a for a, b in shots]) if shots else np.array([dur])

    # sample: hook frame, shot middles (evenly over the video), the last frame; OCR on 3 of them
    pick = shots if len(shots) <= max_frames else [shots[round(i * (len(shots) - 1) / (max_frames - 1))] for i in range(max_frames)]
    times = [min(0.3, dur / 3)] + [(a + b) / 2 for a, b in pick] + [max(dur - 0.1, 0)]
    ocr_at = {0, len(times) // 2, len(times) - 1}
    vis, tfs, pals, framings, texts = [], [], [], [], []
    for i, t in enumerate(times):
        rgb = vision.frame_at(path, t)
        if rgb is None:
            continue
        vd, pal = visual(rgb)
        tf, words = text_faces(rgb, ocr=i in ocr_at)
        vis.append(vd)
        tfs.append(tf)
        if i in (0, len(times) // 2):
            pals.append(pal)
        framings.append(tf["face_size"])
        if words:
            texts.append(words)
    motions = []
    for a, b in pick[:12]:
        e = vision.frame_at(path, a + min(0.08, (b - a) / 4), width=320)
        l = vision.frame_at(path, b - min(0.08, (b - a) / 4), width=320)
        m = vision.motion(e, l)
        if m is not None:
            motions.append(m)
    first, last = vision.frame_at(path, 0.05, 320), vision.frame_at(path, max(dur - 0.08, 0), 320)
    hook_tf = tfs[0] if tfs else {}

    on_beat = bpm = lufs = math.nan
    if any(s["codec_type"] == "audio" for s in info["streams"]):
        with tempfile.TemporaryDirectory() as td:
            wav = Path(td) / "a.wav"
            try:
                ff.run(["-i", path, "-vn", "-ac", 1, "-ar", 22050, "-t", 90, wav])
                from ..audio import measure
                lufs = float(measure(wav)["input_i"])
                from ..beats import analyze as beats
                g = beats(wav)
                bpm, beat, fb = g["bpm"], g["beat"], g["first_beat"]
                if cut_t:
                    on_beat = sum(min((t - fb) % beat, beat - (t - fb) % beat) <= 0.07 for t in cut_t) / len(cut_t)
            except Exception:  # silent track, speech only, too short
                pass
    ocr_frames = [tfs[i] for i in ocr_at if i < len(tfs) and not math.isnan(tfs[i]["has_text"])]
    num = {"duration": dur, "shots": float(len(shots)), "avg_shot": float(lens.mean()),
           "shot_cv": float(lens.std() / lens.mean()) if lens.mean() else 0.0,
           "first_cut": cut_t[0] if cut_t else dur, "cuts_per_10s": len(cut_t) / dur * 10 if dur else 0.0,
           "on_beat": on_beat, "bpm": bpm, "lufs": lufs,
           "hook_text": hook_tf.get("has_text", math.nan), "hook_face": float(hook_tf.get("face_size", 0) > 0),
           "hook_motion": vision.motion(first, vision.frame_at(path, min(1.0, dur / 2), 320)) or 0.0,
           "loops": float((vision.similarity(first, last) or 0) > 0.85),
           "motion": float(np.mean(motions)) if motions else math.nan,
           "motion_p90": float(np.percentile(motions, 90)) if motions else math.nan,
           "face_shots": float(np.mean([f > 0 for f in framings])) if framings else math.nan,
           "closeup_shots": float(np.mean([f > 0.22 for f in framings])) if framings else math.nan,
           "text_frames": float(np.mean([f["has_text"] for f in ocr_frames])) if ocr_frames else math.nan,
           "aspect": h / w}
    if vis:
        num.update(_mean(vis))
        num.update(_mean(tfs))
    pal = [p for ps in pals for p in ps[:3]]
    return {"kind": "video", "num": num, "palette": pal, "text": " | ".join(texts)[:300]}


def extract(path, kind):
    return video(path) if kind == "video" else poster(path)


def vector(feat, kind):
    return np.array([feat["num"].get(k, math.nan) for k in KEYS[kind]], np.float64)


def item_path(item_id):
    from . import root
    return root() / "items" / item_id / "features.json"


def _one(row):
    out = item_path(row["id"])
    try:
        f = extract(row["path"], row["kind"])
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(f, ensure_ascii=False))
        return row["id"], None
    except Exception as e:
        return row["id"], f"{type(e).__name__}: {str(e)[:150]}"


def run(rows, jobs=2, log=print):
    """Measure every manifest row that has a file and no features yet. Resumable: re-run any time."""
    from concurrent.futures import ProcessPoolExecutor, as_completed
    todo = [r for r in rows if r.get("path") and Path(r["path"]).exists() and not item_path(r["id"]).exists()]
    log(f"features: {len(todo)} to measure ({jobs} at a time)")
    errors = {}
    with ProcessPoolExecutor(max_workers=max(1, jobs)) as pool:
        futs = [pool.submit(_one, r) for r in todo]
        for n, fut in enumerate(as_completed(futs), 1):
            i, err = fut.result()
            if err:
                errors[i] = err
            if n % 25 == 0 or n == len(todo):
                log(f"  {n}/{len(todo)} measured, {len(errors)} failed")
    return errors

