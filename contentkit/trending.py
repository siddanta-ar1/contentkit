"""Collect the newest clips other people upload about a topic, ranked by views, into Drive.

For studying what works (hooks, titles, moments) and spotting a moment you also have in your
own recording. These are other creators' uploads: keep them as reference, don't repost them
(platforms demote reuploads, and it's their content).

Drive: <root>/Latest Uploaded Clips/<YYYY-MM-DD>/<views> views - <channel> - <title>.mp4 (+ .txt)
"""
import json
import re
import shutil
import tempfile
import time
from pathlib import Path

from . import ytdlp

LEDGER = Path.home() / ".contentkit" / "clips" / "trending_ledger.json"
QUERIES = ["{q} funny moments", "{q} clip", "{q} shorts", "{q} funny", "{q} fail", "{q} hindi funny",
           "{q} best moments", "{q} glitch", "{q} rage", "{q} streamer reaction"]


def log(msg):
    print(f"[trending] {time.strftime('%H:%M:%S')} {msg}", flush=True)


def _ledger():
    return json.loads(LEDGER.read_text()) if LEDGER.exists() else {}


def _save(led):
    LEDGER.parent.mkdir(parents=True, exist_ok=True)
    LEDGER.write_text(json.dumps(led, indent=1, ensure_ascii=False))


TODAY, WEEK = "EgIIAg%3D%3D", "EgIIAw%3D%3D"   # YouTube search filters: uploaded today / this week


def _search(query, when, n=30):
    url = f"https://www.youtube.com/results?search_query={query.replace(' ', '+')}&sp={when}"
    proc = ytdlp.run(["--flat-playlist", "-J", "--playlist-end", str(n)], url)
    try:
        return (json.loads(proc.stdout or "null") or {}).get("entries") or []
    except json.JSONDecodeError:
        return []


def _details(url):
    proc = ytdlp.run(["-J", "--skip-download"], url)
    try:
        return json.loads(proc.stdout or "null") or {}
    except json.JSONDecodeError:
        return {}


def newest(topic, max_seconds=180, must=None, when=TODAY):
    """Short videos about the topic uploaded today (or this week), ranked by views per hour."""
    import concurrent.futures as cf
    must = [w.lower() for w in (must or topic.split())]
    seen = {}
    with cf.ThreadPoolExecutor(max_workers=4) as pool:
        for entries in pool.map(lambda q: _search(q.format(q=topic), when), QUERIES):
            for e in entries:
                title = (e.get("title") or "").lower().replace("gta vi", "gta 6").replace("gta6", "gta 6")
                if not e.get("id") or e.get("live_status") in ("is_live", "is_upcoming", "was_live"):
                    continue
                if e.get("duration") and not 5 <= e["duration"] <= max_seconds:
                    continue
                if all(w in title for w in must):
                    seen[e["id"]] = e
    rows = []
    with cf.ThreadPoolExecutor(max_workers=4) as pool:
        for d in pool.map(lambda i: _details(f"https://www.youtube.com/watch?v={i}"), list(seen)):
            dur = d.get("duration") or 0
            if not d or d.get("live_status") in ("is_live", "is_upcoming", "post_live") or not 5 <= dur <= max_seconds:
                continue
            age_h = max((time.time() - (d.get("timestamp") or time.time() - 3600)) / 3600, 0.5)
            views = d.get("view_count") or 0
            rows.append({"id": d["id"], "url": d.get("webpage_url"), "title": d.get("title"),
                         "channel": d.get("channel") or d.get("uploader"), "views": views, "seconds": dur,
                         "age_hours": round(age_h, 1), "views_per_hour": round(views / age_h),
                         "language": d.get("language")})
    return sorted(rows, key=lambda r: -r["views_per_hour"])


def _safe(s, n):
    return re.sub(r"[\\/:*?\"<>|\n\r\t]+", " ", s or "").strip()[:n].strip() or "untitled"


def _save_one(r, dest, led):
    from . import drive as gdrive
    tmp = Path(tempfile.mkdtemp(prefix="ck-trend-"))
    try:
        proc = ytdlp.run(["--no-playlist", "-f", "bv*[height<=1080]+ba/b[height<=1080]/b", "--merge-output-format",
                          "mp4", "-o", str(tmp / "v.%(ext)s"), "--print", "after_move:filepath"], r["url"])
        if proc.returncode != 0 or not proc.stdout.strip():
            led[r["id"]] = {**r, "status": "failed"}
            return f"skip {r['url']}: {getattr(proc, 'error', 'download failed')}"
        src = Path(proc.stdout.strip().splitlines()[-1])
        base = f"{r['views']:,} views ({r['views_per_hour']:,}-h) - {_safe(r['channel'], 30)} - {_safe(r['title'], 60)}"
        src.rename(tmp / f"{base}.mp4")
        (tmp / f"{base}.txt").write_text(
            f"{r['title']}\n{r['channel']}\n{r['url']}\n{r['views']:,} views, {r['views_per_hour']:,} per hour, "
            f"{r['age_hours']} h old when collected ({time.strftime('%Y-%m-%d %H:%M')})\n{r['seconds']}s\n\n"
            "Reference only: someone else's upload. Study the hook, title and moment; don't repost.\n", encoding="utf-8")
        gdrive._rc("copy", str(tmp), dest, *gdrive.FLAGS)
        led[r["id"]] = {**r, "status": "saved", "drive": f"{dest}/{base}.mp4", "at": time.strftime("%Y-%m-%d %H:%M")}
        return f"saved {r['views_per_hour']:,}/h {r['views']:,} views: {r['title'][:70]}"
    except Exception as exc:
        return f"failed {r['url']}: {str(exc)[:200]}"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def collect(topic, drive_root, limit=10, min_views=1000, min_per_hour=100, workers=3):
    """Save new uploads getting a good response (>= min_per_hour views/hour, or >= min_views)
    that weren't saved before; several at a time."""
    import concurrent.futures as cf
    led = _ledger()
    good = lambda r: r["id"] not in led and (r["views_per_hour"] >= min_per_hour or r["views"] >= min_views)
    picks = [r for r in newest(topic) if good(r)][:limit]
    if len(picks) < limit:   # quiet hour: top up from this week's uploads
        ids = {p["id"] for p in picks}
        picks += [r for r in newest(topic, when=WEEK) if good(r) and r["id"] not in ids][: limit - len(picks)]
    log(f"{len(picks)} new clip(s) with a good response to collect")
    dest = f"{drive_root}/Latest Uploaded Clips/{time.strftime('%Y-%m-%d')}"
    with cf.ThreadPoolExecutor(max_workers=workers) as pool:
        for msg in pool.map(lambda r: _save_one(r, dest, led), picks):
            log("  " + msg)
            _save(led)


def loop(topic, drive_root, every_minutes=5, limit=10, min_views=1000, min_per_hour=100):
    while True:
        try:
            collect(topic, drive_root, limit, min_views, min_per_hour)
        except Exception as exc:
            log(f"round failed: {exc}")
        log(f"next check in {every_minutes} min")
        time.sleep(every_minutes * 60)
