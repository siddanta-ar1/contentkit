"""Icons from Iconify (200,000+ icons in 150+ open sets), rendered to PNG in any colour.

Each set has its own licence (Iconify's /collections lists it). For client work only sets whose licence is
open for commercial use pass: MIT, Apache, ISC, OFL, CC0, CC BY (credited), CC BY-SA (credited). Multi-colour
sets (emoji, logos) are skipped here: use emoji.py for emoji.
"""
import re
from pathlib import Path

from PIL import Image

from .base import CACHE, SourceError, get_bytes, get_json, norm_license, q, strict

API = "https://api.iconify.design"
CLIENT_SETS = {"mdi", "tabler", "lucide", "ph", "carbon", "iconoir", "mingcute", "solar", "ri", "material-symbols",
               "heroicons", "bi", "akar-icons", "majesticons", "uil", "mage", "hugeicons"}


def collections():
    return get_json(f"{API}/collections", ttl=7 * 86400)


def license_of(prefix):
    info = collections().get(prefix) or {}
    lic = info.get("license") or {}
    spdx = (lic.get("spdx") or lic.get("title") or "").lower()
    if spdx in ("mit", "isc", "apache-2.0", "ofl-1.1", "cc0-1.0") or spdx.startswith(("mit", "apache")):
        return ("cc0" if "cc0" in spdx else "mit" if spdx in ("mit", "isc") else norm_license(spdx)), info
    return norm_license(spdx), info


def search(query, n=24, prefixes=None, use="client"):
    """Icon names ('mdi:truck-fast') matching a query, monochrome client-safe sets first."""
    params = {"query": query, "limit": max(32, n * 3)}
    if prefixes:
        params["prefixes"] = ",".join(prefixes)
    names = get_json(f"{API}/search?{q(params)}").get("icons", [])
    good = []
    for name in names:
        prefix = name.split(":")[0]
        lic, info = license_of(prefix)
        if info.get("palette"):                     # multi-colour set
            continue
        if use == "client" and strict() and lic not in ("cc0", "mit", "apache-2.0", "ofl", "by", "by-sa"):
            continue
        good.append(((prefix not in CLIENT_SETS, lic in ("by", "by-sa")), name, lic))
    good.sort(key=lambda t: t[0])   # known sets first, then licences that need no credit
    return [(name, lic) for _, name, lic in good[:n]]


def svg(name):
    """Iconify icon SVG by name ('mdi:truck'), or the text of a local .svg file (e.g. a pureadmin download)."""
    if str(name).lower().endswith(".svg") and Path(name).is_file():
        return Path(name).read_text()
    prefix, _, icon = name.partition(":")
    if not prefix or not icon or not re.fullmatch(r"[a-z0-9-]+", prefix + icon):
        raise SourceError(f"icon name should look like 'mdi:truck-fast', got {name!r}")
    f = CACHE / "iconify" / prefix / f"{icon}.svg"
    if not f.exists():
        data = get_bytes(f"{API}/{prefix}/{icon}.svg")
        if b"<svg" not in data[:200]:
            raise SourceError(f"no icon {name}")
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(data)
    return f.read_text()


def png(name, size=512, color="#ffffff") -> Image.Image:
    from ..svgraster import render
    return render(svg(name), size, color)
