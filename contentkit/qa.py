"""Delivery QA for a finished reel: the checks a client upload fails on, plus sheets to eyeball it.

  contentkit qa final.mp4 [--reference refs/name] [--fix-sar] [-o qa/]

Checks: 1080x1920, square pixels (SAR 1:1; --fix-sar rewrites it losslessly for H.264/HEVC), loudness -14 +-1 LUFS
and true peak <= -1 dBTP, black frames. Writes contact.jpg; with --reference (a `reference analyze` folder, its
analysis.json, or a video) also side-by-side.jpg (ours | reference at the same times) and a cut-timing comparison.
"""
import json
import re
import subprocess
from pathlib import Path

from PIL import Image

from . import ff
from .audio import measure

SIZE = (1080, 1920)
LUFS, LUFS_TOL, MAX_TP = -14.0, 1.0, -1.0
CUT_TOL = 0.07   # two frames at 30 fps


def black_frames(src):
    err = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(src), "-vf",
                          "blackdetect=d=0.03:pix_th=0.08:pic_th=0.95", "-an", "-f", "null", "-"],
                         capture_output=True, text=True).stderr
    return [(float(a), float(b)) for a, b in re.findall(r"black_start:([\d.]+) black_end:([\d.]+)", err)]


def fix_sar(src, out):
    """Same picture with SAR 1:1: a bitstream rewrite for H.264/HEVC, else a re-encode."""
    v = next(s for s in ff.probe(src)["streams"] if s["codec_type"] == "video")
    bsf = {"h264": "h264_metadata", "hevc": "hevc_metadata"}.get(v["codec_name"])
    if bsf:
        ff.run(["-i", src, "-map", 0, "-c", "copy", "-bsf:v", f"{bsf}=sample_aspect_ratio=1/1", "-aspect",
                f"{v['width']}:{v['height']}", "-movflags", "+faststart", out])
    else:
        ff.run(["-i", src, "-map", 0, "-vf", "setsar=1", "-c:v", "libx264", "-crf", 16, "-pix_fmt", "yuv420p",
                "-c:a", "copy", "-movflags", "+faststart", out])
    return Path(out)


def compare_cuts(ours, ref, tol=CUT_TOL):
    """Match each reference cut to our nearest cut within tol seconds."""
    offs = [min((c - r for c in ours), key=abs) for r in ref if ours and min(abs(c - r) for c in ours) <= tol]
    return {"ours": len(ours), "reference": len(ref), "matched": len(offs),
            "mean_offset_s": round(sum(offs) / len(offs), 3) if offs else None,
            "missed": [r for r in ref if not ours or min(abs(c - r) for c in ours) > tol],
            "extra": [c for c in ours if not ref or min(abs(c - r) for r in ref) > tol]}


def _ref_cuts(reference):
    p = Path(reference)
    if p.is_dir():
        p = p / "analysis.json"
    if p.suffix == ".json":
        a = json.loads(p.read_text())
        return [s["start"] for s in a["shots"]][1:], p.parent / a["file"]
    from .analyze import cuts
    return cuts(p), p


def side_by_side(ours, ref, out, every=0.5, tile_w=216):
    """Ours | reference pairs at the same timestamps (every `every` s), timecoded, on one sheet."""
    from .brand import load_brand
    from .proof import _frame, _sheet, _timecode
    dur = min(ff.duration(ours), ff.duration(ref))
    times = [k * every for k in range(int(dur / every))][:48] or [0.0]
    tiles = []
    for t in times:
        a, b = _frame(ours, t, tile_w), _frame(ref, t, tile_w)
        pair = Image.new("RGB", (tile_w * 2 + 6, max(a.height, b.height)), "white")
        pair.paste(a, (0, 0))
        pair.paste(b, (tile_w + 6, 0))
        tiles.append(pair)
    _sheet(tiles, [_timecode(t) for t in times], "ours | reference", f"every {every:g}s", min(8, len(tiles)),
           load_brand(), tile_w * 2 + 6).save(out, quality=88)
    return Path(out)


def qa(video, out_dir=None, reference=None, fix=False, log=print):
    """Run the checks; returns {"checks": {name: {ok, value}}, "files": [...], ...} and writes qa.json."""
    video = Path(video)
    out_dir = Path(out_dir or video.with_name(video.stem + "_qa"))
    out_dir.mkdir(parents=True, exist_ok=True)
    v = next(s for s in ff.probe(video)["streams"] if s["codec_type"] == "video")
    sar = v.get("sample_aspect_ratio", "1:1")
    checks = {"size": {"ok": (int(v["width"]), int(v["height"])) == SIZE, "value": f"{v['width']}x{v['height']}"},
              "sar": {"ok": sar in ("1:1", "0:1"), "value": sar}}
    report = {"file": str(video), "checks": checks, "files": []}
    if fix and not checks["sar"]["ok"]:
        fixed = video.with_name(video.stem + "_sar1" + video.suffix)
        fix_sar(video, fixed)
        report["fixed"] = str(fixed)
        log(f"  SAR {sar} -> 1:1: {fixed}")
    if ff.has_audio(video):
        m = measure(video)
        i, tp = float(m["input_i"]), float(m["input_tp"])
        checks["loudness"] = {"ok": abs(i - LUFS) <= LUFS_TOL, "value": f"{i:.1f} LUFS"}
        checks["true_peak"] = {"ok": tp <= MAX_TP, "value": f"{tp:.1f} dBTP"}
    else:
        checks["loudness"] = {"ok": False, "value": "no audio"}
    blacks = black_frames(video)
    checks["black_frames"] = {"ok": not blacks, "value": blacks}
    from .proof import video_sheet
    report["files"].append(str(video_sheet(video, out_dir / "contact.jpg", count=24)))
    if reference:
        from .analyze import cuts
        ref_cuts, ref_video = _ref_cuts(reference)
        report["cuts"] = compare_cuts(cuts(video), ref_cuts)
        if Path(ref_video).exists():
            report["files"].append(str(side_by_side(video, ref_video, out_dir / "side-by-side.jpg")))
    report["ok"] = all(c["ok"] for c in checks.values())
    (out_dir / "qa.json").write_text(json.dumps(report, indent=2))
    for name, c in checks.items():
        log(f"  {'PASS' if c['ok'] else 'FAIL'}  {name:<12} {c['value'] if c['value'] != [] else 'none'}")
    if "cuts" in report:
        c = report["cuts"]
        log(f"  cuts: {c['matched']}/{c['reference']} reference cuts matched within {CUT_TOL}s "
            f"(ours {c['ours']}, mean offset {c['mean_offset_s'] if c['matched'] else '-'}s)")
    log(f"  sheets: {', '.join(report['files'])}")
    return report
