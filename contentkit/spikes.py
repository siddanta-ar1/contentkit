"""Watch many live streams at once and clip only the moments the audience reacts to.

Transcribing every second of every stream doesn't fit on a laptop CPU. Viewers already do the
hard part: when something funny, strange, stupid, rage-worthy, vulgar or controversial happens,
chat explodes ("LMAO", "💀", "KEKW", "WTF", "clip it", "bhai 😂") and the streamer gets loud.
So per stream this only:

    records         stream copy into 30 s segments (no decoding), rolling buffer on disk
    reads chat      yt-dlp live_chat, as it arrives
    measures audio  loudness of each finished segment (audio-only decode, cheap)

and when chat rate / hype words / loudness spike above that stream's own baseline:

    transcribes     the ~65 s around the spike only
    looks           4 frames from the moment
    asks Claude     words + chat + frames: is this clip-worthy, what kind, where exactly does
                    it start and end, and the "what happened" hook + caption
    renders         9:16 with captions and hook -> Drive "GTA 6 Live/Ready to Post/<channel>/..."

One process, one shared whisper model, all streams: memory stays flat as streams are added.
"""
import collections
import json
import shutil
import statistics
import subprocess
import threading
import time
from pathlib import Path

from . import clip as C
from . import ff, ytdlp
from .live import _concat_input, _finished, _still_live, start_recorder

CATEGORIES = ["funny", "strange", "stupid", "rage", "vulgar", "controversial", "clutch", "fail", "wholesome", "shock"]
HYPE = {"lol", "lmao", "lmfao", "kekw", "omegalul", "lul", "xd", "wtf", "omg", "bruh", "💀", "😂", "🤣", "😭", "😱",
        "🔥", "clip", "clipped", "no way", "nahh", "ratio", "pog", "😹",
        "haha", "hahaha", "dead", "crying", "insane", "?????", "!!!", "pagal", "hasi", "😆", "😅",
        "icant", "omegalul", "lul", "pogchamp", "deadge", "monkas", "aware", "classic", "ayo", "ayeee", "nahhh"}
JUDGE_BUDGET = 10   # Claude judgments per stream per hour; spikes over it are dropped, strongest first

JUDGE = """You are a top short-form clipper watching a live GTA 6 stream for moments that stop people scrolling: funny, strange, stupid, fail, rage, vulgar, controversial, shocking, clutch, wholesome.

Stream: "{title}" by {channel} ({viewers} watching). Chat just spiked at t={t:.0f}s ({why}).

Transcript of the streamer around it ([start-end] seconds):
{lines}

Chat messages around the spike ([seconds into the transcript] text) - what viewers reacted to:
{chat}

Frames from the moment (Read them): {frames}

Decide if there is ONE clip-worthy moment here. Rules:
- Clip {lo}-{hi} s. start = a transcript line start 1-3 s before the setup; end = a line end right after the payoff/reaction. Copy the numbers.
- Clippers add context with the on-screen hook: if the moment needs a little earlier context, KEEP it and put that context in the hook (e.g. "Kai tried to rob a store with a water gun"). keep=false only if it still wouldn't make sense with an 8-word hook.
- keep=false for normal gameplay talk with no reaction, chat reading, donations/subs/raids/gifted subs, ads, or chat spamming a name/meme unrelated to what's on screen.
- Vulgar language and edgy jokes are fine. keep=false for slurs/hate against a group, sexual content, or doxxing (platforms ban the account).
- hook: the on-screen text, max 8 words, "what happened" style that makes people watch to the end (e.g. "He did NOT expect the cops to do this", "GTA 6 physics are actually broken 💀", "Chat made him regret this"). No lies about what happens. Same language/Hinglish as the streamer.
- caption: one line saying what happened + a genuine question to viewers. No "tag a friend", no "comment YES".
- score 0-100: honest chance it does well on Shorts/TikTok/Reels.

Return ONLY JSON:
{{"keep": true, "category": "funny", "start": 0.0, "end": 0.0, "score": 0, "hook": "", "caption": "", "hashtags": ["#gta6"], "what_happened": ""}}"""


def log(msg):
    print(f"[spikes] {time.strftime('%H:%M:%S')} {msg}", flush=True)


def free_gb(path):
    return shutil.disk_usage(path).free / 1e9


def _chat_messages(raw_lines):
    """(epoch seconds, text) from yt-dlp live_chat JSON lines."""
    out = []
    for line in raw_lines:
        try:
            j = json.loads(line)
        except json.JSONDecodeError:
            continue
        if "twitch" in j:
            out.append((float(j["twitch"][0]), j["twitch"][1]))
            continue
        acts = j.get("replayChatItemAction", {}).get("actions") or j.get("actions") or []
        for a in acts:
            r = a.get("addChatItemAction", {}).get("item", {}).get("liveChatTextMessageRenderer")
            if not r:
                continue
            ts = int(r.get("timestampUsec", 0)) / 1e6 or time.time()
            out.append((ts, C._runs_text(r.get("message", {}).get("runs"))))
    return out


def _hype(text):
    low = (text or "").lower()
    words = set(low.replace("!", " ").replace("?", " ? ").split())
    # emoji count anywhere ("💀💀💀"); short words must be whole words ("lol", not "lollipop")
    return any((h in low) if (not h.isascii() or len(h) > 3) else (h in words) for h in HYPE) or low.count("?") >= 4


class Stream:
    def __init__(self, row, root, seg_seconds, quality, browser=None):
        self.row, self.url = row, row["url"]
        self.name = row.get("channel") or row["id"]
        self.dir = root / f"{C.slug(self.name, 30)}-{time.strftime('%Y%m%d-%H%M')}"
        self.seg_dir = self.dir / "segments"
        self.seg_seconds, self.quality, self.browser = seg_seconds, quality, browser
        self.runs = 0
        self.run_wall = {}            # run index -> wall-clock time recording started
        self.chat = collections.deque()          # (epoch, text, hype)
        self.levels = collections.deque()        # (epoch, dB) per 0.5 s
        self.level_seen = set()
        self.started = time.time()
        self.chat_restarted = time.time()
        self.last_spike = 0.0
        self.chat_pos = 0
        self.ended = False
        self.meta = {"title": row.get("title"), "uploader": self.name, "url": self.url, "id": row.get("id"),
                     "offset": 0.0, "upload_date": time.strftime("%Y%m%d")}
        self.made = 0
        (self.dir / "work").mkdir(parents=True, exist_ok=True)
        self._start_recorder()
        self._start_chat()

    # -- capture -----------------------------------------------------------------------------
    def _start_recorder(self):
        run = self.seg_dir / f"run_{self.runs:02d}"
        self.run_wall[self.runs] = time.time()
        self.rec = start_recorder(self.url, run, self.seg_seconds, self.browser, quality=self.quality)

    def _start_chat(self):
        if "twitch.tv/" in self.url:
            import sys
            self.chat_restarted = time.time()
            self.chat_no = getattr(self, "chat_no", -1) + 1
            self.chat_file = self.dir / f"chat{self.chat_no}.twitch.jsonl"
            self.chat_pos = 0
            channel = self.url.rstrip("/").split("/")[-1]
            self.chat_proc = subprocess.Popen([sys.executable, "-m", "contentkit.twitchchat", channel, str(self.chat_file)],
                                              stdout=subprocess.DEVNULL, stderr=open(self.dir / "chat.log", "ab"))
            return
        exe = ytdlp.binary()
        self.chat_restarted = time.time()
        self.chat_no = getattr(self, "chat_no", -1) + 1
        self.chat_file = self.dir / f"chat{self.chat_no}.live_chat.json.part"
        self.chat_pos = 0
        self.chat_proc = subprocess.Popen(
            [exe, *ytdlp.base_args(exe), "--skip-download", "--write-subs", "--sub-langs", "live_chat",
             "-o", str(self.dir / f"chat{self.chat_no}.%(ext)s"), self.url],
            stdout=subprocess.DEVNULL, stderr=open(self.dir / "chat.log", "ab"))

    def poll_capture(self):
        """Keep the recorder and chat running while the stream is live. Returns False when over."""
        rec_dead = self.rec[1].poll() is not None
        if rec_dead:
            if self.runs < 30 and _still_live(self.url, self.browser):
                self.runs += 1
                log(f"{self.name}: feed dropped, reconnecting (#{self.runs})")
                self._start_recorder()
                if self.chat_proc.poll() is not None:
                    self._start_chat()
            else:
                self.ended = True
        elif self.chat_proc.poll() is not None and time.time() - self.chat_restarted > 60:
            self.chat_restarted = time.time()
            self._start_chat()
        return not self.ended

    def stop(self):
        for p in (*self.rec, self.chat_proc):
            if p.poll() is None:
                p.terminate()

    # -- signals -----------------------------------------------------------------------------
    def read_chat(self):
        f = self.chat_file
        if not f.exists() and str(f).endswith(".part"):
            # yt-dlp renames .part when it finishes
            alt = Path(str(f)[:-5])
            if not alt.exists():
                return
            f = alt
        if not f.exists():
            return
        with open(f, "rb") as fh:
            fh.seek(self.chat_pos)
            data = fh.read()
        cut = data.rfind(b"\n")
        if cut < 0:
            return
        self.chat_pos += cut + 1
        for ts, text in _chat_messages(data[:cut].decode(errors="replace").splitlines()):
            self.chat.append((ts, text, _hype(text)))
        horizon = time.time() - 1200
        while self.chat and self.chat[0][0] < horizon:
            self.chat.popleft()

    def segments(self, final=False):
        """[(path, start_epoch, end_epoch)] of segments still on disk, across reconnects."""
        out = []
        for run in sorted(self.seg_dir.glob("run_*")):
            k = int(run.name[4:])
            base = self.run_wall.get(k)
            if base is None:
                continue
            out += [(p, base + s, base + e) for p, s, e in _finished(run, final=final or k < self.runs) if p.exists()]
        return out

    def read_levels(self):
        for path, s, e in self.segments():
            if str(path) in self.level_seen:
                continue
            self.level_seen.add(str(path))
            try:
                lv = C.loudness(C.load_audio(path))
            except Exception:
                lv = []
            for k, db in enumerate(lv):
                self.levels.append((s + k * 0.5, float(db)))
        horizon = time.time() - 1200
        while self.levels and self.levels[0][0] < horizon:
            self.levels.popleft()

    def spike(self, now):
        """(strength, reason, epoch) when the last moments stand out from this stream's baseline."""
        # chat capture starts with a burst of recent messages: need a few minutes of baseline first
        if now - self.last_spike < 90 or len(self.chat) < 30 or now - self.chat_restarted < 180:
            chat_hit = None
        else:
            recent = [c for c in self.chat if c[0] >= now - 12]
            base = [c for c in self.chat if now - 600 <= c[0] < now - 30]
            span = max(min(570, now - (base[0][0] if base else now)), 60)
            rate, base_rate = len(recent) / 12, len(base) / span
            hype, base_hype = sum(c[2] for c in recent) / 12, sum(c[2] for c in base) / span
            r = rate / max(base_rate, 0.2)
            h = hype / max(base_hype, 0.08)
            chat_hit = None
            if (r >= 1.8 and len(recent) >= 8) or (h >= 2.5 and sum(c[2] for c in recent) >= 5):
                chat_hit = (max(r, h), f"chat {len(recent)} msgs/12s = {r:.1f}x normal, hype {h:.1f}x", now - 6)
        loud_hit = None
        if len(self.levels) > 240 and now - self.last_spike >= 90:
            vals = [v for _, v in self.levels]
            med = statistics.median(vals)
            mad = statistics.median(abs(v - med) for v in vals) or 1.0
            tail = list(self.levels)[-60:]           # last ~30 s of finished audio
            for i in range(len(tail) - 3):
                win = [v for _, v in tail[i:i + 4]]
                if min(win) > med + 4.5 * mad and min(win) > -25:
                    loud_hit = ((min(win) - med) / mad / 2, f"loud {min(win):.0f} dB vs {med:.0f} dB usual", tail[i][0])
                    break
        hits = [h for h in (chat_hit, loud_hit) if h]
        if not hits:
            return None
        best = max(hits, key=lambda h: h[0])
        self.last_spike = now
        return best

    def best_moment(self, now, quiet=480):
        """No spike for `quiet` seconds: the liveliest 12 s of chat in that stretch, if it stands out."""
        if now - self.last_spike < quiet or now - self.started < quiet:
            return None
        win = [c for c in self.chat if now - quiet <= c[0] < now - 30]
        if len(win) < 40:
            return None
        avg = len(win) / (quiet - 30) * 12
        best, best_t = 0, None
        for c in win:
            n = sum(1 for x in win if c[0] <= x[0] < c[0] + 12) + sum(x[2] for x in win if c[0] <= x[0] < c[0] + 12)
            if n > best:
                best, best_t = n, c[0] + 6
        self.last_spike = now
        if best_t and best >= 1.4 * avg:
            return (best / max(avg, 1), f"liveliest chat of the last {quiet // 60} min ({best / max(avg, 1):.1f}x)", best_t)
        return None

    def status(self, now):
        last = [c for c in self.chat if c[0] >= now - 120]
        return (f"{self.name}: chat {len(last) / 2:.0f}/min, {len(self.segments())} segments buffered, "
                f"{self.made} clip(s)")

    def prune(self, keep_seconds, pinned):
        """Delete segments older than the buffer unless a pending spike still needs them."""
        cutoff = time.time() - keep_seconds
        for path, s, e in self.segments():
            if e < cutoff and not any(a - 60 <= e and s <= b + 30 for a, b in pinned) and path.exists():
                path.unlink()


FALLBACK_CATS = [("rage", ("😡", "🤬", "mad", "rage", "angry", "tilted", "gussa")),
                 ("strange", ("wtf", "what", "?", "glitch", "bug", "how", "kya")),
                 ("funny", ("lol", "lmao", "😂", "🤣", "💀", "kekw", "haha", "dead"))]
FALLBACK_HOOKS = {"funny": "Chat could NOT stop laughing at this", "strange": "Wait... what just happened here?",
                  "rage": "He was NOT okay after this", "moment": "Chat went crazy at this moment"}


def fallback_verdict(stream, t, why, tr, window, brief):
    """A clip decision without Claude: the lines around the spike, a hook from what chat said."""
    strength = float(why.split("=")[1].split("x")[0]) if "=" in why else 3.0
    if strength < 2.2:
        return None
    segs = tr["segments"]
    start = max(0.0, t - 28)
    end = min(window, t + 8)
    if segs:   # snap to sentence edges so speech isn't cut mid-word
        start = min((x["start"] for x in segs if x["start"] >= start - 3), default=start)
        end = max((x["end"] for x in segs if x["end"] <= end + 3), default=end)
    end = min(max(end, start + brief["min_seconds"]), start + brief["max_seconds"], window)
    msgs = [text for ts, text, _ in stream.chat if stream.started and abs(ts - (t + stream._w0)) <= 15] \
        if hasattr(stream, "_w0") else []
    low = " ".join(msgs).lower()
    cat = max(FALLBACK_CATS, key=lambda c: sum(low.count(k) for k in c[1]))
    cat = cat[0] if sum(low.count(k) for k in cat[1]) else "moment"
    top = [m for m in msgs if 3 <= len(m) <= 40][:3]
    caption = (f"Chat: \"{top[0]}\" " if top else "") + "What would you have done here?"
    return {"keep": True, "category": f"unreviewed-{cat}", "start": start, "end": end,
            "score": min(40 + strength * 5, 70), "hook": FALLBACK_HOOKS.get(cat, FALLBACK_HOOKS["moment"]),
            "caption": caption, "hashtags": ["#gta6", "#gta6gameplay", f"#{C.slug(stream.name, 20).replace('-', '')}"],
            "what_happened": f"Saved without Claude review: {why}"}


def judge(stream, t, why, words_tr, frames, lo, hi, model=None, w0=0.0):
    """t is seconds into the window; w0 is the window's start on the wall clock (chat time)."""
    lines = "\n".join(f"[{s['start']:.1f}-{s['end']:.1f}] {s['text']}" for s in words_tr["segments"]) or "(no speech)"
    chat = "\n".join(f"[{ts - w0:.0f}s] {text}" for ts, text, _ in stream.chat
                     if w0 + t - 25 <= ts <= w0 + t + 12)[-3000:] or "(none)"
    prompt = JUDGE.format(title=stream.meta["title"], channel=stream.name, viewers=f"{stream.row.get('viewers', 0):,}",
                          t=t, why=why, lines=lines, chat=chat, frames=", ".join(str(f) for f in frames), lo=lo, hi=hi)
    if model:
        return C._parse_json(C._claude_cli(prompt, model, images=frames))
    err = None
    for m in ("haiku", "sonnet"):   # cheapest first: fewer usage-limit hits
        try:
            return C._parse_json(C._claude_cli(prompt, m, images=frames))
        except Exception as exc:
            err = exc
    raise err


def process_spike(stream, t_epoch, why, brief, caption_model, judge_model, script, layout, style, drive):
    """Transcribe + look at the window around a spike, let Claude decide, render, upload."""
    segs = [{"path": str(p), "start": s, "end": e} for p, s, e in stream.segments(final=stream.ended)]
    if not segs:
        log(f"{stream.name}: no footage on disk for the spike")
        return None
    w0 = max(t_epoch - 45, segs[0]["start"])
    w1 = min(t_epoch + 20, segs[-1]["end"])
    if w1 - w0 < brief["min_seconds"]:
        log(f"{stream.name}: only {w1 - w0:.0f}s of footage around the spike")
        return None
    log(f"{stream.name}: judging the moment at {time.strftime('%H:%M:%S', time.localtime(t_epoch))} ({why})")
    input_args, base = _concat_input(segs, w0, w1, stream.dir / "work")
    samples = C.load_audio(None, ["-ss", f"{w0 - base:.2f}", "-t", f"{w1 - w0:.2f}", *input_args])
    lang = stream.row.get("language")
    lang = lang if lang in ("hi", "en") else None
    if lang is None:
        lang, _ = C.detect_language(samples, caption_model)
        stream.row["language"] = lang
    # timeline for this window: seconds since w0
    tr = C.transcribe(samples, caption_model, lang, offset=0.0)
    if script == "auto":
        script = "roman" if lang == "hi" else "native"
    shots = stream.dir / "work" / f"frames_{int(t_epoch)}"
    shots.mkdir(exist_ok=True)
    frames = []
    for k, rel in enumerate((t_epoch - 30, t_epoch - 18, t_epoch - 9, t_epoch - 2)):
        rel = min(max(rel - w0, 0.5), w1 - w0 - 0.5)
        f = shots / f"f{k}.jpg"
        try:
            ff.run(["-ss", f"{rel + w0 - base:.2f}", *input_args, "-frames:v", "1", "-vf", "scale=512:-2", "-q:v", "5", f])
            frames.append(f.resolve())
        except RuntimeError:
            pass
    stream._w0 = w0
    try:
        verdict = judge(stream, t_epoch - w0, why, tr, frames, brief["min_seconds"], brief["max_seconds"], judge_model,
                        w0=w0)
    except Exception as exc:
        # Claude unavailable (usage limit, outage): save the moment anyway, marked for review
        log(f"{stream.name}: Claude couldn't judge ({str(exc)[:120]}); saving it unreviewed")
        verdict = fallback_verdict(stream, t_epoch - w0, why, tr, w1 - w0, brief)
        if verdict is None:
            log(f"{stream.name}: spike too weak to save without Claude")
            return None
    if not verdict.get("keep"):
        log(f"{stream.name}: spike at {time.strftime('%H:%M:%S', time.localtime(t_epoch))} skipped "
            f"({verdict.get('what_happened') or verdict.get('category') or 'not clip-worthy'})")
        return None
    s, e = float(verdict.get("start", 0)), float(verdict.get("end", 0))
    s, e = max(s, 0.0), min(max(e, s + brief["min_seconds"]), w1 - w0)
    if e - s > brief["max_seconds"]:
        e = s + brief["max_seconds"]
    if e - s < brief["min_seconds"] * 0.7 or verdict.get("score", 0) < brief.get("min_score", 0):
        log(f"{stream.name}: '{verdict.get('hook')}' too short or weak (score {verdict.get('score')})")
        return None
    cat = (verdict.get("category") or "moment").lower()
    c = {"start": s, "end": e, "score": float(verdict.get("score") or 0), "llm": verdict.get("score"),
         "heuristic": None, "title": verdict.get("hook"), "caption": verdict.get("caption"),
         "hashtags": verdict.get("hashtags") or ["#gta6"], "reason": verdict.get("what_happened"),
         "why": {"trigger": why, "category": cat}, "category": cat}
    c["text"] = C.window_text(tr, s, e)
    stream.made += 1
    d = stream.dir / "clips" / f"{stream.made:02d}_{cat}_{C.slug(C.to_hinglish(c['title'] or cat), 36)}"
    # render from the window cut: re-use the concat input, shifted so window time 0 = w0
    v = next(x for x in ff.probe(segs[-1]["path"])["streams"] if x["codec_type"] == "video")
    facts = C.render_clip(input_args, int(v["width"]), int(v["height"]), c, tr, d, brief, script, style, layout,
                          base=base - w0)
    rec = C.write_post_files(d, c, facts, stream.meta, brief, lang, script, c["text"])
    rec["category"] = cat
    rec["problems"] = C.gate(c, facts, brief, c["text"])
    (d / "clip.json").write_text(json.dumps(rec, indent=1, ensure_ascii=False), encoding="utf-8")
    log(f"{stream.name}: CLIP [{cat}] score {c['score']:.0f} '{c['title']}' ({facts['seconds']:.0f}s, {facts['layout']})")
    if drive:
        from . import drive as gdrive
        batch = ([], [(d, rec)]) if rec["problems"] else ([(d, rec)], [])
        gdrive.publish(stream.dir, stream.meta, *batch)
    return d


def watch(topic, top=6, urls=(), brief=None, out_root="content/clips/live", seg_seconds=30, quality="720p",
          buffer_minutes=8, caption_model="small", judge_model=None, script="auto", layout="auto", style="pop",
          drive=True, refresh_minutes=10, min_free_gb=0.45, max_hours=12.0, browser=None):
    """Watch the `top` most-watched live streams about `topic` (plus `urls`) and clip their spikes."""
    from . import discover
    brief = brief or C.load_brief(min_seconds=12, max_seconds=59, min_score=55)
    root = Path(out_root)
    root.mkdir(parents=True, exist_ok=True)
    streams, done = {}, set()
    queue, lock = [], threading.Lock()
    pinned = collections.defaultdict(list)
    started = time.time()
    last_refresh = 0.0

    def worker():
        while True:
            with lock:
                job = max(queue, key=lambda j: j[0]) if queue else None
                if job:
                    queue.remove(job)
            if not job:
                time.sleep(2)
                continue
            strength, st, t, why = job
            st.judged = [x for x in getattr(st, "judged", []) if x > time.time() - 3600]
            if len(st.judged) >= JUDGE_BUDGET:
                log(f"{st.name}: hourly Claude budget used ({JUDGE_BUDGET}); skipping a {strength:.1f}x spike")
                continue
            st.judged.append(time.time())
            # wait until the recording covers 20 s after the spike (a spike can come before the
            # first segment is even finished)
            deadline = time.time() + 240
            while not st.ended and time.time() < deadline:
                segs = st.segments()
                if segs and segs[-1][2] >= t + 20:
                    break
                time.sleep(3)
            if time.time() - t > 900:
                log(f"{st.name}: spike too old, footage gone")
                continue
            try:
                process_spike(st, t, why, brief, caption_model, judge_model, script, layout, style, drive)
            except Exception as exc:
                log(f"{st.name}: spike failed: {str(exc)[-300:]}")
            finally:
                with lock:
                    if (t - 60, t + 30) in pinned[st.name]:
                        pinned[st.name].remove((t - 60, t + 30))

    threading.Thread(target=worker, daemon=True).start()
    while time.time() - started < max_hours * 3600:
        now = time.time()
        if now - last_refresh > refresh_minutes * 60 and len(streams) < top + len(urls):
            last_refresh = now
            rows = []
            for u in urls:   # pinned streams: real channel name, title and viewers for folders and logs
                info = C.source_info(u, browser) or {}
                if info.get("live_status") not in (None, "is_live"):
                    continue
                rows.append({"url": info.get("webpage_url") or u, "id": info.get("id") or u,
                             "channel": info.get("channel") or info.get("uploader") or u.rstrip("/").split("/")[-1],
                             "viewers": info.get("concurrent_view_count") or 0, "title": info.get("title") or u,
                             "language": info.get("language")})
            if top > 0:
                try:
                    rows += discover.youtube_live(topic, top=top * 2)
                except Exception as exc:
                    log(f"discovery failed: {exc}")
            (root / "live_ranking.json").write_text(json.dumps(rows, indent=1, ensure_ascii=False))
            for row in rows:
                key = row.get("channel") or row["id"]
                if key in streams or key in done or len(streams) >= top + len(urls):
                    continue
                # a 720p buffer is ~40 MB per minute per stream
                if free_gb(root) < min_free_gb + 0.04 * buffer_minutes * (len(streams) + 1):
                    log(f"not enough free disk for another stream ({free_gb(root):.1f} GB free)")
                    break
                log(f"watching {key} ({row.get('viewers', 0):,} live): {row['url']}")
                streams[key] = Stream(row, root, seg_seconds, quality, browser)
        for key, st in list(streams.items()):
            if not st.poll_capture():
                log(f"{key}: stream over ({st.made} clips)")
                st.stop()
                done.add(key)
                del streams[key]
                last_refresh = 0.0
                continue
            st.read_chat()
            st.read_levels()
            hit = st.spike(now) or st.best_moment(now)
            if now - getattr(st, "last_status", 0) > 120:
                st.last_status = now
                log(st.status(now))
            if hit:
                strength, why, t = hit
                log(f"{key}: SPIKE {why}")
                with lock:
                    queue.append((strength, st, t, why))
                    pinned[key].append((t - 60, t + 30))
            st.prune(buffer_minutes * 60, pinned[key])
        if free_gb(root) < min_free_gb:
            log(f"disk almost full ({free_gb(root):.2f} GB): trimming buffers to 3 min")
            for key, st in streams.items():
                st.prune(180, pinned[key])
        time.sleep(8)
    for st in streams.values():
        st.stop()


def clip_best_now(stream_dir, row, brief, caption_model="small", tries=3, drive=True, out_dir=None):
    """One clip from what a running watcher has recorded so far: the moments chat reacted to
    most, best first, until Claude accepts one (or the no-Claude fallback saves it).
    Reads the watcher's segments and chat from disk; copies the needed footage first so the
    watcher's rolling buffer can't delete it mid-render."""
    import glob
    stream_dir = Path(stream_dir)
    run = sorted(stream_dir.glob("segments/run_*"))[-1]
    rows = [r for r in _finished(run) if r[0].exists()]
    if len(rows) < 2:
        log(f"{row['channel']}: not enough footage yet")
        return None
    # wall clock of the run: the last listed segment finished when its file was last written
    offset = rows[-1][0].stat().st_mtime - rows[-1][2]
    segs = [(p, s + offset, e + offset) for p, s, e in rows]
    chat = []
    for f in sorted(glob.glob(str(stream_dir / "chat*.live_chat.json*")) + glob.glob(str(stream_dir / "chat*.twitch.jsonl"))):
        if "-Frag" in f:
            continue
        chat += [(ts, text, _hype(text)) for ts, text in _chat_messages(Path(f).read_text(errors="replace").splitlines())]
    lo, hi = segs[0][1] + 45, segs[-1][2] - 20
    cand = []
    for ts, _, _ in chat:
        if lo <= ts <= hi:
            win = [c for c in chat if ts <= c[0] < ts + 12]
            cand.append((len(win) + 2 * sum(c[2] for c in win), ts + 6))
    cand.sort(reverse=True)
    picked = []
    for score, t in cand:   # distinct moments, 40 s apart
        if all(abs(t - p) > 40 for _, p in picked):
            picked.append((score, t))
        if len(picked) >= tries:
            break
    if not picked:
        log(f"{row['channel']}: no chat inside the buffered footage yet")
        return None
    base_rate = len([c for c in chat if lo <= c[0] <= hi]) / max(hi - lo, 1) * 12
    out = Path(out_dir or stream_dir.parent.parent / "now") / C.slug(row["channel"], 30)
    (out / "work").mkdir(parents=True, exist_ok=True)
    keep = out / "footage"
    keep.mkdir(exist_ok=True)
    local = []
    for p, s, e in segs:   # copy only footage near the picked moments
        if any(s - 30 <= t + 25 and e + 30 >= t - 50 for _, t in picked):
            dst = keep / p.name
            if not dst.exists():
                shutil.copy2(p, dst)
            local.append((dst, s, e))

    class Snap:
        pass
    st = Snap()
    st.name, st.row, st.dir, st.made, st.ended, st.started = row["channel"], row, out, 0, True, time.time()
    st.chat = collections.deque(chat)
    st.meta = {"title": row.get("title"), "uploader": row["channel"], "url": row.get("url"), "id": row.get("id"),
               "offset": 0.0, "upload_date": time.strftime("%Y%m%d")}
    st.segments = lambda final=False: local
    for score, t in picked:
        why = f"most reacted moment in chat = {score / max(base_rate, 1):.1f}x normal"
        d = process_spike(st, t, why, brief, caption_model, None, "auto", "auto", "pop", drive)
        if d:
            shutil.rmtree(keep, ignore_errors=True)
            return d
    shutil.rmtree(keep, ignore_errors=True)
    return None
