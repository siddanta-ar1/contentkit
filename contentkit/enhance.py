"""Shot-quality pass: upscale before the crop, so a 16:9 source cropped to 9:16 isn't enlarged 1.8x from 1080p.

  contentkit enhance shot.mp4 --for 9:16 [--start 12.4 --duration 2.1] [--upscale off|local|fal] [--max-usd 1]

Only the frames you need are extracted (--start/--duration). When the crop has to be enlarged more than 1.3x, the
span is upscaled first: `local` = realesrgan-ncnn-vulkan if it is on PATH, else plain lanczos (free, no detail added);
`fal` = fal.ai's ByteDance video upscaler (or Recraft crisp upscale for images), FAL_KEY from the environment, cost
checked against --max-usd and logged to ~/.contentkit/spend.jsonl. Paid calls only ever run with --upscale fal.
Then: crop around --focus, lanczos to the target size, light CAS sharpen, setsar=1.
"""
import json
import os
import shutil
import tempfile
import time
import urllib.request
from pathlib import Path

from PIL import Image, ImageFilter

from . import ff
from .formats import FORMATS
from .imagefx import cover

ASPECTS = {"9:16": "reel", "1:1": "square", "4:5": "portrait", "16:9": "landscape"}
MIN_FACTOR = 1.3
VIDEO_ENDPOINT, VIDEO_USD_PER_S = "fal-ai/bytedance-upscaler/upscale/video", 0.0072 * 4   # 4K may bill up to 4x list
IMAGE_ENDPOINT, IMAGE_USD = "fal-ai/recraft/upscale/crisp", 0.004
SPEND = Path.home() / ".contentkit" / "spend.jsonl"
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp"}


def target(spec):
    """'9:16' or a format name -> (w, h)."""
    f = FORMATS[ASPECTS.get(spec, spec)]
    return f["w"], f["h"]


def crop_factor(sw, sh, w, h):
    """How much the target-aspect crop of a sw x sh source must be enlarged to reach w x h."""
    cw = min(sw, sh * w / h)
    return w / cw


# --- fal (tiny client: queue API + CDN upload) ---------------------------------------------------------------------

def _req(url, data=None, method=None, headers=None, timeout=120):
    h = {"Authorization": f"Key {os.environ['FAL_KEY']}", **(headers or {})}
    if isinstance(data, (dict, list)):
        data, h["Content-Type"] = json.dumps(data).encode(), "application/json"
    with urllib.request.urlopen(urllib.request.Request(url, data, h, method=method), timeout=timeout) as r:
        body = r.read()
    return json.loads(body) if body[:1] in (b"{", b"[") else body


def _upload(path, ctype):
    ini = _req("https://rest.alpha.fal.ai/storage/upload/initiate?storage_type=fal-cdn-v3",
               {"content_type": ctype, "file_name": Path(path).name})
    req = urllib.request.Request(ini["upload_url"], Path(path).read_bytes(), {"Content-Type": ctype}, method="PUT")
    urllib.request.urlopen(req, timeout=600).read()
    return ini["file_url"]


def fal_run(endpoint, args, timeout_s=1800):
    """Submit to fal's queue, wait, return the result JSON."""
    job = _req(f"https://queue.fal.run/{endpoint}", args)
    t0 = time.time()
    while _req(job["status_url"])["status"] != "COMPLETED":
        if time.time() - t0 > timeout_s:
            raise SystemExit(f"fal {endpoint}: no result after {timeout_s}s (request {job.get('request_id')})")
        time.sleep(3)
    return _req(job["response_url"])


def _log_spend(endpoint, item, usd, **extra):
    SPEND.parent.mkdir(parents=True, exist_ok=True)
    with SPEND.open("a") as f:
        f.write(json.dumps({"ts": time.strftime("%Y-%m-%d %H:%M"), "endpoint": endpoint, "item": item,
                            "usd": round(usd, 4), **extra}) + "\n")


def _fal_upscale(src, dst, video, seconds, max_usd, log):
    if not os.environ.get("FAL_KEY"):
        raise SystemExit("--upscale fal needs FAL_KEY in the environment")
    est = VIDEO_USD_PER_S * seconds if video else IMAGE_USD
    if est > max_usd:
        raise SystemExit(f"fal upscale would cost ~${est:.2f}, over --max-usd {max_usd}: shorten the span or raise it")
    url = _upload(src, "video/mp4" if video else "image/png")
    log(f"  fal: {VIDEO_ENDPOINT if video else IMAGE_ENDPOINT} (~${est:.2f})")
    if video:
        res = fal_run(VIDEO_ENDPOINT, {"video_url": url, "target_resolution": "4k", "enhancement_preset": "general",
                                       "fidelity": "high", "enhancement_tier": "standard"})
        out_url = res["video"]["url"]
    else:
        out_url = fal_run(IMAGE_ENDPOINT, {"image_url": url})["image"]["url"]
    urllib.request.urlretrieve(out_url, dst)
    _log_spend(VIDEO_ENDPOINT if video else IMAGE_ENDPOINT, Path(src).name, est,
               seconds=round(seconds, 3) if video else None)
    return est


def _local_upscale(src, dst, video, work, log):
    """2x: realesrgan-ncnn-vulkan when installed, else lanczos."""
    rg = shutil.which("realesrgan-ncnn-vulkan")
    if not rg:
        log("  local upscaler: realesrgan-ncnn-vulkan not found, lanczos 2x (no detail added; --upscale fal for AI)")
        if video:
            ff.run(["-i", src, "-vf", "scale=iw*2:ih*2:flags=lanczos", "-c:v", "libx264", "-crf", 12, "-an", dst])
        else:
            im = Image.open(src)
            im.resize((im.width * 2, im.height * 2), Image.LANCZOS).save(dst)
        return "lanczos"
    import subprocess
    if not video:
        subprocess.run([rg, "-i", str(src), "-o", str(dst), "-s", "2"], check=True, capture_output=True)
        return "realesrgan"
    fin, fout = work / "in", work / "out"
    fin.mkdir()
    fout.mkdir()
    fps = next(s for s in ff.probe(src)["streams"] if s["codec_type"] == "video")["r_frame_rate"]
    ff.run(["-i", src, fin / "%06d.png"])
    subprocess.run([rg, "-i", str(fin), "-o", str(fout), "-s", "2"], check=True, capture_output=True)
    ff.run(["-framerate", fps, "-i", fout / "%06d.png", "-c:v", "libx264", "-crf", 12, "-pix_fmt", "yuv420p", dst])
    return "realesrgan"


def enhance(src, out, fmt="9:16", upscale="local", max_usd=1.0, start=0.0, duration=None, focus=(0.5, 0.5),
            sharpen=0.25, log=print):
    """Upscale-then-crop one shot (video span or image) to `fmt`. Returns a report dict."""
    src, out = Path(src), Path(out)
    w, h = target(fmt)
    image = src.suffix.lower() in IMAGE_EXT
    if image:
        sw, sh = Image.open(src).size
    else:
        v = next(s for s in ff.probe(src)["streams"] if s["codec_type"] == "video")
        sw, sh = int(v["width"]), int(v["height"])
    factor = crop_factor(sw, sh, w, h)
    rep = {"source": [sw, sh], "target": [w, h], "crop_factor": round(factor, 2), "upscaler": "none", "usd": 0.0}
    with tempfile.TemporaryDirectory(prefix="ck-enhance-", dir=os.environ.get("TMPDIR")) as tmp:
        work = Path(tmp)
        span = work / ("span.png" if image else "span.mp4")
        if image:
            Image.open(src).convert("RGB").save(span)
            secs = 0.0
        else:   # only the frames we need, square pixels, near-lossless
            ff.run(["-ss", f"{start:.3f}", "-i", src, *(["-t", f"{duration:.3f}"] if duration else []),
                    "-vf", "setsar=1", "-c:v", "libx264", "-crf", 10, "-pix_fmt", "yuv420p", "-c:a", "aac",
                    "-b:a", "256k", span])
            secs = ff.duration(span)
        big = span
        if factor > MIN_FACTOR and upscale != "off":
            big = work / ("up.png" if image else "up.mp4")
            if upscale == "fal":
                rep["usd"] = _fal_upscale(span, big, not image, secs, max_usd, log)
                rep["upscaler"] = "fal"
            else:
                rep["upscaler"] = _local_upscale(span, big, not image, work, log)
        out.parent.mkdir(parents=True, exist_ok=True)
        if image:
            img = cover(Image.open(big), w, h, focus)
            img.filter(ImageFilter.UnsharpMask(radius=1.2, percent=int(sharpen * 160), threshold=2)).save(out)
        else:
            has_a = ff.has_audio(span)
            ff.run(["-i", big, *(["-i", span] if big != span and has_a else []),
                    "-vf", f"scale={w}:{h}:force_original_aspect_ratio=increase:flags=lanczos,"
                           f"crop={w}:{h}:(iw-{w})*{focus[0]}:(ih-{h})*{focus[1]},cas={sharpen},setsar=1",
                    "-map", "0:v:0", *(["-map", f"{1 if big != span else 0}:a:0"] if has_a else []),
                    "-c:v", "libx264", "-crf", 16, "-preset", "slow", "-pix_fmt", "yuv420p", "-c:a", "copy",
                    "-movflags", "+faststart", "-shortest", out])
    log(f"  {src.name}: {sw}x{sh} -> {w}x{h}, crop x{factor:.2f}, upscaler {rep['upscaler']}"
        + (f", ${rep['usd']:.2f}" if rep["usd"] else "") + f" -> {out}")
    return rep
