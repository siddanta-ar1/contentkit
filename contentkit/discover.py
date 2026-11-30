"""Find who is live right now on a topic ("gta 6"), ranked by live viewers and followers.

YouTube: several searches (English + Hindi phrasings), keep the entries that are live now, take
each channel's best stream, then read follower counts for the top ones. TikTok has no public
live search; pass TikTok live URLs (https://www.tiktok.com/@user/live) to `contentkit clip --live`
directly, or find them with a browser.
"""
import concurrent.futures as cf
import json

from . import ytdlp

QUERIES = ["{q} live", "{q} live stream", "{q} live hindi", "{q} live gameplay", "{q} stream", "{q} marathon live",
           "{q} live india", "{q} first time live"]


def _search(query, n=40):
    proc = ytdlp.run(["--flat-playlist", "-J"], f"ytsearch{n}:{query}")
    try:
        return json.loads(proc.stdout).get("entries") or []
    except (json.JSONDecodeError, AttributeError):
        return []


def _followers(url):
    proc = ytdlp.run(["-J", "--skip-download"], url)
    try:
        d = json.loads(proc.stdout)
        return d.get("channel_follower_count"), d.get("concurrent_view_count"), d.get("language")
    except (json.JSONDecodeError, AttributeError):
        return None, None, None


def youtube_live(topic, top=10, must=None):
    """[{id, url, channel, viewers, followers, title}] live now, best first."""
    must = [w.lower() for w in (must or topic.split())]
    found = {}
    with cf.ThreadPoolExecutor(max_workers=4) as pool:
        for entries in pool.map(_search, [q.format(q=topic) for q in QUERIES]):
            for e in entries:
                if e.get("live_status") != "is_live":
                    continue
                title = (e.get("title") or "").lower()
                # "gta 6" also matches as "gta vi" / "gta6"
                norm = title.replace("gta vi", "gta 6").replace("gta6", "gta 6")
                if not all(w in norm for w in must):
                    continue
                ch = e.get("channel_id") or e.get("channel")
                row = {"id": e["id"], "url": f"https://www.youtube.com/watch?v={e['id']}", "channel": e.get("channel"),
                       "channel_url": e.get("uploader_url") or e.get("channel_url"),
                       "viewers": e.get("concurrent_view_count") or 0, "title": e.get("title"), "platform": "youtube"}
                if ch not in found or row["viewers"] > found[ch]["viewers"]:
                    found[ch] = row
    rows = sorted(found.values(), key=lambda r: -r["viewers"])[: max(top * 2, top)]
    with cf.ThreadPoolExecutor(max_workers=4) as pool:
        for r, (fol, viewers, lang) in zip(rows, pool.map(lambda r: _followers(r["url"]), rows)):
            r["followers"] = fol or 0
            r["viewers"] = viewers or r["viewers"]
            r["language"] = lang
    return sorted(rows, key=lambda r: -r["viewers"])[:top]


def table(rows):
    out = [f"{'#':>2} {'watching':>9} {'followers':>11}  {'channel':<24} title"]
    for k, r in enumerate(rows, 1):
        out.append(f"{k:>2} {r['viewers']:>9,} {r.get('followers', 0):>11,}  {(r['channel'] or '')[:24]:<24} "
                   f"{(r['title'] or '')[:60]}")
    return "\n".join(out)
