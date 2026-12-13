"""Zenora UI (zenora-ui.vercel.app): 42 animated React/TSX components (galleries, hero, hover, transitions,
typography) served as source code by a public API, no key.

    components(category="Typography")   -> [{"slug", "name", "category", "description", "props"}]
    get("grid-infinite", "out/zenora")  -> folder with the .tsx files, props.json, <file>.license.json

No licence was found on the site or in the API (checked 2026-12-13): legally the code is all rights reserved
by default. Every saved file is recorded with licence "unknown" and client_ok false. In strict licence mode
(CONTENTKIT_LICENSE_MODE=strict) `get` also writes REFERENCE-ONLY.md: the code is saved for study, not for
shipping, and `sources.find` never offers it. Testing mode saves the same files and sidecars without the note.
"""
import json
import re
from pathlib import Path

from .base import Asset, SourceError, get_json, strict, write_sidecar

API = "https://zenora-ui.vercel.app/api/components"
SITE = "https://zenora-ui.vercel.app"
NOTICE = ("licence unknown: all rights reserved by default; do not ship in client work until the author "
          "grants a licence")
REFERENCE_ONLY = f"""# Reference only

Source: {{url}}

{NOTICE[0].upper() + NOTICE[1:]}.

Zenora UI publishes this code through a public API but states no licence (checked 2026-12-13). Read it,
learn from it, rebuild the idea in your own code; do not copy it into delivered work.
"""


def components(category=None):
    rows = get_json(API, ttl=7 * 86400).get("components", [])
    if category:
        rows = [r for r in rows if r.get("category", "").lower() == category.lower()]
    return rows


def categories():
    return sorted({r.get("category", "") for r in components()})


def get(slug, out_dir):
    """Save a component's files under out_dir/<slug>/ with licence sidecars. Returns the folder."""
    if not re.fullmatch(r"[a-z0-9-]+", slug or ""):
        raise SourceError(f"bad component slug {slug!r}")
    d = get_json(f"{API}/{slug}", ttl=7 * 86400)
    if d.get("error"):
        raise SourceError(f"zenora: {d['error']}")
    files = d.get("files") or [{"name": d.get("fileName") or f"{slug}.tsx", "code": d.get("code", "")}]
    folder = Path(out_dir) / slug
    folder.mkdir(parents=True, exist_ok=True)
    url = f"{API}/{slug}"
    for f in files:
        name = Path(f.get("name") or f"{slug}.tsx").name
        path = folder / name
        path.write_text(f.get("code", ""))
        a = Asset("zenora", "code", url, title=f"{d.get('name', slug)} ({name})", author="Zenora UI",
                  license="unknown", page=SITE, ext=path.suffix.lstrip("."),
                  extra={"slug": slug, "category": d.get("category"), "dependencies": d.get("dependencies", []),
                         "assets": d.get("assets", []), "licence_note": NOTICE, "entry": bool(f.get("isEntry"))})
        a.path = str(path)
        write_sidecar(path, a, reference_only=strict())
    (folder / "props.json").write_text(json.dumps({"name": d.get("name"), "category": d.get("category"),
                                                   "description": d.get("description"), "props": d.get("props", []),
                                                   "dependencies": d.get("dependencies", []),
                                                   "assets": d.get("assets", [])}, indent=2))
    if strict():
        (folder / "REFERENCE-ONLY.md").write_text(REFERENCE_ONLY.format(url=url))
    return folder
