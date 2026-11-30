"""Download 360° panoramas from 360cities.net as one equirectangular (2:1) JPG.

360cities serves each panorama through krpano as six cube faces, each cut into 512px
tiles at several zoom levels. We read the pano's XML (https://www.360cities.net/
embed_iframe/<slug>.xml; the HTML page itself sits behind a bot check), fetch the tiles
of one level in parallel, stitch each face, and project the cube to an equirectangular
image that 360 players, `ffmpeg -vf v360` and pan-across-the-scene edits all accept.

Tiles are cached in ~/.contentkit/downloads/pano_tiles/<slug>/<face size>/, so a run that
lost a few tiles picks up where it stopped. Logic follows github.com/9021007/360cities-get.
"""
import io
import math
import re
import time
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlparse

import numpy as np
from PIL import Image

HOST = re.compile(r"(^|\.)360cities\.net$", re.I)
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130 Safari/537.36"
FACES = ("front", "right", "back", "left", "up", "down")


def is_pano_url(url):
    return bool(url) and bool(HOST.search(urlparse(url).hostname or ""))


def slug_of(url):
    """https://www.360cities.net/[de/]image/<slug>[?…] or …/embed_iframe/<slug>[.xml] -> slug."""
    m = re.search(r"/(?:image|embed_iframe)/([^/?#]+)", urlparse(url).path)
    if not m:
        raise SystemExit(f"{url}: not a 360cities panorama link (expected …/image/<name>)")
    return re.sub(r"\.xml$", "", m.group(1))


def _get(url, tries=4):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Referer": "https://www.360cities.net/"})
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.read()
        except Exception as e:   # noqa: BLE001 - network errors of every kind get retried
            if getattr(e, "code", None) == 404 or i == tries - 1:
                raise
            time.sleep(1.5 * (i + 1))


def levels(slug):
    """[(face_px, {face: url_pattern}), …] smallest first, plus the tile size."""
    try:
        xml = _get(f"https://www.360cities.net/embed_iframe/{slug}.xml")
    except Exception as e:   # noqa: BLE001
        raise SystemExit(f"360cities: no panorama called {slug!r} ({e})")
    image = ET.fromstring(xml).find(".//image")
    if image is None:
        raise SystemExit(f"360cities: {slug!r} has no panorama image (removed, or video-only?)")
    kind = (image.get("type") or "").strip().lower()
    if kind != "cube":
        raise SystemExit(f"360cities: {slug!r} is a {kind!r} panorama; only cube panoramas are supported")
    out = []
    for lv in image.findall("level"):
        urls = {f: lv.find(f).get("url") for f in FACES if lv.find(f) is not None}
        if len(urls) == 6:
            out.append((int(lv.get("tiledimagewidth")), urls))
    if not out:
        raise SystemExit(f"360cities: {slug!r} lists no downloadable levels")
    return sorted(out, key=lambda x: x[0]), int(image.get("tilesize", 512)), int(image.get("baseindex", 0))


def _face(pattern, face_px, tile, base, cache, pool):
    n = math.ceil(face_px / tile)
    jobs = {}
    for r in range(n):
        for c in range(n):
            f = cache / f"{r}_{c}.jpg"
            if not f.exists():
                url = pattern.replace("%r", str(r + base)).replace("%c", str(c + base))
                url = url.replace("%0v", f"{r + base:02d}").replace("%0h", f"{c + base:02d}")
                jobs[f] = pool.submit(_get, url)
    for f, job in jobs.items():
        f.write_bytes(job.result())   # raises -> the run stops; cached tiles are reused next time
    img = Image.new("RGB", (face_px, face_px))
    for r in range(n):
        for c in range(n):
            img.paste(Image.open(io.BytesIO((cache / f"{r}_{c}.jpg").read_bytes())).convert("RGB"),
                      (c * tile, r * tile))
    return np.asarray(img)


def cube_to_equirect(faces, width):
    """faces: {name: HxWx3 array} in krpano orientation (front = yaw 0, right = yaw 90,
    up/down with front toward the bottom/top edge). Returns a width x width/2 RGB image
    whose centre column looks at the front face."""
    height = width // 2
    size = faces["front"].shape[0]
    cube = np.stack([faces[f] for f in FACES])          # 6 x S x S x 3
    out = np.empty((height, width, 3), np.uint8)
    lon = (np.arange(width) + 0.5) / width * 2 * np.pi - np.pi
    sin_lon, cos_lon = np.sin(lon), np.cos(lon)
    for y0 in range(0, height, 256):                    # strips keep memory flat on 10k+ images
        lat = np.pi / 2 - (np.arange(y0, min(y0 + 256, height)) + 0.5) / height * np.pi
        cl, sl = np.cos(lat)[:, None], np.sin(lat)[:, None]
        x, y, z = cl * sin_lon, np.broadcast_to(sl, (len(lat), width)), cl * cos_lon
        ax, ay, az = np.abs(x), np.abs(y), np.abs(z)
        face = np.select([(az >= ax) & (az >= ay) & (z > 0), (ax >= ay) & (ax >= az) & (x > 0),
                          (az >= ax) & (az >= ay), (ax >= ay) & (ax >= az), y > 0], [0, 1, 2, 3, 4], 5)
        m = np.choose(face, [az, ax, az, ax, ay, ay])
        u = np.choose(face, [x, -z, -x, z, x, x]) / m   # -1 .. 1, left -> right on the face
        v = np.choose(face, [-y, -y, -y, -y, z, -z]) / m  # -1 .. 1, top -> bottom
        px = np.clip((u + 1) / 2 * size - 0.5, 0, size - 1)
        py = np.clip((v + 1) / 2 * size - 0.5, 0, size - 1)
        x0, y0i = np.floor(px).astype(np.int32), np.floor(py).astype(np.int32)
        x1, y1 = np.minimum(x0 + 1, size - 1), np.minimum(y0i + 1, size - 1)
        fx, fy = (px - x0)[..., None], (py - y0i)[..., None]
        top = cube[face, y0i, x0] * (1 - fx) + cube[face, y0i, x1] * fx
        bot = cube[face, y1, x0] * (1 - fx) + cube[face, y1, x1] * fx
        out[y0:y0 + len(lat)] = np.round(top * (1 - fy) + bot * fy).astype(np.uint8)
    return Image.fromarray(out)


def download(url, out_dir, width=None, faces=False, threads=8, log=print):
    """Save <out_dir>/360cities_<slug>.jpg (equirectangular). width caps the output width
    (default: full detail, about pi x the largest cube face). faces=True also keeps the six
    stitched cube faces next to it. Returns (path, info)."""
    slug = slug_of(url)
    lvls, tile, base = levels(slug)
    face_px, patterns = lvls[-1]
    if width:   # smallest level that still has enough detail for the requested width
        face_px, patterns = next((lv for lv in lvls if lv[0] * math.pi >= width), lvls[-1])
    out_w = int(min(width or 1e9, round(face_px * math.pi))) // 2 * 2   # never upscale past native detail
    from .fetch import ASSETS
    cache = ASSETS / "pano_tiles" / slug / str(face_px)
    n = math.ceil(face_px / tile)
    log(f"360cities {slug}: {face_px}px cube faces, {6 * n * n} tiles -> {out_w}x{out_w // 2} equirectangular")
    stitched = {}
    with ThreadPoolExecutor(threads) as pool:
        for f in FACES:
            (cache / f).mkdir(parents=True, exist_ok=True)
            stitched[f] = _face(patterns[f], face_px, tile, base, cache / f, pool)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"360cities_{slug}.jpg"
    img = cube_to_equirect(stitched, out_w)
    # tagged as a 360 photo (Google photo sphere XMP) so viewers and uploaders treat it as one
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=92, subsampling=0)
    path.write_bytes(_with_xmp(buf.getvalue(), _photosphere_xmp(out_w, out_w // 2)))
    if faces:
        for f, a in stitched.items():
            Image.fromarray(a).save(out_dir / f"360cities_{slug}_{f}.jpg", quality=92)
    return path, {"slug": slug, "face_px": face_px, "width": out_w, "height": out_w // 2,
                  "title": slug.replace("-", " ").title(), "page": f"https://www.360cities.net/image/{slug}"}


def _photosphere_xmp(w, h):
    xmp = (f'<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
           f'<rdf:Description rdf:about="" xmlns:GPano="http://ns.google.com/photos/1.0/panorama/" '
           f'GPano:ProjectionType="equirectangular" GPano:UsePanoramaViewer="True" '
           f'GPano:FullPanoWidthPixels="{w}" GPano:FullPanoHeightPixels="{h}" '
           f'GPano:CroppedAreaImageWidthPixels="{w}" GPano:CroppedAreaImageHeightPixels="{h}" '
           f'GPano:CroppedAreaLeftPixels="0" GPano:CroppedAreaTopPixels="0"/></rdf:RDF></x:xmpmeta>')
    return xmp.encode()


def _with_xmp(jpeg, xmp):
    """Insert an XMP APP1 segment right after SOI (works on any Pillow version)."""
    payload = b"http://ns.adobe.com/xap/1.0/\x00" + xmp
    return jpeg[:2] + b"\xff\xe1" + (len(payload) + 2).to_bytes(2, "big") + payload + jpeg[2:]
