"""Brand logos (SVG) from svgl.app: ~700 company and product marks, no key.

    search("google play")                -> [Asset(kind="logo", license="trademark", extra.trademark=True)]
    mentions("download on Google Play")  -> ["Google Play"]  (curated consumer brands named in a script)

Logos are trademarks of their owners, not open artwork. Every Asset is recorded with licence "trademark"
and `extra["trademark"] = True`, so `Asset.ok("client", mode="strict")` is False. In strict licence mode
(CONTENTKIT_LICENSE_MODE=strict) a logo may only be downloaded for nominative use (the video genuinely
refers to that company: "available on Google Play", "we accept Visa"): `sources.get(asset, nominative=True)`
or `contentkit find logo <name> --get 0 --nominative`. In testing mode nothing is refused; the sidecar
still records the trademark and whether the use was declared nominative.
"""
import re

from .base import Asset, SourceError, get_json, q

API = "https://api.svgl.app"

# consumer brands a reel or poster script may name -> the svgl title (aliases included)
KNOWN = {
    "google play": "Google Play", "play store": "Google Play", "app store": "App Store",
    "paypal": "PayPal", "stripe": "Stripe", "shopify": "Shopify", "amazon": "Amazon Web Services",
    "facebook": "Facebook", "instagram": "Instagram", "tiktok": "TikTok", "youtube": "YouTube",
    "whatsapp": "WhatsApp", "messenger": "Messenger", "telegram": "Telegram", "discord": "Discord",
    "linkedin": "LinkedIn", "snapchat": "Snapchat", "pinterest": "Pinterest", "twitter": "X (formerly Twitter)",
    "spotify": "Spotify", "netflix": "Netflix", "uber": "Uber", "airbnb": "Airbnb", "gmail": "Gmail",
    "google maps": "Google Maps", "canva": "Canva", "google": "Google", "microsoft": "Microsoft",
    "twitch": "Twitch",
}


def _url(v, prefer="light"):
    if isinstance(v, dict):
        return v.get(prefer) or v.get("light") or v.get("dark") or ""
    return v or ""


def _asset(item):
    title = item.get("title", "")
    cats = item.get("category") or []
    cats = [cats] if isinstance(cats, str) else list(cats)
    route, wordmark = item.get("route"), item.get("wordmark")
    return Asset("svgl", "logo", _url(route), title=title, author=title, license="trademark",
                 license_url=item.get("brandUrl") or "", page=item.get("url") or "", ext="svg",
                 extra={"trademark": True, "license_text": f"trademark (svgl.app, logo belongs to {title})",
                        "category": cats, "route_dark": _url(route, "dark"),
                        "wordmark_light": _url(wordmark), "wordmark_dark": _url(wordmark, "dark"),
                        "brand_guidelines": item.get("brandUrl") or "", "svgl_id": item.get("id")})


def search(query, n=10, **kw):
    """Logos whose title contains every word of `query` (so a generic query like 'coffee' returns nothing
    unless a brand is called that). Exact title matches first."""
    query = (query or "").strip()
    if not query:
        return []
    try:
        data = get_json(f"{API}/?{q({'search': query})}")
    except SourceError as e:
        if "404" in str(e):
            return []
        raise
    if not isinstance(data, list):
        return []
    words = query.lower().split()
    hits = [i for i in data if all(w in i.get("title", "").lower() for w in words)]
    hits.sort(key=lambda i: (i.get("title", "").lower() != query.lower(), len(i.get("title", ""))))
    return [_asset(i) for i in hits[:n]]


def categories():
    return get_json(f"{API}/categories", ttl=7 * 86400)


def mentions(text):
    """Known brands named in `text` (svgl titles, in order of first mention, no duplicates)."""
    low = f" {(text or '').lower()} "
    found = []
    for alias, title in KNOWN.items():
        m = re.search(rf"(?<![a-z0-9]){re.escape(alias)}(?![a-z0-9])", low)
        if m:
            found.append((m.start(), title))
    out = []
    for _, title in sorted(found):
        # "google" inside "google play" / "google maps" is the same mention
        if title == "Google" and any(t.startswith("Google ") for _, t in found):
            continue
        if title not in out:
            out.append(title)
    return out


def logo(name):
    """The best svgl Asset for a brand name, or None."""
    hits = search(KNOWN.get(name.lower(), name), 1)
    return hits[0] if hits else None
