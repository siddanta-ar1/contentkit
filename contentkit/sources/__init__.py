"""Free media, icons, emoji, fonts, memes and data from open APIs, each with its licence on record.

    from contentkit import sources
    hits = sources.find("image", "momo dumplings", use="client")      # tries the image providers in order
    path = sources.get(hits[0])                                      # downloads + writes the licence sidecar
    sources.credits_for([path])                                      # credit lines a post needs

The catalog of everything researched (built, needs a key, manual, excluded) is in catalog.py and docs/sources.md.
"""
from . import catalog
from .base import Asset, SourceError, allowed, credits_for, fetch, key, license_mode, license_of, strict

# providers tried in order for each kind; keyed providers are skipped when their key is missing
ORDER = {
    "image": ["pexels", "pixabay", "unsplash", "openverse", "wikimedia"],
    "video": ["pexels", "pixabay"],
    "audio": ["openverse", "jamendo"],
    "sfx": ["openverse"],
    "art": ["cleveland", "met"],
    "space": ["nasa"],
    "meme": ["memegen", "imgflip"],
    "gif": ["giphy"],
    "logo": ["svgl"],          # brand marks: listed always, flagged trademark (see svgl.py)
    "icon": ["pureadmin"],     # Iconify has its own path (icons.py / `contentkit icon`)
}
KEYS = {"pexels": "PEXELS_API_KEY", "pixabay": "PIXABAY_API_KEY", "unsplash": "UNSPLASH_ACCESS_KEY",
        "giphy": "GIPHY_API_KEY", "jamendo": "JAMENDO_CLIENT_ID"}


def available(provider):
    return provider not in KEYS or bool(key(KEYS[provider]))


def find(kind, query, n=10, use="client", source=None, **kw):
    """Search one source, or the first available sources for `kind`, keeping only what `use` allows."""
    from .providers import PROVIDERS
    names = [source] if source else ORDER.get(kind, [])
    if not names:
        raise SourceError(f"unknown kind '{kind}': {', '.join(ORDER)}")
    out, errors = [], []
    for name in names:
        if not source and not available(name):
            continue
        fn = PROVIDERS[name]
        args = {"n": n, **kw}
        if name in ("openverse", "pexels", "pixabay"):
            args["kind"] = "audio" if kind in ("audio", "sfx") else kind if kind in ("image", "video") else "image"
        if name in ("openverse", "jamendo"):
            args["use"] = use
        if name == "openverse" and kind == "sfx":
            args.setdefault("license", "cc0")
        try:
            # logos are always listed (flagged trademark); get() decides whether they may be downloaded
            hits = [a for a in fn(query, **args) if a.url and (a.trademark or a.ok(use))]
        except SourceError as e:
            errors.append(str(e))
            continue
        out += hits
        if len(out) >= n:
            break
    if not out and errors:
        raise SourceError("; ".join(errors))
    missing = [KEYS[p] for p in names if not available(p)]
    if not out and len(missing) == len(names):   # every provider skipped: say why instead of returning nothing
        raise SourceError(f"no {kind} provider is set up: put {' or '.join(missing)} in ~/.contentkit/keys.env")
    return out[:n]


def get(asset, folder=None, nominative=False):
    """Download an asset with its licence sidecar. Trademarks (svgl logos) need nominative=True in strict mode:
    the piece genuinely refers to that company ("available on Google Play"); the choice is recorded."""
    if asset.trademark:
        if strict() and not nominative:
            raise SourceError(f"{asset.title} is a trademark: in strict licence mode a logo is only for nominative "
                              f"use (the video refers to that company); pass --nominative / nominative=True")
        asset.extra["nominative_use"] = bool(nominative)
    path = fetch(asset, folder)
    if asset.source == "unsplash":
        from .providers import unsplash_used
        try:
            unsplash_used(asset)
        except SourceError:
            pass
    return path
