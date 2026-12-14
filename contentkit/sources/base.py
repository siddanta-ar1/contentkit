"""Shared plumbing for free media sources: HTTP + cache, the Asset record, licences and credits.

Every file a source hands back comes with a sidecar `<file>.license.json` (source, title, author, licence,
licence URL, landing page, attribution line), so a render can always say where each piece came from and
whether it may be used for the job at hand.

Uses (strictest first):
  client    paid work for a business: commercial use and editing allowed. CC0 / public domain / CC BY /
            CC BY-SA / MIT / Apache / OFL / the Pexels, Pixabay and Unsplash licences. No NC, no ND, no
            third-party meme frames or GIFs.
  meme      our own social posts: client licences plus meme templates and GIF platforms' content (commentary
            on widely shared images, never in an ad and never implying endorsement)
  personal  private edits and study: anything with a known licence
"""
import hashlib
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass, field
from pathlib import Path

UA = {"User-Agent": "contentkit-sources/1.0 (video and poster tool; respects API terms)"}
CACHE = Path(os.environ.get("CONTENTKIT_SOURCES", Path.home() / ".contentkit" / "sources"))
JSON_TTL = 24 * 3600          # Pixabay asks for 24 h caching; the same suits everyone


def license_mode():
    """CONTENTKIT_LICENSE_MODE: "testing" (default) records licences but refuses nothing for licence reasons;
    "strict" applies the client rules (trademarks need a nominative reason, unknown icon sets and unlicensed
    code are refused). Applies to the svgl, pureadmin and zenora sources; older providers keep their filters."""
    m = os.environ.get("CONTENTKIT_LICENSE_MODE", "testing").strip().lower()
    return "strict" if m == "strict" else "testing"


def strict():
    return license_mode() == "strict"


class SourceError(RuntimeError):
    pass


def key(env):
    """An API key from the environment or ~/.contentkit/keys.env / secrets.env (KEY=value lines), or None."""
    if os.environ.get(env):
        return os.environ[env]
    for f in (Path.home() / ".contentkit" / "keys.env", Path.home() / ".contentkit" / "secrets.env"):
        if not f.exists():
            continue
        for line in f.read_text().splitlines():
            k, _, v = line.partition("=")
            if k.strip() == env and v.strip():
                return v.strip().strip('"\'')
    return None


def need_key(env, where):
    k = key(env)
    if not k:
        raise SourceError(f"{env} is not set: get a free key at {where}, then add `{env}=...` to "
                          f"~/.contentkit/keys.env")
    return k


def _slug(text, n=60):
    return re.sub(r"[^a-z0-9]+", "-", str(text).lower()).strip("-")[:n] or "x"


def get_bytes(url, headers=None, data=None, timeout=60, retries=2):
    req = urllib.request.Request(url, headers={**UA, **(headers or {})}, data=data)
    for attempt in range(retries + 1):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code in (429, 502, 503, 504) and attempt < retries:
                time.sleep(2 * (attempt + 1) + (int(e.headers.get("Retry-After", 0) or 0)))
                continue
            raise SourceError(f"{url.split('?')[0]}: HTTP {e.code}") from None
        except (urllib.error.URLError, TimeoutError) as e:
            if attempt < retries:
                time.sleep(2)
                continue
            raise SourceError(f"{url.split('?')[0]}: {e}") from None


def get_json(url, headers=None, ttl=JSON_TTL, data=None):
    """GET (or POST with data) JSON, cached on disk for `ttl` seconds. Keys never go in the cache name."""
    h = hashlib.sha1((url + json.dumps(data and data.decode(), default=str)).encode()).hexdigest()[:20]
    f = CACHE / "_json" / f"{h}.json"
    if ttl and f.exists() and time.time() - f.stat().st_mtime < ttl:
        return json.loads(f.read_text())
    out = json.loads(get_bytes(url, headers, data))
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(out))
    return out


def q(params):
    return urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})


# --- licences --------------------------------------------------------------------------------------

def norm_license(text, version=""):
    """Free-form licence text -> a short id: cc0, pdm, by, by-sa, by-nc, by-nd, by-nc-sa, by-nc-nd, mit,
    apache-2.0, ofl, pexels, pixabay, unsplash, lottie-simple, template, platform, unknown."""
    t = str(text or "").lower().replace("_", "-").strip()
    if not t:
        return "unknown"
    if "cc0" in t or "zero" in t or t in ("cc-0", "cc 0"):
        return "cc0"
    if "public domain" in t or t in ("pdm", "pd", "public-domain", "no known copyright"):
        return "pdm"
    for name in ("pexels", "pixabay", "unsplash", "mit", "ofl", "lottie-simple", "template", "platform"):
        if name in t:
            return name
    if "apache" in t:
        return "apache-2.0"
    if "open font" in t or "sil" in t:
        return "ofl"
    t = t.replace("cc ", "").replace("cc-", "").replace("attribution", "by").replace(" ", "-")
    parts = [p for p in ("by", "nc", "nd", "sa") if re.search(rf"(^|[-/]){p}($|[-/])", t)]
    if "by" in parts or parts:
        return "-".join(["by"] + [p for p in parts if p != "by"])
    return "unknown"


CLIENT_OK = {"cc0", "pdm", "by", "by-sa", "mit", "apache-2.0", "ofl", "pexels", "pixabay", "unsplash",
             "lottie-simple"}
NEEDS_CREDIT = {"by", "by-sa", "unsplash"}
USES = {"client": CLIENT_OK, "meme": CLIENT_OK | {"template", "platform"},
        "personal": CLIENT_OK | {"template", "platform", "by-nc", "by-nd", "by-nc-sa", "by-nc-nd"}}


def allowed(license_id, use="client", mode=None):
    """May a file with this licence be used for `use`? In testing mode (the default) every licence passes; the
    licence is still recorded in the sidecar so strict mode can be switched on later. mode="strict" asks what
    the strict rules would say regardless of the environment."""
    if use not in USES:
        raise SourceError(f"unknown use '{use}': client, meme or personal")
    if (mode or license_mode()) != "strict":
        return True
    return license_id in USES[use]


@dataclass
class Asset:
    source: str
    kind: str                       # image, video, audio, icon, emoji, gif, font, meme, art, avatar
    url: str                        # the file to download
    title: str = ""
    author: str = ""
    license: str = "unknown"        # normalised id (norm_license)
    license_url: str = ""
    page: str = ""                  # landing page to credit / check
    width: int = 0
    height: int = 0
    duration: float = 0.0
    ext: str = ""
    thumb: str = ""
    extra: dict = field(default_factory=dict)
    path: str = ""                  # filled by fetch()

    @property
    def needs_credit(self):
        return self.license in NEEDS_CREDIT

    def credit(self):
        lic = self.license.upper() if self.license.startswith("by") else self.license
        who = f" by {self.author}" if self.author else ""
        return f"\"{self.title or self.kind}\"{who} ({self.source}, {lic}) {self.page}".strip()

    @property
    def trademark(self):
        return bool(self.extra.get("trademark"))

    def ok(self, use="client", mode=None):
        return allowed(self.license, use, mode)


def fetch(asset, folder=None, headers=None):
    """Download an asset (cached) and write its licence sidecar. Returns the local path."""
    ext = asset.ext or Path(urllib.parse.urlparse(asset.url).path).suffix.lstrip(".") or "bin"
    folder = Path(folder or CACHE / asset.source / asset.kind)
    folder.mkdir(parents=True, exist_ok=True)
    h = hashlib.sha1(asset.url.encode()).hexdigest()[:10]
    path = folder / f"{_slug(asset.title or asset.kind, 40)}-{h}.{ext.lower()}"
    if not path.exists() or path.stat().st_size == 0:
        data = get_bytes(asset.url, headers, timeout=180)
        if not data:
            raise SourceError(f"empty download: {asset.url}")
        tmp = path.with_suffix(path.suffix + ".part")
        tmp.write_bytes(data)
        tmp.rename(path)
    asset.path = str(path)
    write_sidecar(path, asset)
    return path


def write_sidecar(path, asset, **more):
    """Write `<path>.license.json` for an asset (also used for files saved without fetch, e.g. code)."""
    meta = {k: v for k, v in asdict(asset).items() if k not in ("path",)}
    meta.update(needs_credit=asset.needs_credit, credit=asset.credit(), fetched=time.strftime("%Y-%m-%d"),
                license_mode=license_mode(), client_ok=asset.ok("client", mode="strict"), **more)
    Path(str(path) + ".license.json").write_text(json.dumps(meta, indent=2))


def license_of(path):
    """The sidecar of a fetched file, or None for files that did not come from a source."""
    f = Path(str(path) + ".license.json")
    return json.loads(f.read_text()) if f.exists() else None


def credits_for(paths):
    """Credit lines for every sourced file among `paths` that needs one (deduplicated, in order)."""
    out, seen = [], set()
    for p in paths:
        meta = license_of(p)
        if meta and meta.get("needs_credit") and meta["credit"] not in seen:
            seen.add(meta["credit"])
            out.append(meta["credit"])
    return out
