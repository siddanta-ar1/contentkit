"""Icons from icons.pureadmin.io: a secondary icon search after Iconify (one API over ~15 open sets).

    search("truck")   -> [Asset(kind="icon", url=<absolute svg>, license=..., extra.icon_set/style/attribution)]

The API returns no per-icon licence, so SET_LICENCE maps each icon_set to its upstream licence (checked against
the sets' own LICENSE files, 2026-12-13). Sets missing from the table get licence "unknown": strict mode
(CONTENTKIT_LICENSE_MODE=strict) drops them; testing mode keeps them and records the gap in the sidecar.
CC BY sets always carry an attribution string (extra["attribution"]) and need a credit line.
"""
from .base import Asset, get_json, q, strict

SITE = "https://icons.pureadmin.io"

# icon_set -> (licence id, licence name, licence URL, author, attribution or "")
SET_LICENCE = {
    "fontawesome": ("by", "Font Awesome Free icons: CC BY 4.0", "https://fontawesome.com/license/free",
                    "Fonticons, Inc.", "Icons: Font Awesome Free by Fonticons, Inc. (CC BY 4.0, fontawesome.com/license/free)"),
    "solar": ("by", "CC BY 4.0", "https://creativecommons.org/licenses/by/4.0/", "480 Design",
              "Icons: Solar by 480 Design (CC BY 4.0)"),
    "bootstrap": ("mit", "MIT", "https://github.com/twbs/icons/blob/main/LICENSE", "The Bootstrap Authors", ""),
    "carbon": ("apache-2.0", "Apache-2.0", "https://github.com/carbon-design-system/carbon/blob/main/LICENSE", "IBM", ""),
    "fluentui": ("mit", "MIT", "https://github.com/microsoft/fluentui-system-icons/blob/main/LICENSE", "Microsoft", ""),
    "heroicons": ("mit", "MIT", "https://github.com/tailwindlabs/heroicons/blob/master/LICENSE", "Tailwind Labs", ""),
    "material": ("apache-2.0", "Apache-2.0", "https://github.com/google/material-design-icons/blob/master/LICENSE",
                 "Google", ""),
    "tabler": ("mit", "MIT", "https://github.com/tabler/tabler-icons/blob/master/LICENSE", "Paweł Kuna", ""),
    "lucide": ("mit", "ISC", "https://github.com/lucide-icons/lucide/blob/main/LICENSE", "Lucide Contributors", ""),
    "phosphor": ("mit", "MIT", "https://github.com/phosphor-icons/core/blob/main/LICENSE", "Phosphor Icons", ""),
    "mingcute": ("apache-2.0", "Apache-2.0", "https://github.com/Richard9394/MingCute/blob/main/LICENSE",
                 "MingCute Design", ""),
    # not listed on purpose: remix (Remix Icon moved from Apache-2.0 to its own "Remix Icon License" in v4.x)
}


def licence_of(icon_set):
    return SET_LICENCE.get(icon_set)


def _asset(r):
    s = r.get("icon_set", "")
    lic = SET_LICENCE.get(s)
    lid, lname, lurl, author, attribution = lic or ("unknown", "", "", "", "")
    url = r.get("svg_url", "")
    url = url if url.startswith("http") else SITE + url
    return Asset("pureadmin", "icon", url, title=f"{r.get('name', '')} ({s} {r.get('style', '')})".strip(),
                 author=author, license=lid, license_url=lurl, page=f"{SITE}/?q={r.get('name', '')}", ext="svg",
                 extra={"icon_set": s, "style": r.get("style"), "name": r.get("name"), "licence_name": lname,
                        "attribution": attribution, "colour_method": r.get("style_color_method"),
                        "licence_known": lic is not None, "pureadmin_id": r.get("id")})


def search(query, n=24, sets=None, style=None):
    """Icons for a query, known-licence sets first and no-credit licences before CC BY. In strict mode sets
    missing from SET_LICENCE are excluded; in testing mode they come last."""
    data = get_json(f"{SITE}/api/icons/search?{q({'q': query})}")
    out = []
    for r in data.get("results", []):
        if sets and r.get("icon_set") not in sets:
            continue
        if style and r.get("style") != style:
            continue
        if r.get("icon_set") not in SET_LICENCE and strict():
            continue
        out.append(_asset(r))
    out.sort(key=lambda a: (not a.extra["licence_known"], a.license == "by"))
    return out[:n]


def svg(asset, folder=None):
    """Download the icon's SVG (cached, licence sidecar written) and return (path, svg text)."""
    from .base import fetch
    path = fetch(asset, folder)
    return path, path.read_text()


def png(asset, size=512, color="#ffffff"):
    """Render a pureadmin icon to a PIL image in one colour (same rasteriser as Iconify icons)."""
    from ..svgraster import render
    return render(svg(asset)[1], size, color)
