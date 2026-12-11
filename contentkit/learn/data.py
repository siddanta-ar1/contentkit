"""The manifest (one row per reference) and the labels (human verdicts)."""
import csv
import hashlib
import json
import random
import re
import time
from pathlib import Path

from . import root

VIDEO = {".mp4", ".mov", ".mkv", ".webm", ".m4v"}
IMAGE = {".jpg", ".jpeg", ".png", ".webp"}
LICENSES = ("own", "client", "licensed", "reference")   # only the first three may train a generator
TIER_TARGET = {"user pick": 1.0, "curated": 0.65, "raw (unfiltered)": 0.45, "rejected": 0.1}


def _jsonl(path):
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _write_jsonl(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    tmp.replace(path)


def manifest():
    return _jsonl(root() / "manifest.jsonl")


def save_manifest(rows):
    _write_jsonl(root() / "manifest.jsonl", rows)


def labels():
    """Latest verdict per id: {id: {"verdict": good|bad, ...}}."""
    out = {}
    for r in _jsonl(root() / "labels.jsonl"):
        out[r["id"]] = r
    return out


def add_label(item_id, verdict, note="", by="human"):
    if verdict not in ("good", "bad"):
        raise SystemExit("verdict must be good or bad")
    path = root() / "labels.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"id": item_id, "verdict": verdict, "note": note, "by": by,
                            "at": time.strftime("%Y-%m-%dT%H:%M:%S")}, ensure_ascii=False) + "\n")


def file_id(path):
    """Content id: the same file ingested twice (or under two names) is one item."""
    p = Path(path)
    h = hashlib.sha1(str(p.stat().st_size).encode())
    with p.open("rb") as f:
        h.update(f.read(1 << 20))
        if p.stat().st_size > 2 << 20:
            f.seek(-(1 << 20), 2)
            h.update(f.read())
    return h.hexdigest()[:14]


def url_id(url):
    m = re.search(r"(?:v=|shorts/|youtu\.be/)([\w-]{11})", url)
    key = ("yt:" + m.group(1)) if m else re.sub(r"[?#].*$", "", url).rstrip("/").replace("/reel/", "/p/").lower()
    key = re.sub(r"instagram\.com/[^/]+/p/", "instagram.com/p/", key)
    return "u" + hashlib.sha1(key.encode()).hexdigest()[:13]


def parse_metric(text):
    """'12,345 views' / '4.5K likes' / '1.2M plays' -> (12345.0, 'views')."""
    m = re.search(r"([\d.,]+)\s*([kmb])?\s*([a-z]+)?", (text or "").lower())
    if not m:
        return None, None
    try:
        n = float(m.group(1).replace(",", ""))
    except ValueError:
        return None, None
    n *= {"k": 1e3, "m": 1e6, "b": 1e9}.get(m.group(2) or "", 1)
    return n, m.group(3)


def kind_of(path):
    ext = Path(path).suffix.lower()
    return "video" if ext in VIDEO else "poster" if ext in IMAGE else None


def ingest_folder(folder, fmt=None, license="reference", platform="", log=print):
    """Walk a folder. <folder>/<format>/[good|bad]/file: format and verdict come from the path.
    An optional labels.csv (file, verdict, format, license, url, views, likes) overrides per file."""
    folder = Path(folder).expanduser().resolve()
    if license not in LICENSES:
        raise SystemExit(f"--license must be one of {', '.join(LICENSES)}")
    side = {}
    for lc in folder.rglob("labels.csv"):
        for r in csv.DictReader(lc.open(encoding="utf-8")):
            side[(lc.parent / r["file"]).resolve()] = r
    rows = manifest()
    by_id = {r["id"]: r for r in rows}
    added = updated = 0
    for p in sorted(folder.rglob("*")):
        kind = kind_of(p)
        if not kind or not p.is_file() or p.name.startswith("."):
            continue
        parts = [x.lower() for x in p.relative_to(folder).parts[:-1]]
        verdict = next((x for x in parts if x in ("good", "bad")), None)
        guess = next((x for x in parts if x not in ("good", "bad")), None)
        extra = side.get(p.resolve(), {})
        views, _ = parse_metric(extra.get("views") or extra.get("likes") or "")
        item = {"id": file_id(p), "path": str(p), "url": extra.get("url", ""), "kind": kind,
                "platform": extra.get("platform", platform), "format": extra.get("format") or fmt or guess or "unsorted",
                "category": extra.get("category", ""), "license": extra.get("license") or license,
                "tier": "user pick" if verdict == "good" else "curated", "metric": views, "metric_kind": "views" if views else None,
                "source": f"folder:{folder.name}", "added": time.strftime("%Y-%m-%d")}
        if item["id"] in by_id:
            by_id[item["id"]].update({k: v for k, v in item.items() if v and k not in ("added",)})
            updated += 1
        else:
            rows.append(item)
            by_id[item["id"]] = item
            added += 1
        v = (extra.get("verdict") or verdict or "").lower()
        if v in ("good", "bad", "fine", "not fine"):
            add_label(item["id"], "good" if v in ("good", "fine") else "bad", by=f"ingest:{folder.name}")
    save_manifest(rows)
    log(f"ingest {folder}: {added} new, {updated} updated, {len(rows)} in the manifest")
    return added


def ingest_csv(path, log=print):
    """research/ALL_REFERENCES.csv (platform, kind, category, title, creator, url, metric, tier, source).
    Rows arrive as links; `learn fetch` downloads the ones that can be downloaded."""
    rows = manifest()
    have = {r["id"] for r in rows}
    added = 0
    for r in csv.DictReader(open(path, encoding="utf-8")):
        if not r.get("url"):
            continue
        i = url_id(r["url"])
        if i in have:
            continue
        n, unit = parse_metric(r.get("metric"))
        rows.append({"id": i, "path": "", "url": r["url"], "kind": "poster" if "poster" in r.get("kind", "") else "video",
                     "platform": r.get("platform", ""), "format": r.get("category") or "unsorted", "category": r.get("kind", ""),
                     "title": r.get("title", "")[:140], "creator": r.get("creator", ""), "license": "reference",
                     "tier": r.get("tier", "curated"), "metric": n, "metric_kind": unit, "source": r.get("source", ""),
                     "added": time.strftime("%Y-%m-%d")})
        have.add(i)
        added += 1
    save_manifest(rows)
    log(f"ingest {path}: {added} new links, {len(rows)} in the manifest")
    return added


def fetch(limit=50, platforms=("YouTube", "Instagram"), browser=None, log=print):
    """Download link-only rows (the platforms yt-dlp can fetch), into $CONTENTKIT_LEARN/media."""
    from ..fetch import download
    rows = manifest()
    todo = [r for r in rows if not r["path"] and r["url"] and r.get("platform") in platforms and not r.get("fetch_error")]
    out = root() / "media"
    done = 0
    for r in todo[:limit]:
        try:
            path, _ = download(r["url"], False, str(out), "reference", None, None, browser=browser)
            r["path"] = str(path)
            done += 1
            log(f"  fetched {r['id']}  {Path(path).name}")
        except (Exception, SystemExit) as e:  # deleted, private, rate-limited
            r["fetch_error"] = str(e)[:160]
            log(f"  skip {r['id']}: {r['fetch_error'][:90]}")
        if done % 10 == 0:
            save_manifest(rows)
    save_manifest(rows)
    log(f"fetch: {done} downloaded, {len(todo) - min(limit, len(todo))} still waiting")
    return done


def pick_for_review(every=100, seed=None):
    """The checkpoint rule: one random unlabeled item for every `every` items with features."""
    lab = labels()
    rows = [r for r in manifest() if (root() / "items" / r["id"] / "features.json").exists()]
    due = len(rows) // every - sum(1 for v in lab.values() if v.get("by") == "review")
    pool = [r for r in rows if r["id"] not in lab]
    if not pool:
        return None, due
    return random.Random(seed).choice(pool), due
