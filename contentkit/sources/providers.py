"""API clients for free media. Each `search_*` returns a list of Asset (not yet downloaded).

No key needed: openverse (images, audio), wikimedia, met, artic, cleveland, nasa, memegen, imgflip,
               iconify (icons.py), fontsource (fonts.py), emoji sets (emoji.py), datamuse, nager, dicebear
Free key:      pexels, pixabay, unsplash, giphy, jamendo, calendarific, freesound (sfx.py)
"""
import html
import re

from .base import Asset, SourceError, get_bytes, get_json, need_key, norm_license, q, strict


def _strip(s):
    return html.unescape(re.sub(r"<[^>]+>", "", str(s or ""))).strip()


# --- Openverse (CC images and audio, WordPress) ---------------------------------------------------

def openverse(query, kind="image", n=20, use="client", **kw):
    """CC / public-domain images and audio from Flickr, Wikimedia, museums, Freesound, Jamendo ...
    `use=client` asks Openverse for commercial-and-modifiable licences only."""
    params = {"q": query, "page_size": min(n, 20), "mature": "false"}
    if use == "client" and strict():
        params["license_type"] = "commercial,modification"
    if kw.get("license"):
        params["license"] = kw["license"]                 # e.g. cc0
    if kind == "image" and kw.get("aspect"):
        params["aspect_ratio"] = kw["aspect"]             # tall | wide | square
    if kind == "audio" and kw.get("max_seconds"):
        params["length"] = "shortest" if kw["max_seconds"] <= 30 else "short"
    ep = "audio" if kind == "audio" else "images"
    data = get_json(f"https://api.openverse.org/v1/{ep}/?{q(params)}")
    out = []
    for r in data.get("results", []):
        lic = norm_license(r.get("license"))
        if lic == "pdm" or r.get("license") == "pdm":
            lic = "pdm"
        out.append(Asset("openverse", "audio" if kind == "audio" else "image", r["url"], title=r.get("title") or "",
                         author=r.get("creator") or "", license=lic, license_url=r.get("license_url") or "",
                         page=r.get("foreign_landing_url") or "", width=r.get("width") or 0,
                         height=r.get("height") or 0, duration=(r.get("duration") or 0) / 1000,
                         ext=(r.get("filetype") or "").lower(), thumb=r.get("thumbnail") or "",
                         extra={"provider": r.get("provider"), "id": r.get("id")}))
    if kind == "audio" and kw.get("max_seconds"):
        out = [a for a in out if 0 < a.duration <= kw["max_seconds"]]
    return out


# --- Wikimedia Commons ------------------------------------------------------------------------------

def wikimedia(query, n=20, **kw):
    params = {"action": "query", "format": "json", "generator": "search", "gsrnamespace": 6,
              "gsrsearch": f"{query} filetype:bitmap", "gsrlimit": min(n, 50), "prop": "imageinfo",
              "iiprop": "url|extmetadata|size|mime", "iiurlwidth": 2000}
    data = get_json(f"https://commons.wikimedia.org/w/api.php?{q(params)}")
    out = []
    for p in (data.get("query", {}).get("pages") or {}).values():
        ii = (p.get("imageinfo") or [{}])[0]
        md = ii.get("extmetadata", {})
        lic = norm_license(md.get("LicenseShortName", {}).get("value", ""))
        out.append(Asset("wikimedia", "image", ii.get("thumburl") or ii.get("url", ""),
                         title=p.get("title", "").removeprefix("File:").rsplit(".", 1)[0],
                         author=_strip(md.get("Artist", {}).get("value")), license=lic,
                         license_url=md.get("LicenseUrl", {}).get("value", ""),
                         page=ii.get("descriptionurl", ""), width=ii.get("thumbwidth") or ii.get("width", 0),
                         height=ii.get("thumbheight") or ii.get("height", 0)))
    return out


# --- museums: Met, Art Institute of Chicago, Cleveland, NASA ----------------------------------------

def met(query, n=12, **kw):
    # v1/search was retired on 2026-10-01; v1.1 is paged with offset/limit
    ids = (get_json(f"https://collectionapi.metmuseum.org/public/collection/v1.1/search?"
                    f"{q({'hasImages': 'true', 'q': query, 'limit': n * 3, 'offset': 0})}").get("objectIDs") or [])[: n * 3]
    out = []
    for i in ids:
        o = get_json(f"https://collectionapi.metmuseum.org/public/collection/v1/objects/{i}", ttl=30 * 86400)
        if o.get("isPublicDomain") and o.get("primaryImage"):
            out.append(Asset("met", "art", o["primaryImage"], title=o.get("title", ""),
                             author=o.get("artistDisplayName", ""), license="cc0",
                             license_url="https://www.metmuseum.org/policies/image-resources",
                             page=o.get("objectURL", "")))
        if len(out) >= n:
            break
    return out


def artic(query, n=20, **kw):
    params = {"q": query, "limit": min(n, 50), "fields": "id,title,image_id,artist_title,is_public_domain",
              "query[term][is_public_domain]": "true"}
    data = get_json(f"https://api.artic.edu/api/v1/artworks/search?{q(params)}")
    base = (data.get("config") or {}).get("iiif_url", "https://www.artic.edu/iiif/2")
    return [Asset("artic", "art", f"{base}/{r['image_id']}/full/1686,/0/default.jpg", title=r.get("title", ""),
                  author=r.get("artist_title") or "", license="cc0", ext="jpg",
                  license_url="https://www.artic.edu/open-access/open-access-images",
                  page=f"https://www.artic.edu/artworks/{r['id']}")
            for r in data.get("data", []) if r.get("image_id") and r.get("is_public_domain")]


def cleveland(query, n=20, **kw):
    data = get_json(f"https://openaccess-api.clevelandart.org/api/artworks/?"
                    f"{q({'q': query, 'cc0': 1, 'has_image': 1, 'limit': min(n, 50)})}")
    out = []
    for r in data.get("data", []):
        img = ((r.get("images") or {}).get("web") or {}).get("url")
        if img:
            out.append(Asset("cleveland", "art", img, title=r.get("title", ""),
                             author=", ".join(c.get("description", "") for c in r.get("creators") or []),
                             license="cc0", license_url="https://www.clevelandart.org/open-access",
                             page=r.get("url", "")))
    return out


def nasa(query, n=20, **kw):
    data = get_json(f"https://images-api.nasa.gov/search?{q({'q': query, 'media_type': 'image'})}")
    out = []
    for it in data.get("collection", {}).get("items", [])[:n]:
        d = (it.get("data") or [{}])[0]
        thumb = (it.get("links") or [{}])[0].get("href", "")
        url = re.sub(r"~(thumb|small|medium)\.", "~large.", thumb)
        out.append(Asset("nasa", "image", url, title=d.get("title", ""), author=d.get("center", "NASA"),
                         license="pdm", license_url="https://www.nasa.gov/nasa-brand-center/images-and-media/",
                         page=f"https://images.nasa.gov/details/{d.get('nasa_id', '')}", thumb=thumb,
                         extra={"note": "no NASA endorsement or logos; check for third-party credits"}))
    return out


# --- memes ------------------------------------------------------------------------------------------

def _memegen_text(t):
    t = str(t or "_")
    for a, b in (("_", "__"), ("-", "--"), (" ", "_"), ("?", "~q"), ("&", "~a"), ("%", "~p"), ("#", "~h"),
                 ("/", "~s"), ("\\", "~b"), ("<", "~l"), (">", "~g"), ('"', "''"), ("\n", "~n")):
        t = t.replace(a, b)
    return t or "_"


def memegen_templates(query="", n=50, **kw):
    """Meme templates (memegen.link, MIT service). The template pictures are frames from films, TV and the
    web: commentary/meme use only (licence 'template'), never client ads."""
    data = get_json("https://api.memegen.link/templates/", ttl=7 * 86400)
    ql = query.lower()
    hits = [t for t in data if not ql or ql in t["id"] or ql in t["name"].lower()
            or any(ql in k.lower() for k in t.get("keywords", []))]
    return [Asset("memegen", "meme", t["blank"], title=t["name"], license="template", page=t.get("source") or "",
                  extra={"id": t["id"], "lines": t.get("lines", 2), "example": t.get("example", {}).get("url", "")})
            for t in hits[:n]]


def memegen_render(template_id, lines, ext="png", **style):
    """A finished meme picture from memegen.link: lines = ["top", "bottom"]."""
    path = "/".join(_memegen_text(t) for t in lines)
    url = f"https://api.memegen.link/images/{template_id}/{path}.{ext}"
    if style:
        url += "?" + q(style)
    return Asset("memegen", "meme", url, title=f"{template_id} {' / '.join(lines)}"[:80], license="template",
                 page=f"https://memegen.link/", ext=ext)


def imgflip(query="", n=100, **kw):
    """The 100 most-used meme templates on Imgflip (template frames: meme use only)."""
    data = get_json("https://api.imgflip.com/get_memes", ttl=7 * 86400)
    ql = query.lower()
    return [Asset("imgflip", "meme", m["url"], title=m["name"], license="template", width=m["width"],
                  height=m["height"], extra={"boxes": m.get("box_count", 2), "id": m["id"]})
            for m in data.get("data", {}).get("memes", []) if not ql or ql in m["name"].lower()][:n]


# --- words, dates, avatars --------------------------------------------------------------------------

def datamuse(word, rel="ml", n=20):
    """Words for hooks and captions: ml = means like, rhy = rhymes, trg = triggered by, jjb = adjectives for."""
    key_ = {"ml": "ml", "rhy": "rel_rhy", "trg": "rel_trg", "jjb": "rel_jjb", "syn": "rel_syn", "sl": "sl"}[rel]
    return [w["word"] for w in get_json(f"https://api.datamuse.com/words?{q({key_: word, 'max': n})}")]


def holidays(country="NP", year=2026):
    """Public holidays: Nager.Date (no key) first, Calendarific (CALENDARIFIC_API_KEY, has Nepal) second."""
    try:   # Nager answers 204 (empty) for countries it does not cover, Nepal among them (checked 2026-12)
        data = get_json(f"https://date.nager.at/api/v3/PublicHolidays/{year}/{country}", ttl=30 * 86400)
        if data:
            return [{"date": d["date"], "name": d["name"], "local": d.get("localName", "")} for d in data]
    except (SourceError, ValueError):
        pass
    k = need_key("CALENDARIFIC_API_KEY", "https://calendarific.com/signup")
    data = get_json(f"https://calendarific.com/api/v2/holidays?{q({'api_key': k, 'country': country, 'year': year})}",
                    ttl=30 * 86400)
    return [{"date": h["date"]["iso"][:10], "name": h["name"], "local": "", "type": ", ".join(h.get("type", []))}
            for h in data.get("response", {}).get("holidays", [])]


DICEBEAR_STYLES = {"notionists": "cc0", "lorelei": "cc0", "open-peeps": "cc0", "thumbs": "cc0", "shapes": "cc0",
                   "adventurer": "by", "avataaars": "mit-like", "fun-emoji": "by", "bottts": "by", "personas": "by"}


def dicebear(seed, style="notionists", size=512):
    lic = DICEBEAR_STYLES.get(style, "unknown")
    return Asset("dicebear", "avatar", f"https://api.dicebear.com/9.x/{style}/png?{q({'seed': seed, 'size': size})}",
                 title=f"{style} {seed}", license="cc0" if lic == "cc0" else norm_license(lic),
                 page=f"https://www.dicebear.com/styles/{style}/", ext="png")


# --- stock with a free key: Pexels, Pixabay, Unsplash ---------------------------------------------------

def pexels(query, kind="image", n=15, orientation="portrait", **kw):
    k = need_key("PEXELS_API_KEY", "https://www.pexels.com/api/new/")
    h = {"Authorization": k}
    if kind == "video":
        data = get_json(f"https://api.pexels.com/v1/videos/search?"
                        f"{q({'query': query, 'per_page': min(n, 80), 'orientation': orientation})}", h)
        out = []
        for v in data.get("videos", []):
            files = sorted([f for f in v.get("video_files", []) if f.get("file_type") == "video/mp4" and f.get("width")],
                           key=lambda f: abs(min(f["width"], f["height"]) - 1080))
            if files:
                f = files[0]
                out.append(Asset("pexels", "video", f["link"], title=f"pexels {v['id']}",
                                 author=(v.get("user") or {}).get("name", ""), license="pexels",
                                 license_url="https://www.pexels.com/license/", page=v.get("url", ""),
                                 width=f["width"], height=f["height"], duration=v.get("duration", 0), ext="mp4",
                                 thumb=v.get("image", "")))
        return out
    data = get_json(f"https://api.pexels.com/v1/search?"
                    f"{q({'query': query, 'per_page': min(n, 80), 'orientation': orientation})}", h)
    return [Asset("pexels", "image", p["src"]["original"] + "?auto=compress&cs=tinysrgb&w=2160", title=p.get("alt") or "",
                  author=p.get("photographer", ""), license="pexels", license_url="https://www.pexels.com/license/",
                  page=p.get("url", ""), width=p["width"], height=p["height"], ext="jpeg", thumb=p["src"]["medium"])
            for p in data.get("photos", [])]


def pixabay(query, kind="image", n=20, orientation="vertical", **kw):
    k = need_key("PIXABAY_API_KEY", "https://pixabay.com/api/docs/")
    if kind == "video":
        data = get_json(f"https://pixabay.com/api/videos/?{q({'key': k, 'q': query, 'per_page': max(3, min(n, 200)), 'safesearch': 'true'})}")
        out = []
        for v in data.get("hits", []):
            f = v["videos"].get("large") or v["videos"].get("medium")
            if f and f.get("url"):
                out.append(Asset("pixabay", "video", f["url"], title=v.get("tags", ""), author=v.get("user", ""),
                                 license="pixabay", license_url="https://pixabay.com/service/license-summary/",
                                 page=v.get("pageURL", ""), width=f["width"], height=f["height"],
                                 duration=v.get("duration", 0), ext="mp4"))
        return out
    data = get_json(f"https://pixabay.com/api/?{q({'key': k, 'q': query, 'image_type': kw.get('image_type', 'photo'), 'orientation': orientation, 'per_page': max(3, min(n, 200)), 'safesearch': 'true'})}")
    return [Asset("pixabay", "image", h.get("largeImageURL", ""), title=h.get("tags", ""), author=h.get("user", ""),
                  license="pixabay", license_url="https://pixabay.com/service/license-summary/",
                  page=h.get("pageURL", ""), width=h.get("imageWidth", 0), height=h.get("imageHeight", 0),
                  thumb=h.get("previewURL", ""))
            for h in data.get("hits", []) if h.get("largeImageURL")]


def unsplash(query, n=20, orientation="portrait", **kw):
    k = need_key("UNSPLASH_ACCESS_KEY", "https://unsplash.com/developers")
    data = get_json(f"https://api.unsplash.com/search/photos?"
                    f"{q({'query': query, 'per_page': min(n, 30), 'orientation': orientation})}",
                    {"Authorization": f"Client-ID {k}", "Accept-Version": "v1"})
    return [Asset("unsplash", "image", p["urls"]["full"] + "&w=2160", title=p.get("alt_description") or "",
                  author=p["user"]["name"], license="unsplash", license_url="https://unsplash.com/license",
                  page=p["links"]["html"] + "?utm_source=contentkit&utm_medium=referral", width=p["width"],
                  height=p["height"], ext="jpg", thumb=p["urls"]["small"],
                  extra={"download_location": p["links"]["download_location"]})
            for p in data.get("results", [])]


def unsplash_used(asset):
    """Unsplash asks apps to ping download_location when a photo is actually used."""
    k = need_key("UNSPLASH_ACCESS_KEY", "https://unsplash.com/developers")
    if asset.extra.get("download_location"):
        get_bytes(asset.extra["download_location"], {"Authorization": f"Client-ID {k}"})


# --- GIFs and music with a free key -----------------------------------------------------------------

def giphy(query, kind="gif", n=20, **kw):
    """GIFs or stickers (transparent). Third-party content: meme use only, with the GIPHY credit."""
    k = need_key("GIPHY_API_KEY", "https://developers.giphy.com/dashboard/")
    ep = "stickers" if kind == "sticker" else "gifs"
    data = get_json(f"https://api.giphy.com/v1/{ep}/search?{q({'api_key': k, 'q': query, 'limit': min(n, 50), 'rating': 'pg'})}")
    out = []
    for g in data.get("data", []):
        img = g["images"].get("original") or {}
        out.append(Asset("giphy", "gif", img.get("url", ""), title=g.get("title", ""),
                         author=(g.get("user") or {}).get("display_name", g.get("username", "")), license="platform",
                         page=g.get("url", ""), width=int(img.get("width") or 0), height=int(img.get("height") or 0),
                         ext="gif", extra={"credit": "Powered by GIPHY"}))
    return out


def jamendo(query, n=20, use="client", **kw):
    """Music from Jamendo (needs JAMENDO_CLIENT_ID). For client work only CC BY / BY-SA tracks pass."""
    cid = need_key("JAMENDO_CLIENT_ID", "https://devportal.jamendo.com/")
    data = get_json(f"https://api.jamendo.com/v3.0/tracks/?{q({'client_id': cid, 'format': 'json', 'limit': min(n, 200), 'search': query, 'audioformat': 'mp32', 'include': 'licenses musicinfo'})}")
    out = []
    for t in data.get("results", []):
        lic = norm_license((t.get("license_ccurl") or "").split("licenses/")[-1].split("/")[0])
        out.append(Asset("jamendo", "audio", t.get("audiodownload") or t.get("audio", ""), title=t.get("name", ""),
                         author=t.get("artist_name", ""), license=lic, license_url=t.get("license_ccurl", ""),
                         page=t.get("shareurl", ""), duration=float(t.get("duration") or 0), ext="mp3",
                         extra={"tags": (t.get("musicinfo") or {}).get("tags", {})}))
    return [a for a in out if a.ok(use)] if use else out


PROVIDERS = {
    "openverse": openverse, "wikimedia": wikimedia, "met": met, "artic": artic, "cleveland": cleveland,
    "nasa": nasa, "memegen": memegen_templates, "imgflip": imgflip, "pexels": pexels, "pixabay": pixabay,
    "unsplash": unsplash, "giphy": giphy, "jamendo": jamendo,
}


def _late():
    from . import pureadmin, svgl
    PROVIDERS.update(svgl=svgl.search, pureadmin=pureadmin.search)


_late()
