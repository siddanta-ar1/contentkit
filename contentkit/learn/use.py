"""Use the trained model: score a render, brief the planner, find nearest references, export a
fine-tuning set (own / client / licensed only)."""
import json
import math
import shutil
from collections import Counter
from pathlib import Path

import numpy as np

from . import data, root
from .features import KEYS, NAMES, extract, vector
from .model import Scaler, load_model, predict

# features worth a note when they fall outside the format's usual range (others feed the score only)
NOTE_KEYS = ["duration", "first_cut", "avg_shot", "cuts_per_10s", "on_beat", "hook_text", "hook_motion", "motion",
             "text_frames", "lufs", "contrast", "saturation", "sharp", "flat_share", "text_cover", "text_chars"]


def _fmt(k, v):
    return NAMES.get(k, (k, "{:.2f}"))[1].format(v)


def _model(kind):
    m = load_model()
    if not m or kind not in m["ranker"]:
        raise SystemExit("no trained model for this kind yet: run `contentkit learn train`")
    return m


def nearest(m, kind, z, k=5, exclude=()):
    ids, Z, fm = m["index"][kind]
    d = ((Z - z) ** 2).sum(1)
    order = [i for i in np.argsort(d) if ids[i] not in exclude][:k]
    rows = {r["id"]: r for r in data.manifest()}
    return [{"id": str(ids[i]), "format": str(fm[i]), "distance": round(float(math.sqrt(d[i])), 2),
             "ref": rows.get(str(ids[i]), {}).get("url") or rows.get(str(ids[i]), {}).get("path", "")} for i in order]


def score(path, fmt=None):
    """{score 0-100, format, notes, nearest} for a finished video or poster."""
    kind = data.kind_of(path)
    if not kind:
        raise SystemExit(f"not a video or image: {path}")
    m = _model(kind)
    feat = extract(path, kind)
    r = m["ranker"][kind]
    z = Scaler.from_dict(r["scaler"])(vector(feat, kind)[None])
    s = float(predict(np.array(r["beta"]), z)[0])
    near = nearest(m, kind, z[0], k=7)
    if not fmt:
        fmt = Counter(n["format"] for n in near).most_common(1)[0][0]
    pri = m["priors"][kind].get(fmt) or m["priors"][kind]["*"]
    notes = []
    for k in NOTE_KEYS:
        if k not in pri or k not in feat["num"]:
            continue
        v, (p10, p25, p50, p75, p90) = feat["num"][k], pri[k]
        if v is None or (isinstance(v, float) and math.isnan(v)) or p10 is None:
            continue
        slack = 0.1 * max(p90 - p10, abs(p50) * 0.1, 1e-6)   # don't flag a rounding error at the edge
        if v < p10 - slack or v > p90 + slack:
            name = NAMES.get(k, (k,))[0]
            notes.append({"key": k, "severity": "improve",
                          "note": f"{name} is {_fmt(k, v)}; strong {fmt} references are usually {_fmt(k, p25)}–{_fmt(k, p75)} (median {_fmt(k, p50)})"})
    return {"score": round(100 * s), "kind": kind, "format": fmt, "format_n": pri["n"],
            "notes": notes, "nearest": near[:5], "palette": feat["palette"][:5]}


def brief(fmt, kind="video"):
    """A few lines the planner (lts-studio stage 2) can read: what this format's good examples do."""
    m = _model(kind)
    pri = m["priors"][kind].get(fmt)
    if not pri:
        known = ", ".join(sorted(g for g in m["priors"][kind] if g != "*")[:30])
        return f"(no learned format '{fmt}'; known: {known})"
    keys = ["duration", "first_cut", "avg_shot", "cuts_per_10s", "on_beat", "hook_text", "text_frames", "face_shots"] \
        if kind == "video" else ["aspect", "text_cover", "text_chars", "flat_share", "contrast", "saturation", "faces"]
    parts = [f"{NAMES.get(k, (k,))[0]} {_fmt(k, pri[k][1])}–{_fmt(k, pri[k][3])}" for k in keys if pri.get(k) and pri[k][1] is not None]
    pal = ", ".join(c for c, _ in pri.get("palette", [])[:5])
    ex = [f.get("exemplars", [])[:2] for f in m["formats"].get(kind, []) if any(l[0] == fmt for l in f["labels"])]
    label = "reference" if fmt == "*" else f"'{fmt}'"
    lines = [f"Learned from {pri['n']} strong {label} {kind}s: " + "; ".join(parts) + ".",
             f"Common colours: {pal}." if pal else ""]
    if ex:
        lines.append("Study: " + " ".join(e for grp in ex[:2] for e in grp if e))
    return "\n".join(l for l in lines if l)


def export(out, kinds=("poster", "video"), log=print):
    """Fine-tuning set for a generator (image LoRA, style model): ONLY own / client / licensed items.
    Third-party references never leave as training images; they inform priors and the ranker only."""
    out = Path(out)
    (out / "images").mkdir(parents=True, exist_ok=True)
    lab = data.labels()
    ok = skipped = 0
    with (out / "captions.jsonl").open("w", encoding="utf-8") as f:
        for r in data.manifest():
            if r["kind"] not in kinds or not r.get("path") or not Path(r["path"]).exists():
                continue
            if r.get("license") not in ("own", "client", "licensed") or lab.get(r["id"], {}).get("verdict") == "bad":
                skipped += 1
                continue
            fp = root() / "items" / r["id"] / "features.json"
            feat = json.loads(fp.read_text()) if fp.exists() else {}
            if r["kind"] == "poster":
                dest = out / "images" / f"{r['id']}{Path(r['path']).suffix.lower()}"
                shutil.copy2(r["path"], dest)
            else:
                from .. import vision
                from PIL import Image
                rgb = vision.frame_at(r["path"], 0.3, width=1024)
                if rgb is None:
                    continue
                dest = out / "images" / f"{r['id']}.jpg"
                Image.fromarray(rgb).save(dest, quality=92)
            cap = f"{r.get('format', '')} {r['kind']}, palette {' '.join(c for c, _ in feat.get('palette', [])[:3])}"
            if feat.get("text"):
                cap += f", text: {feat['text'][:80]}"
            f.write(json.dumps({"file": f"images/{dest.name}", "caption": cap, "format": r.get("format"),
                                "license": r["license"]}, ensure_ascii=False) + "\n")
            ok += 1
    log(f"export {out}: {ok} items; {skipped} left out (reference / unlicensed / judged bad)")
    return ok


def status():
    rows = data.manifest()
    lab = data.labels()
    have = sum(1 for r in rows if (root() / "items" / r["id"] / "features.json").exists())
    c = Counter((r["kind"], bool(r.get("path"))) for r in rows)
    m = load_model()
    return "\n".join([
        f"data:      {root()}",
        f"manifest:  {len(rows)} items  (video {c[('video', True)]} files + {c[('video', False)]} links, "
        f"poster {c[('poster', True)]} files + {c[('poster', False)]} links)",
        f"measured:  {have}",
        f"verdicts:  {len(lab)} ({sum(v['verdict'] == 'good' for v in lab.values())} good)",
        f"licenses:  " + ", ".join(f"{k} {n}" for k, n in Counter(r.get('license') for r in rows).most_common()),
        f"model:     {m['meta'] if m else 'not trained'}"])
