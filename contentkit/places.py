"""Google Maps places (hotels, restaurants, cafes, sights ...) for a city, as CSV.

Wraps gosom/google-maps-scraper (MIT, https://github.com/gosom/google-maps-scraper), a Go
binary that drives a headless Chromium. contentkit keeps its own copy in
~/.contentkit/tools/google-maps-scraper (downloaded from the project's GitHub releases,
refreshed weekly) and the scraper fetches its Chromium on first run (~/.cache/ms-playwright).

Per city it writes, into ~/.contentkit/places/ (or --out):
  <city>.raw.csv  everything the scraper returns (reviews, hours, images ...); a re-run
                  appends to it with the scraper's -resume instead of starting over
  <city>.csv      the useful columns, one row per place, deduplicated, and limited to
                  places within the city's radius (Google pads results with far-off places)

CONTENTKIT_GMAPS=/path/to/google-maps-scraper pins a binary and turns off downloading.
"""
import csv
import json
import math
import os
import platform
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

REPO = "gosom/google-maps-scraper"
TOOL = Path.home() / ".contentkit" / "tools" / "google-maps-scraper"
BIN = TOOL / ("google-maps-scraper.exe" if os.name == "nt" else "google-maps-scraper")
VERSION = TOOL / "VERSION"
MAX_AGE = 7 * 86400
OUT = Path.home() / ".contentkit" / "places"

# name used in the query, centre, radius (km) used to drop far-off results
CITIES = {
    "kathmandu": {"name": "Kathmandu", "geo": (27.7172, 85.3240), "km": 7},
    "lalitpur": {"name": "Lalitpur", "geo": (27.6644, 85.3188), "km": 6},
    "bhaktapur": {"name": "Bhaktapur", "geo": (27.6710, 85.4298), "km": 5},
    "chitwan": {"name": "Chitwan", "geo": (27.6200, 84.4500), "km": 25},   # Bharatpur + Sauraha
    "pokhara": {"name": "Pokhara", "geo": (28.2096, 83.9856), "km": 10},
}
ALIASES = {"ktm": "kathmandu", "kath": "kathmandu", "patan": "lalitpur", "bkt": "bhaktapur",
           "bhatapur": "bhaktapur", "bharatpur": "chitwan", "sauraha": "chitwan", "pkr": "pokhara"}
WHAT = ["hotels", "restaurants", "cafes", "tourist attractions", "bars"]

# columns kept in <city>.csv, in order (scraper name -> our name)
COLUMNS = {"title": "name", "category": "category", "address": "address", "phone": "phone",
           "website": "website", "emails": "emails", "review_rating": "rating",
           "review_count": "reviews", "price_range": "price", "latitude": "lat",
           "longitude": "lon", "link": "maps_url", "place_id": "place_id", "thumbnail": "thumbnail"}


def _log(msg):
    print(f"[contentkit] {msg}", file=sys.stderr)


def city(key):
    k = key.strip().lower()
    k = ALIASES.get(k, k)
    if k not in CITIES:
        raise SystemExit(f"unknown city '{key}': use {', '.join(CITIES)} (or all)")
    return k


# ---------------------------------------------------------------- the binary

def _asset_name(tag):
    system = {"Linux": "linux", "Darwin": "darwin", "Windows": "windows"}.get(platform.system())
    arch = platform.machine().lower()
    if not system or arch not in ("x86_64", "amd64"):
        return None              # releases are amd64 only
    return f"google_maps_scraper-{tag.lstrip('v')}-{system}-amd64" + (".exe" if system == "windows" else "")


def _latest_tag():
    # github.com redirects /releases/latest to /releases/tag/<tag>; unlike the REST API this
    # has no 60-requests-an-hour limit
    req = urllib.request.Request(f"https://github.com/{REPO}/releases/latest", method="HEAD",
                                 headers={"User-Agent": "contentkit"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.geturl().rstrip("/").rsplit("/", 1)[-1]


def update(force=False):
    """Download the latest release when missing, stale or forced. True when a binary exists."""
    try:
        tag = _latest_tag()
        current = VERSION.read_text().strip() if VERSION.exists() else ""
        if BIN.exists() and current == tag and not force:
            VERSION.touch()
            return True
        name = _asset_name(tag)
        if not name:
            raise SystemExit(f"no {REPO} build for {platform.system()} {platform.machine()}: "
                             f"`go install github.com/{REPO}@latest` and set CONTENTKIT_GMAPS")
        _log(f"downloading google-maps-scraper {tag} (~75 MB, one time)...")
        TOOL.mkdir(parents=True, exist_ok=True)
        tmp = BIN.with_suffix(".part")
        url = f"https://github.com/{REPO}/releases/download/{tag}/{name}"
        req = urllib.request.Request(url, headers={"User-Agent": "contentkit"})
        with urllib.request.urlopen(req, timeout=60) as r, open(tmp, "wb") as f:
            while chunk := r.read(1 << 20):
                f.write(chunk)
        tmp.chmod(0o755)
        tmp.replace(BIN)
        VERSION.write_text(tag)
        return True
    except (OSError, ValueError) as e:
        if VERSION.exists():
            VERSION.touch()      # offline: don't retry on every call
        _log(f"could not update google-maps-scraper ({e})")
        return BIN.exists()


def binary():
    pinned = os.environ.get("CONTENTKIT_GMAPS")
    if pinned:
        return pinned
    stale = not VERSION.exists() or time.time() - VERSION.stat().st_mtime > MAX_AGE
    if (not BIN.exists() or stale) and not update():
        raise SystemExit("google-maps-scraper unavailable (offline?); retry, or set CONTENTKIT_GMAPS")
    return str(BIN)


def status():
    b = os.environ.get("CONTENTKIT_GMAPS")
    if b:
        return f"google-maps-scraper: {b} (pinned by CONTENTKIT_GMAPS)"
    if not BIN.exists():
        return "google-maps-scraper: not installed yet (downloads on first `places scrape`)"
    age = (time.time() - VERSION.stat().st_mtime) / 86400 if VERSION.exists() else 0
    tag = VERSION.read_text().strip() if VERSION.exists() else "?"
    return f"google-maps-scraper {tag}: {BIN} (checked {age:.1f} days ago)"


# ---------------------------------------------------------------- scraping

def _run(cmd, n_queries):
    """Run the scraper, show progress, and stop it once it reports it is done
    (the binary can idle for minutes after its last job)."""
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                            errors="replace")
    done = failed = 0
    last = ""
    try:
        for line in proc.stdout:
            try:
                ev = json.loads(line)
            except ValueError:
                if line.strip():
                    last = line.strip()
                continue
            msg = ev.get("message", "")
            if msg == "job finished":
                if ev.get("status") == "success":
                    done += 1
                else:
                    failed += 1
                print(f"\r  {done} pages scraped, {failed} failed ({n_queries} searches)", end="",
                      file=sys.stderr, flush=True)
            elif ev.get("level") == "error":
                last = ev.get("error") or msg
            if msg == "scrapemate exited":
                break
    finally:
        print(file=sys.stderr)
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(15)
            except subprocess.TimeoutExpired:
                proc.kill()
    if done == 0 and failed:
        raise SystemExit(f"google-maps-scraper failed: {last or 'every page failed'}")
    return done, failed


def _km(a, b):
    (la1, lo1), (la2, lo2) = [(math.radians(x), math.radians(y)) for x, y in (a, b)]
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(h))


def clean(raw, out, key, keep_all=False):
    """raw scraper CSV -> tidy CSV. Returns (kept, dropped_outside)."""
    csv.field_size_limit(1 << 30)
    c = CITIES[key]
    seen, rows, far = set(), [], 0
    with open(raw, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            pid = r.get("place_id") or r.get("cid") or r.get("link")
            if not r.get("title") or pid in seen:
                continue
            seen.add(pid)
            try:
                d = _km(c["geo"], (float(r["latitude"]), float(r["longitude"])))
            except (TypeError, ValueError):
                d = None
            if not keep_all and d is not None and d > c["km"]:
                far += 1
                continue
            row = {new: (r.get(old) or "").strip() for old, new in COLUMNS.items()}
            row["rating"] = row["rating"][:3] if row["rating"] not in ("", "0.000000") else ""
            row["km_from_centre"] = f"{d:.1f}" if d is not None else ""
            rows.append(row)
    rows.sort(key=lambda r: (r["category"], -int(r["reviews"] or 0)))
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(COLUMNS.values()) + ["km_from_centre"])
        w.writeheader()
        w.writerows(rows)
    return len(rows), far


def scrape(key, what=None, out=None, depth=10, emails=False, lang="en", concurrency=None,
           fresh=False, keep_all=False):
    """Scrape one city. Returns the path of the tidy CSV."""
    key = city(key)
    c = CITIES[key]
    out = Path(out or OUT)
    out.mkdir(parents=True, exist_ok=True)
    raw, tidy = out / f"{key}.raw.csv", out / f"{key}.csv"
    queries = [f"{w.strip()} in {c['name']}, Nepal" for w in (what or WHAT) if w.strip()]
    resume = raw.exists() and raw.stat().st_size > 0 and not fresh
    if fresh and raw.exists():
        raw.unlink()

    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as q:
        q.write("\n".join(queries) + "\n")
    cmd = [binary(), "-input", q.name, "-results", str(raw), "-depth", str(depth),
           "-lang", lang, "-geo", f"{c['geo'][0]},{c['geo'][1]}", "-zoom", "14",
           "-exit-on-inactivity", "3m",
           "-c", str(concurrency or max(1, min(4, (os.cpu_count() or 2) // 2)))]
    if emails:
        cmd.append("-email")
    if resume:
        cmd.append("-resume")
    _log(f"{c['name']}: {len(queries)} searches ({', '.join(what or WHAT)})"
         + (" - adding to earlier results" if resume else ""))
    try:
        _run(cmd, len(queries))
    finally:
        os.unlink(q.name)
    if not raw.exists():
        raise SystemExit(f"google-maps-scraper wrote no results for {c['name']}")
    kept, far = clean(raw, tidy, key, keep_all)
    _log(f"{c['name']}: {kept} places" + (f" ({far} outside {c['km']} km dropped)" if far else ""))
    return tidy


def summary(key=None, out=None, query=None, top=10):
    """Print the best-reviewed places per city, optionally filtered by a word."""
    out = Path(out or OUT)
    keys = [city(key)] if key else [k for k in CITIES if (out / f"{k}.csv").exists()]
    if not keys:
        print(f"no places yet in {out}: `contentkit places scrape all`")
    for k in keys:
        path = out / f"{k}.csv"
        if not path.exists():
            print(f"{CITIES[k]['name']}: not scraped yet")
            continue
        rows = list(csv.DictReader(open(path, newline="", encoding="utf-8")))
        if query:
            q = query.lower()
            rows = [r for r in rows if q in (r["name"] + " " + r["category"] + " " + r["address"]).lower()]
        rows.sort(key=lambda r: (-float(r["rating"] or 0) * math.log10(int(r["reviews"] or 0) + 10)))
        print(f"{CITIES[k]['name']}: {len(rows)} places  ({path})")
        for r in rows[:top]:
            print(f"  {r['rating'] or '-':>3} ★ {int(r['reviews'] or 0):>6}  {r['name'][:44]:<44}"
                  f"  {r['category'][:22]:<22} {r['phone']}")
