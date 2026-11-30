"""Watch YouTube live streams through the official YouTube Data API v3 (chat only).

When this machine can't fetch YouTube video, the audience can still be heard: the official API
gives the live chat. This finds chat spikes (same detector idea as spikes.py), logs each moment
with its offset into the stream, and keeps a Drive note of them with youtu.be/...?t= links, so the
moments can be watched now and clipped as soon as the footage is reachable (`clip_moments`).

API key: `contentkit config youtube_api_key <key>` (restrict the key to YouTube Data API v3).
Quota: liveChatMessages.list costs a few units per call; polling every 20 s keeps two streams
inside the free 10,000 units/day for several hours.
"""
import collections
import json
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

from . import config
from .spikes import _hype

API = "https://www.googleapis.com/youtube/v3/"


def log(msg):
    print(f"[ytwatch] {time.strftime('%H:%M:%S')} {msg}", flush=True)


def _get(path, **params):
    key = config.get("youtube_api_key")
    if not key:
        raise SystemExit("set a key first: contentkit config youtube_api_key <key>")
    req = urllib.request.Request(API + path + "?" + urllib.parse.urlencode(params), headers={"X-goog-api-key": key})
    return json.load(urllib.request.urlopen(req, timeout=30))


def _epoch(iso):
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()


def video_info(video_id):
    items = _get("videos", part="snippet,liveStreamingDetails", id=video_id).get("items") or []
    if not items:
        return None
    it = items[0]
    ls = it.get("liveStreamingDetails", {})
    return {"id": video_id, "channel": it["snippet"]["channelTitle"], "title": it["snippet"]["title"],
            "chat_id": ls.get("activeLiveChatId"), "start": _epoch(ls["actualStartTime"]) if ls.get("actualStartTime") else None,
            "viewers": int(ls.get("concurrentViewers") or 0), "ended": bool(ls.get("actualEndTime"))}


class ChatWatch:
    def __init__(self, video_id, out_root, poll=20, drive=True):
        self.info = video_info(video_id)
        if not self.info or not self.info["chat_id"]:
            raise SystemExit(f"{video_id}: not live or chat disabled")
        self.name = self.info["channel"]
        self.dir = Path(out_root) / "youtube" / self.name.replace("/", " ")
        self.dir.mkdir(parents=True, exist_ok=True)
        self.moments_file = self.dir / "moments.jsonl"
        self.poll, self.drive = poll, drive
        self.chat = collections.deque()
        self.page = None
        self.last_spike = 0.0
        self.started = time.time()
        self.moments = [json.loads(l) for l in self.moments_file.read_text().splitlines()] if self.moments_file.exists() else []

    def fetch(self):
        params = {"liveChatId": self.info["chat_id"], "part": "snippet", "maxResults": 2000}
        if self.page:
            params["pageToken"] = self.page
        d = _get("liveChat/messages", **params)
        self.page = d.get("nextPageToken")
        for m in d.get("items", []):
            sn = m.get("snippet", {})
            text = sn.get("displayMessage") or ""
            ts = _epoch(sn["publishedAt"]) if sn.get("publishedAt") else time.time()
            self.chat.append((ts, text, _hype(text)))
        horizon = time.time() - 1200
        while self.chat and self.chat[0][0] < horizon:
            self.chat.popleft()
        return max(d.get("pollingIntervalMillis", 0) / 1000, self.poll)

    def spikes(self, now):
        """Scan the newest chat (it arrives in batches) for 12 s windows well above the baseline."""
        if now - self.started < 180 or len(self.chat) < 60:
            return []
        base = [c for c in self.chat if now - 600 <= c[0] < now - 60]
        span = max(min(540, now - (base[0][0] if base else now)), 60)
        rate, hype = len(base) / span * 12, sum(c[2] for c in base) / span * 12
        found = []
        recent = [c for c in self.chat if c[0] >= max(now - 60, self.last_spike + 60)]
        for c in recent:
            win = [x for x in recent if c[0] <= x[0] < c[0] + 12]
            r, h = len(win) / max(rate, 1), sum(x[2] for x in win) / max(hype, 0.5)
            if (r >= 1.8 and len(win) >= 8) or (h >= 2.5 and sum(x[2] for x in win) >= 5):
                found.append((max(r, h), c[0] + 6, f"chat {len(win)} msgs/12s = {r:.1f}x normal, hype {h:.1f}x",
                              [x[1] for x in win][:12]))
        if not found:
            return []
        best = max(found, key=lambda f: f[0])
        self.last_spike = best[1]
        return [best]

    def record(self, strength, t, why, sample):
        off = max(int(t - (self.info["start"] or t) - 20), 0)   # a little before chat reacted
        m = {"at": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t)), "epoch": t, "offset": off,
             "link": f"https://youtu.be/{self.info['id']}?t={off}", "strength": round(strength, 2), "why": why,
             "chat": sample, "clipped": False}
        self.moments.append(m)
        with open(self.moments_file, "a", encoding="utf-8") as f:
            f.write(json.dumps(m, ensure_ascii=False) + "\n")
        log(f"{self.name}: MOMENT {m['at']} ({why}) -> {m['link']}")

    def note(self):
        top = sorted(self.moments, key=lambda m: -m["strength"])
        lines = [f"{self.name} - live moments (chat spikes), strongest first",
                 f"Stream: {self.info['title']}", f"https://www.youtube.com/watch?v={self.info['id']}", "",
                 "Open a link to jump to the moment. These get clipped automatically when the footage is reachable.", ""]
        for m in top[:60]:
            lines.append(f"{m['strength']:>5.1f}x  {m['at']}  {m['link']}   {m['why']}")
            lines.append("        chat: " + " | ".join(t[:40] for t in m["chat"][:6]))
        (self.dir / "MOMENTS.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
        if self.drive:
            from . import drive as gdrive
            try:
                gdrive._rc("copyto", str(self.dir / "MOMENTS.txt"),
                           f"{gdrive.root()}/YouTube Live Moments/{self.name} - moments.txt", "--tpslimit", "2")
            except Exception as exc:
                log(f"{self.name}: Drive note failed ({str(exc)[:120]})")

    def run(self, max_hours=12):
        log(f"watching {self.name} chat via the YouTube API ({self.info['viewers']:,} live)")
        last_note, last_status = 0.0, 0.0
        while time.time() - self.started < max_hours * 3600:
            try:
                wait = self.fetch()
            except Exception as exc:
                log(f"{self.name}: chat fetch failed ({str(exc)[:150]}); retrying in 60 s")
                time.sleep(60)
                continue
            now = time.time()
            for s in self.spikes(now):
                self.record(*s)
            if now - last_status > 120:
                last_status = now
                log(f"{self.name}: chat {len([c for c in self.chat if c[0] >= now - 120]) / 2:.0f}/min, "
                    f"{len(self.moments)} moment(s)")
            if self.moments and now - last_note > 300:
                last_note = now
                self.note()
            if int(now) % 600 < wait:   # every ~10 min: still live?
                info = video_info(self.info["id"])
                if not info or info["ended"]:
                    log(f"{self.name}: stream ended")
                    break
            time.sleep(wait)
        self.note()


def watch(video_ids, out_root="content/clips/gta6", poll=45, drive=True):
    threads = []
    for vid in video_ids:
        w = ChatWatch(vid, out_root, poll, drive)
        t = threading.Thread(target=w.run, daemon=True)
        t.start()
        threads.append(t)
    for t in threads:
        t.join()


if __name__ == "__main__":
    import sys
    watch(sys.argv[1:])


# --- turning logged moments into clips (when YouTube serves video to this machine) ----------

HINDI = ("carry", "mythpat", "techno", "total gaming", "bbs", "triggered", "gamerfleet")


def youtube_reachable(video_id):
    """One light check: does YouTube serve this stream's video to us right now? (no workarounds)"""
    import shutil
    import subprocess
    import sys
    sl = str(Path(sys.executable).with_name("streamlink")) if Path(sys.executable).with_name("streamlink").exists() \
        else shutil.which("streamlink")
    try:
        out = subprocess.run([sl, "--json", f"https://www.youtube.com/watch?v={video_id}"], capture_output=True,
                             text=True, timeout=60).stdout
        return bool((json.loads(out or "{}").get("streams") or {}))
    except Exception:
        return False


def _streamlink():
    import shutil
    import sys
    p = Path(sys.executable).with_name("streamlink")
    return str(p) if p.exists() else shutil.which("streamlink")


def _rewind(video_id, start, seconds, dest, quality="720p60,720p,best"):
    """Download [start, start+seconds] of a live stream from YouTube's own rewind (DVR) window."""
    import subprocess
    h, rem = divmod(int(max(start, 0)), 3600)
    off = f"{h:02d}:{rem // 60:02d}:{rem % 60:02d}"
    d = int(seconds)
    dur = f"{d // 3600:02d}:{d % 3600 // 60:02d}:{d % 60:02d}"
    out = dest / f"r{int(start)}.ts"
    proc = subprocess.run([_streamlink(), "--hls-live-restart", "--hls-start-offset", off, "--hls-duration", dur,
                           "-f", "-o", str(out), f"https://www.youtube.com/watch?v={video_id}", quality],
                          capture_output=True, text=True, timeout=max(600, seconds * 2))
    if not out.exists() or out.stat().st_size < 100_000:
        raise RuntimeError((proc.stderr or proc.stdout).strip()[-200:] or "rewind failed")
    return out


def _download_moment(video_id, offset, live, dest):
    if live:
        return _rewind(video_id, max(offset - 10, 0), 80, dest)
    from . import ytdlp   # finished stream (VOD): plain section download
    args = ["--download-sections", f"*{max(offset - 10, 0)}-{offset + 70}", "-f",
            "bv*[height<=720]+ba/b[height<=720]/b", "--merge-output-format", "mp4",
            "-o", str(dest / "m.%(ext)s"), "--print", "after_move:filepath"]
    proc = ytdlp.run(args, f"https://www.youtube.com/watch?v={video_id}")
    if proc.returncode != 0 or not proc.stdout.strip():
        raise RuntimeError(getattr(proc, "error", "download failed"))
    return Path(proc.stdout.strip().splitlines()[-1])


def clip_moments(out_root="content/clips/gta6", per_hour=6, min_strength=2.0, drive=True):
    """Clip the strongest unclipped moments of every watched channel, at most per_hour Claude calls."""
    import shutil
    import tempfile
    from . import clip as C
    from .spikes import process_spike
    root = Path(out_root) / "youtube"
    budget_file = root / ".judged.json"
    judged = [t for t in (json.loads(budget_file.read_text()) if budget_file.exists() else []) if t > time.time() - 3600]
    todo = []
    for mf in root.glob("*/moments.jsonl"):
        for m in (json.loads(l) for l in mf.read_text().splitlines()):
            if not m.get("clipped") and m["strength"] >= min_strength:
                vid = m["link"].split("youtu.be/")[1].split("?")[0]
                todo.append((m["strength"], mf, m, vid))
    todo.sort(key=lambda x: -x[0])
    if not todo:
        return 0
    import shutil as _sh
    if _sh.disk_usage(out_root).free < 300e6:
        log(f"disk nearly full ({_sh.disk_usage(out_root).free / 1e6:.0f} MB free): skipping this round")
        return 0
    if not youtube_reachable(todo[0][3]):
        log(f"YouTube still not serving video here; {len(todo)} moment(s) waiting")
        return 0
    brief = C.load_brief(min_seconds=12, max_seconds=59, min_score=50)
    made = 0
    for strength, mf, m, vid in todo:
        if len(judged) >= per_hour:
            log(f"hourly Claude budget ({per_hour}) used; {len(todo)} moment(s) left for later")
            break
        info = video_info(vid) or {}
        tmp = Path(tempfile.mkdtemp(prefix="ck-moment-"))
        try:
            path = _download_moment(vid, m["offset"], not info.get("ended", True), tmp)
            start = (info.get("start") or m["epoch"] - m["offset"]) + max(m["offset"] - 10, 0)
            dur = C.ff.duration(path)

            class Snap:
                pass
            st = Snap()
            name = info.get("channel") or mf.parent.name
            st.name, st.made, st.ended, st.started = name, 0, True, time.time()
            st.dir = mf.parent
            (st.dir / "work").mkdir(parents=True, exist_ok=True)
            st.row = {"channel": name, "viewers": info.get("viewers", 0),
                      "language": "hi" if any(h in name.lower() for h in HINDI) else "en"}
            st.meta = {"title": info.get("title"), "uploader": name, "url": f"https://www.youtube.com/watch?v={vid}",
                       "id": vid, "offset": 0.0, "upload_date": time.strftime("%Y%m%d")}
            st.chat = collections.deque((m["epoch"] - 6 + i * 0.5, txt, _hype(txt)) for i, txt in enumerate(m["chat"]))
            st.segments = lambda final=False, p=path, s=start, d=dur: [(p, s, s + d)]
            st.made = len(list((mf.parent / "clips").glob("*/clip.mp4"))) if (mf.parent / "clips").exists() else 0
            # Hindi needs the big model to be understood at all; English is fine with small
            model = "large-v3-turbo" if st.row["language"] == "hi" else "small"
            d = process_spike(st, m["epoch"], m["why"], brief, model, None, "auto", "auto", "pop", drive)
            made += bool(d)
            judged.append(time.time())
        except Exception as exc:
            log(f"{mf.parent.name}: moment {m['at']} failed ({str(exc)[:200]})")
            m["tries"] = m.get("tries", 0) + 1
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
            m["clipped"] = m.get("tries", 0) == 0 or m.get("tries", 0) >= 3
            rows = [json.loads(l) for l in mf.read_text().splitlines()]
            for r in rows:
                if r["epoch"] == m["epoch"]:
                    r["clipped"], r["tries"] = m["clipped"], m.get("tries", 0)
            mf.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
            budget_file.write_text(json.dumps(judged))
    return made


def clip_loop(out_root="content/clips/gta6", every_minutes=20, per_hour=6):
    while True:
        try:
            n = clip_moments(out_root, per_hour)
            if n:
                log(f"made {n} clip(s) from logged moments")
        except Exception as exc:
            log(f"clip round failed: {exc}")
        time.sleep(every_minutes * 60)


# --- from the beginning: find the best moments of a stream so far (one Claude call per stream) --

PICK_PROMPT = """You are a top short-form clipper. Below are {n} candidate moments from the GTA 6 live stream "{title}" by {channel}, found where the audio got loudest (screaming, laughing, chaos). Each has its stream time and what the streamer said ([seconds into the stream] text).

Pick up to {k} that would do best as YouTube Shorts / Reels / TikToks: funny, strange, stupid, fail, rage, shocking, vulgar or controversial (but no slurs/hate against a group, no sexual content), clutch, wholesome. Skip normal talk, ads, donations and chat reading.
- start/end: stream seconds (copy from the lines), {lo}-{hi} s, start 1-3 s before the setup, end right after the payoff.
- hook: max 8 words on screen, "what happened" style; add the context the viewer needs (e.g. "Speed tried to outrun the cops on foot"). Same language/Hinglish as the streamer. No lies.
- caption: one line of what happened + a genuine question. score 0-100 = honest chance it performs.

Return ONLY JSON: {{"picks": [{{"cand": 1, "start": 0, "end": 0, "category": "funny", "score": 0, "hook": "", "caption": "", "hashtags": ["#gta6"]}}]}}

{cands}"""


def backfill(video_id, out_root="content/clips/gta6", cands=12, picks=4, chunk=1800, min_score=50, drive=True):
    """Analyse a live stream from its beginning: cheap audio pass -> loud candidate windows ->
    transcribe only those -> ONE Claude call picks the best -> rewind 720p -> render -> Drive."""
    import shutil
    import subprocess
    import tempfile
    import numpy as np
    from . import clip as C
    from .spikes import log as slog
    info = video_info(video_id)
    if not info or not info.get("start"):
        log(f"{video_id}: not a live stream with a start time")
        return 0
    name = info["channel"]
    lang = "hi" if any(h in name.lower() for h in HINDI) else "en"
    age = int(time.time() - info["start"]) - 60
    work = Path(tempfile.mkdtemp(prefix="ck-backfill-"))
    audio = work / "all.opus"
    parts = []
    log(f"backfill {name}: reading {age / 3600:.1f} h of audio from the beginning")
    levels = []
    try:
        for s in range(0, age, chunk):
            seg = _rewind(video_id, s, min(chunk, age - s), work, quality="worst")
            opus = work / f"a{s:06d}.opus"
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(seg), "-vn", "-ac", "1", "-ar", "16000",
                            "-c:a", "libopus", "-b:a", "24k", str(opus)], check=True)
            seg.unlink()
            lv = C.loudness(C.load_audio(opus))
            levels.append(lv)
            parts.append((s, opus))
            log(f"backfill {name}: audio {min(s + chunk, age) / 3600:.1f}/{age / 3600:.1f} h")
            time.sleep(3)
        lv = np.concatenate(levels)
        # loudness relative to the streamer's own normal, smoothed to ~2 s; skip the first 5 minutes
        z = C._z(C._smooth(lv, 4))
        z[:600] = -9
        order = np.argsort(z)[::-1]
        chosen = []
        for i in order:
            t = i * 0.5
            if all(abs(t - c) > 90 for c in chosen):
                chosen.append(t)
            if len(chosen) >= cands:
                break
        chosen.sort()

        def window_audio(t0, t1):
            out = []
            for s, opus in parts:
                if s <= t1 and s + chunk >= t0:
                    a0 = max(t0 - s, 0)
                    out.append(C.load_audio(None, ["-ss", f"{a0:.2f}", "-t", f"{t1 - max(t0, s):.2f}", "-i", str(opus)]))
            return np.concatenate(out) if out else np.zeros(1, np.int16)

        blocks, trs = [], {}
        for k, t in enumerate(chosen, 1):
            t0, t1 = max(t - 40, 0), t + 25
            tr = C.transcribe(window_audio(t0, t1), "base", lang, offset=t0)
            trs[k] = (t0, t1, tr)
            lines = "\n".join(f"[{s_['start']:.0f}] {s_['text']}" for s_ in tr["segments"]) or "(no speech)"
            blocks.append(f"CANDIDATE {k} (loudness peak at {t:.0f}s, {z[int(t * 2)]:.1f} sd above normal):\n{lines}")
        prompt = PICK_PROMPT.format(n=len(chosen), title=info["title"], channel=name, k=picks, lo=12, hi=59,
                                    cands="\n\n".join(blocks))
        reply = None
        for m in ("haiku", "sonnet"):
            try:
                reply = C._parse_json(C._claude_cli(prompt, m))
                break
            except Exception as exc:
                log(f"backfill {name}: Claude {m} failed ({str(exc)[:100]})")
        if not reply:
            return 0
        brief = C.load_brief(min_seconds=12, max_seconds=59, min_score=min_score)
        out_dir = Path(out_root) / "youtube" / name.replace("/", " ") / "clips"
        made = 0
        meta = {"title": info["title"], "uploader": name, "url": f"https://www.youtube.com/watch?v={video_id}",
                "id": video_id, "offset": 0.0, "upload_date": time.strftime("%Y%m%d")}
        for p in sorted(reply.get("picks", []), key=lambda p: -float(p.get("score") or 0)):
            score = float(p.get("score") or 0)
            log(f"PICK {name} {score:.0f} [{p.get('category')}] {p.get('hook')} @ {int(p.get('start', 0))}s")
            if score < min_score:
                continue
            s0, e0 = float(p["start"]), float(p["end"])
            if not 8 <= e0 - s0 <= 65:
                continue
            seg = _rewind(video_id, s0 - 2, e0 - s0 + 4, work)
            clip_tr = C.transcribe(C.load_audio(seg), "large-v3-turbo" if lang == "hi" else "small", lang, offset=0.0)
            c = {"start": 2.0, "end": 2.0 + e0 - s0, "score": score, "llm": score, "heuristic": None,
                 "title": p.get("hook"), "caption": p.get("caption"), "hashtags": p.get("hashtags") or ["#gta6"],
                 "reason": "best of the stream so far (loudness + Claude)", "why": {"category": p.get("category")},
                 "category": p.get("category")}
            c["text"] = C.window_text(clip_tr, c["start"], c["end"]) or " ".join(x["text"] for x in clip_tr["segments"])
            n = len(list(out_dir.glob("*/clip.mp4"))) + 1 if out_dir.exists() else 1
            d = out_dir / f"{n:02d}_{(p.get('category') or 'moment')}_{C.slug(C.to_hinglish(p.get('hook') or ''), 36)}"
            v = next(x for x in C.ff.probe(seg)["streams"] if x["codec_type"] == "video")
            script = "roman" if lang == "hi" else "native"
            facts = C.render_clip(["-i", str(seg)], int(v["width"]), int(v["height"]), c, clip_tr, d, brief, script)
            rec = C.write_post_files(d, c, facts, {**meta, "offset": s0 - 2}, brief, lang, script, c["text"])
            rec["category"] = p.get("category")
            rec["problems"] = C.gate(c, facts, brief, c["text"])
            (d / "clip.json").write_text(json.dumps(rec, indent=1, ensure_ascii=False), encoding="utf-8")
            slog(f"{name}: CLIP [{p.get('category')}] score {score:.0f} '{p.get('hook')}' ({facts['seconds']:.0f}s, {facts['layout']})")
            if drive:
                from . import drive as gdrive
                gdrive.publish(d.parent.parent, meta, *(([], [(d, rec)]) if rec["problems"] else ([(d, rec)], [])))
            made += 1
            seg.unlink(missing_ok=True)
        return made
    finally:
        shutil.rmtree(work, ignore_errors=True)


def backfill_all(video_ids, **kw):
    for vid in video_ids:
        try:
            n = backfill(vid, **kw)
            log(f"backfill {vid}: {n} clip(s)")
        except Exception as exc:
            log(f"backfill {vid} failed: {str(exc)[:300]}")
