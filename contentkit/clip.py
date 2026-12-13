"""Long video, VOD or stream -> ranked, captioned, publish-ready vertical clips.

    source (URL or file)
      -> ingest      yt-dlp (self-healing) + metadata: title, channel, YouTube "most replayed"
                     heatmap, chapters; chat replay (YouTube live_chat / Twitch rechat)
      -> transcribe  faster-whisper, word timestamps, Hindi/English/Hinglish (cached)
      -> signals     loudness peaks, chat-rate spikes, heatmap, hype words, speech density
      -> candidates  sentence-aligned windows of the brief's length (default 20-59 s)
      -> rank        heuristic score; Claude re-ranks transcript chunks in parallel and writes
                     the hook, title, caption and hashtags (claude CLI or Anthropic API)
      -> render      9:16 1080x1920: face-tracked crop / facecam-over-gameplay stack /
                     blurred fit; word-by-word captions; hook title; credit; -14 LUFS
      -> gate        campaign brief rules (length, credit, disclosure, banned words ...)
      -> deliver     clip.mp4 + cover.jpg + captions.srt + post.txt (per platform) + clip.json,
                     pushed to Google Drive (drive.py) and logged in the Drive index

Everything is cached per job in content/clips/<job>/, so re-running with other options
(more clips, another layout, a brief) skips the download and transcription.
"""
import concurrent.futures as cf
import json
import math
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

import numpy as np

from . import ff, ytdlp
from .fonts import FONT_DIR
from .translit import has_devanagari, to_hinglish

W, H, FPS = 1080, 1920, 30
SR = 16000
OUT_ROOT = Path("content/clips")

# Default rules. A campaign brief (YAML) overrides any of these; see load_brief().
DEFAULT_BRIEF = {
    "name": None,
    "min_seconds": 20, "max_seconds": 59, "target_seconds": 35,
    "credit": None,                 # e.g. "@streamer": burned on screen + in every caption, verbatim
    "credit_on_screen": True,
    "hashtags_required": [],        # put first, verbatim
    "hashtags_max": 5,
    "disclosure": False,            # "#ad" first in the caption + small on-screen "Ad"
    "captions": True,               # burned-in word captions (marketplaces expect them)
    "banned_words": [],             # clips whose transcript/title contain these are rejected
    "platforms": ["youtube", "tiktok", "instagram", "facebook"],
    "min_score": 0,
    "avoid": [],                    # source ranges never to use, e.g. ["13:58-15:09", "29:50-end"] (ads, endings)
    "caption_cta": None,            # line put under every caption verbatim, e.g. "Full movie on YouTube: <title>"
    "notes": None,                  # campaign context for Claude's picks (no spoilers, what scenes work, ...)
    "layout": None,                 # default layout for this brief: auto track stack fit zoom center
    "zoom": 1.7,                    # zoom layout: picture at 170% of full-width, over the same video blurred
    "caption_style": None,          # pop clean boxed serif punch (default pop)
    "hook_style": None,             # plate (one white plate, top) | lines (white box per line, on the picture's top edge)
    "disclosure_on_screen": True,   # the small on-screen "Ad" (caption #ad is always kept when disclosure is on)
    "watermark": None,              # full-frame 1080x1920 PNG a campaign requires on screen, laid over as placed
    "hook_words": None,             # hook length asked of Claude, e.g. "8-14" for sentence hooks (default "3-8")
    "hook_size": None,              # hook font size as a fraction of the frame width (lines: 0.08, plate: 0.062)
    "crop": None,                   # use only this part of the source, [x0, y0, x1, y1] as 0-1 fractions: re-editing a
                                    # finished vertical edit keeps its picture band and drops its old hook/subtitles
}

HYPE = {
    "en": ["no way", "oh my god", "omg", "what the", "let's go", "lets go", "bro", "insane", "crazy", "wtf",
           "clip that", "clip it", "hahaha", "haha", "lol", "lmao", "are you serious", "holy", "wait what",
           "dude", "unbelievable", "never", "secret", "truth", "money", "first time"],
    "hi": ["bhai", "kya", "pagal", "arre", "oye", "yaar", "kasam", "sach", "mazaa", "maza", "gazab", "bawaal",
           "kamaal", "bakwas", "chal", "dekho", "suno", "भाई", "क्या", "पागल", "अरे", "यार", "कसम", "सच",
           "मज़ा", "गज़ब", "बवाल", "कमाल", "देखो", "सुनो"],
    "chat": ["lol", "lmao", "kekw", "omegalul", "pog", "poggers", "😂", "🤣", "💀", "🔥", "w", "clip",
             "hahaha", "xd", "op", "bhai", "😭", "insane", "no way"],
}


def log(msg):
    print(f"[clip] {msg}", flush=True)


def slug(text, n=48):
    s = re.sub(r"[^\wऀ-ॿ]+", "-", (text or "clip").lower()).strip("-")
    return s[:n].strip("-") or "clip"


# --- campaign brief ------------------------------------------------------------------

def _secs(t):
    if isinstance(t, (int, float)):
        return float(t)
    t = str(t).strip().lower()
    if t in ("end", "the end", ""):
        return math.inf
    out = 0.0
    for part in t.split(":"):
        out = out * 60 + float(part)
    return out


def avoid_ranges(brief):
    """brief["avoid"] -> [(start_s, end_s)]; items are "mm:ss-mm:ss", "h:mm:ss-end" or [start, end] seconds."""
    out = []
    for item in brief.get("avoid") or []:
        a, b = (item.split("-", 1) if isinstance(item, str) else item)
        out.append((_secs(a), _secs(b)))
    return out


def _clear(c, ranges, offset=0.0):
    s, e = c["start"] + offset, c["end"] + offset
    return all(e <= a or s >= b for a, b in ranges)


def load_brief(path=None, **overrides):
    import yaml
    brief = dict(DEFAULT_BRIEF)
    if path:
        brief.update(yaml.safe_load(Path(path).read_text()) or {})
    brief.update({k: v for k, v in overrides.items() if v is not None})
    if brief.get("watermark"):   # a campaign's required watermark PNG: next to the brief, else from the cwd
        wm = Path(brief["watermark"]).expanduser()
        if not wm.is_absolute() and path and (Path(path).parent / wm).exists():
            wm = Path(path).parent / wm
        if not wm.exists():
            raise SystemExit(f"brief: watermark {brief['watermark']} not found")
        brief["watermark"] = str(wm.resolve())
    if brief["max_seconds"] < brief["min_seconds"]:
        raise SystemExit("brief: max_seconds is below min_seconds")
    brief["target_seconds"] = min(max(brief.get("target_seconds") or 35, brief["min_seconds"]), brief["max_seconds"])
    return brief


# --- ingest ----------------------------------------------------------------------------

def source_info(url, browser=None):
    args = ["-J", "--no-playlist", "--skip-download"]
    if browser:
        args += ["--cookies-from-browser", browser]
    proc = ytdlp.run(args, url)
    if proc.returncode != 0 or not proc.stdout.strip():
        log(f"no metadata ({getattr(proc, 'error', 'yt-dlp failed')})")
        return {}
    return json.loads(proc.stdout)


def fetch_chat(url, dest, browser=None):
    """Chat replay for YouTube streams (live_chat) and Twitch VODs (rechat), best effort."""
    dest.mkdir(parents=True, exist_ok=True)
    found = sorted(dest.glob("chat*.json"))
    if found:
        return found[0]
    args = ["--skip-download", "--no-simulate", "--print", "id", "--write-subs", "--sub-langs", "live_chat,rechat",
            "-o", str(dest / "chat.%(ext)s")]
    if browser:
        args += ["--cookies-from-browser", browser]
    log("downloading chat replay (long streams take a few minutes; --no-chat skips it)...")
    ytdlp.run(args, url)
    found = sorted(dest.glob("chat*.json"))
    return found[0] if found else None


def _runs_text(runs):
    return "".join(r.get("text") or (r.get("emoji", {}).get("shortcuts") or [""])[0] for r in runs or [])


def chat_messages(path):
    """[(seconds, text)] from a yt-dlp chat file (YouTube jsonl or Twitch json)."""
    if not path or not Path(path).exists():
        return []
    raw = Path(path).read_text(errors="replace")
    out = []
    try:  # Twitch rechat: one JSON document
        data = json.loads(raw)
        items = data.get("comments", data if isinstance(data, list) else [])
        for c in items:
            t = c.get("content_offset_seconds")
            msg = c.get("message", {})
            text = msg.get("body") or "".join(f.get("text", "") for f in msg.get("fragments", []))
            if t is not None:
                out.append((float(t), text))
        return out
    except (json.JSONDecodeError, AttributeError):
        pass
    for line in raw.splitlines():  # YouTube live_chat: JSON lines
        try:
            j = json.loads(line)
        except json.JSONDecodeError:
            continue
        act = j.get("replayChatItemAction", {})
        off = act.get("videoOffsetTimeMsec")
        if off is None:
            continue
        for a in act.get("actions", []):
            item = a.get("addChatItemAction", {}).get("item", {})
            r = item.get("liveChatTextMessageRenderer") or item.get("liveChatPaidMessageRenderer")
            if r:
                out.append((int(off) / 1000, _runs_text(r.get("message", {}).get("runs"))))
    return out


def ingest(source, job_dir, browser=None, section=None, chat=True):
    """Local file or URL -> (video path, meta dict, chat messages)."""
    src = Path(source).expanduser()
    if src.exists():
        meta = {"title": src.stem, "uploader": None, "url": None, "id": src.stem}
        return src.resolve(), meta, []
    from .fetch import download
    src_dir = job_dir / "source"
    info_file = job_dir / "source_info.json"
    if info_file.exists():
        info = json.loads(info_file.read_text())
    else:
        info = source_info(source, browser)
        keep = {k: info.get(k) for k in ("id", "title", "uploader", "channel", "channel_id", "duration",
                                         "webpage_url", "extractor", "language", "heatmap", "chapters",
                                         "live_status", "upload_date", "tags")}
        job_dir.mkdir(parents=True, exist_ok=True)
        info_file.write_text(json.dumps(keep, indent=1, ensure_ascii=False))
        info = keep
    videos = [p for p in src_dir.glob("*.mp4")] if src_dir.exists() else []
    if videos:
        path = videos[0]
    else:
        start = end = None
        if section:
            start, end = section.split("-")
        log(f"downloading {info.get('title') or source} ...")
        path, _ = download(source, out_dir=src_dir, browser=browser, start=start, end=end)
    meta = {"title": info.get("title") or Path(path).stem, "uploader": info.get("channel") or info.get("uploader"),
            "url": info.get("webpage_url") or source, "id": info.get("id") or Path(path).stem,
            "heatmap": info.get("heatmap") or [], "chapters": info.get("chapters") or [],
            "upload_date": info.get("upload_date"), "offset": float(section.split("-")[0]) if section else 0.0}
    msgs = []
    if chat and any(k in (info.get("extractor") or "").lower() for k in ("youtube", "twitch")):
        msgs = chat_messages(fetch_chat(source, job_dir / "chat", browser))
        if section:
            a, b = (float(x) for x in section.split("-"))
            msgs = [(t - a, m) for t, m in msgs if a <= t <= b]
        log(f"chat replay: {len(msgs)} messages" if msgs else "no chat replay")
    return Path(path), meta, msgs


# --- audio + transcription ---------------------------------------------------------------

def load_audio(src, input_args=None):
    """Mono 16 kHz int16 samples via ffmpeg (PyAV in faster-whisper breaks on some `av` builds)."""
    args = input_args or ["-i", str(src)]
    pcm = subprocess.run(["ffmpeg", "-v", "error", *args, "-vn", "-f", "s16le", "-ac", "1", "-ar", str(SR), "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(pcm, np.int16)


def loudness(samples, hop=0.5):
    """RMS level in dB per `hop` seconds."""
    n = int(SR * hop)
    usable = len(samples) // n * n
    if not usable:
        return np.zeros(1)
    frames = samples[:usable].astype(np.float32).reshape(-1, n) / 32768
    return 20 * np.log10(np.sqrt((frames ** 2).mean(axis=1)) + 1e-5)


_MODELS = {}


def whisper(model):
    if model not in _MODELS:
        try:
            from faster_whisper import WhisperModel
        except ImportError:
            raise SystemExit("clipping needs faster-whisper: pip install 'contentkit[captions]'")
        log(f"loading whisper model '{model}' (first use downloads it)...")
        # CONTENTKIT_THREADS: when several streams run at once, each gets its share of the CPU
        threads = int(os.environ.get("CONTENTKIT_THREADS") or os.cpu_count() or 4)
        _MODELS[model] = WhisperModel(model, device="cpu", compute_type="int8", cpu_threads=threads)
    return _MODELS[model]


def pick_model(model, language):
    if model and model != "auto":
        return model
    # Hindi needs the big multilingual model to be usable; small is fine (and 6x faster) for English
    return "large-v3-turbo" if language == "hi" else "small"


def detect_language(samples, model="small"):
    audio = samples[: SR * 60].astype(np.float32) / 32768
    lang, prob, _ = whisper(model).detect_language(audio)
    # Whisper often labels spoken Hindi as Urdu: same spoken language, different script
    return ("hi" if lang == "ur" else lang), prob


def transcribe(samples, model, language, offset=0.0):
    """-> {"language", "segments": [{"start", "end", "text", "words": [[s, e, w], ...]}]}"""
    audio = samples.astype(np.float32) / 32768
    prompt = "भाई, क्या बात है! Okay guys, let's go." if language == "hi" else None
    segs, info = whisper(model).transcribe(audio, language=language, word_timestamps=True, vad_filter=True,
                                           vad_parameters={"min_silence_duration_ms": 500},
                                           initial_prompt=prompt, condition_on_previous_text=False)
    out, last_log = [], time.time()
    total = len(audio) / SR
    for s in segs:
        words = [[round(w.start + offset, 2), round(w.end + offset, 2), w.word.strip()] for w in (s.words or [])
                 if w.word.strip()]
        if not words:
            continue
        out.append({"start": words[0][0], "end": words[-1][1], "text": s.text.strip(), "words": words})
        if time.time() - last_log > 20:
            log(f"  transcribed {s.end / 60:.1f} / {total / 60:.1f} min")
            last_log = time.time()
    return {"language": info.language if language is None else language, "segments": out}


# --- signals + candidates ------------------------------------------------------------------

def _z(x):
    x = np.asarray(x, float)
    sd = x.std()
    return (x - x.mean()) / sd if sd > 1e-9 else np.zeros_like(x)


def _smooth(x, k):
    if k <= 1 or len(x) < k:
        return np.asarray(x, float)
    return np.convolve(x, np.ones(k) / k, mode="same")


def build_signals(duration, level_db, transcript, chat=(), heatmap=(), offset=0.0):
    """Per-second arrays: loudness z, chat-rate z, chat hype, heatmap (0-1), hype-word hits."""
    n = int(math.ceil(duration)) + 1
    lvl = np.interp(np.arange(n), np.arange(len(level_db)) * 0.5, level_db)
    speech = lvl > np.percentile(lvl, 20)
    loud = _z(_smooth(lvl, 3))
    chat_rate = np.zeros(n)
    chat_hype = np.zeros(n)
    for t, text in chat:
        i = int(t)
        if 0 <= i < n:
            chat_rate[i] += 1
            low = (text or "").lower()
            chat_hype[i] += sum(1 for k in HYPE["chat"] if (k in low.split() if len(k) < 3 else k in low))
    chat_z = _z(_smooth(chat_rate, 10)) if chat_rate.sum() > 20 else np.zeros(n)
    hype_z = _z(_smooth(chat_hype, 10)) if chat_hype.sum() > 5 else np.zeros(n)
    heat = np.zeros(n)
    for h in heatmap or []:
        a, b = int(h["start_time"] - offset), int(h["end_time"] - offset)
        heat[max(a, 0):max(min(b, n), 0)] = h.get("value", 0)
    words = np.zeros(n)
    hype_words = np.zeros(n)
    keys = HYPE["en"] + HYPE["hi"]
    single = {k for k in keys if " " not in k}
    for seg in transcript["segments"]:
        for s, e, w in seg["words"]:
            i = int(s)
            if 0 <= i < n:
                words[i] += 1
                low = w.lower().strip(".,!?।")
                hype_words[i] += low in single
        low = seg["text"].lower()
        i = int(seg["start"])
        if 0 <= i < n:
            hype_words[i] += sum(1 for k in keys if " " in k and k in low)
    return {"n": n, "loud": loud, "speech": speech.astype(float), "chat": chat_z, "chat_hype": hype_z,
            "heat": heat, "words": words, "hype": hype_words}


def _csum(a):
    return np.concatenate([[0], np.cumsum(a)])


def score_window(sig, cs, s, e, text_first, text_last):
    """Heuristic virality score 0-100 for [s, e] with a breakdown of why."""
    a, b = int(s), max(int(e), int(s) + 1)
    b = min(b, sig["n"])
    span = max(b - a, 1)
    mean = lambda k, x0=a, x1=b: (cs[k][x1] - cs[k][x0]) / max(x1 - x0, 1)
    loud_seg = sig["loud"][a:b]
    peak = float(np.max(_smooth(loud_seg, 3))) if len(loud_seg) else 0.0
    top = float(np.mean(np.sort(loud_seg)[-max(1, span // 5):])) if len(loud_seg) else 0.0
    react_end = min(b + 15, sig["n"])            # chat reacts 5-15 s after the moment
    chat = float(np.max(sig["chat"][a:react_end])) if react_end > a else 0.0
    chat_hype = float(np.max(sig["chat_hype"][a:react_end])) if react_end > a else 0.0
    heat = mean("heat")
    wps = mean("words")
    dead = span - (cs["speech"][b] - cs["speech"][a])
    hype = cs["hype"][b] - cs["hype"][a]
    hook = 1.0 if re.search(r"[?!]|\b(you|why|how|what|never|secret|kya|kyun|kaise|bhai)\b|क्या|क्यों|कैसे",
                            text_first.lower()) else 0.0
    ends_clean = 1.0 if re.search(r"[.!?।]\s*$", text_last) else 0.0
    parts = {
        "peak": 0.9 * peak, "loud": 0.5 * top, "chat": 1.2 * max(chat, 0), "chat_hype": 0.6 * max(chat_hype, 0),
        "heatmap": 2.5 * heat, "talk": 0.35 * min(wps, 4) - 0.6, "hype_words": 0.25 * min(hype, 6),
        "hook": 0.45 * hook, "clean_end": 0.3 * ends_clean, "dead_air": -0.12 * max(dead - 3, 0),
    }
    raw = sum(parts.values())
    return round(100 / (1 + math.exp(-(raw - 1.2) / 1.1)), 1), {k: round(v, 2) for k, v in parts.items()}


def cumsums(sig):
    return {k: _csum(sig[k]) for k in ("heat", "words", "speech", "hype")}


def candidates(transcript, sig, brief, t_min=0.0, t_max=None, end_after=None):
    """Sentence-aligned windows within the brief's length range, scored."""
    segs = transcript["segments"]
    cs = cumsums(sig)
    lo, hi, target = brief["min_seconds"], brief["max_seconds"], brief["target_seconds"]
    out = []
    for i, first in enumerate(segs):
        if first["start"] < t_min or (t_max and first["start"] > t_max):
            continue
        ends = []
        for j in range(i, len(segs)):
            d = segs[j]["end"] - first["start"]
            if d > hi:
                break
            if d >= lo:
                ends.append(j)
        if not ends:
            continue
        picks = {ends[0], ends[-1], min(ends, key=lambda j: abs(segs[j]["end"] - first["start"] - target))}
        for j in picks:
            s, e = first["start"], segs[j]["end"]
            if end_after is not None and e <= end_after:
                continue
            sc, why = score_window(sig, cs, s, e, first["text"], segs[j]["text"])
            out.append({"start": s, "end": e, "i": i, "j": j, "score": sc, "heuristic": sc, "why": why})
    return out


def pick(cands, n, min_score=0, taken=(), gap=2.0):
    """Best non-overlapping windows."""
    chosen = list(taken)
    out = []
    for c in sorted(cands, key=lambda c: -c["score"]):
        if c["score"] < min_score or len(out) >= n:
            continue
        if any(c["start"] < t["end"] + gap and c["end"] > t["start"] - gap for t in chosen):
            continue
        chosen.append(c)
        out.append(c)
    return sorted(out, key=lambda c: c["start"])


def window_text(transcript, s, e):
    return " ".join(seg["text"] for seg in transcript["segments"] if seg["start"] >= s - 0.01 and seg["end"] <= e + 0.01)


# --- Claude ranking -------------------------------------------------------------------------

PROMPT = """You pick viral short-form clips (YouTube Shorts, TikTok, Instagram Reels, Facebook Reels) from a livestream/video transcript. You are an expert clipper for {lang_name} creators.

Source: "{title}" by {channel}.
{notes}Transcript lines are "[start-end] text" in seconds. Machine signals (loudness peaks, chat spikes, most-replayed) for this part: {hints}

Choose up to {k} clips from THIS part. Rules:
- Each clip is {lo}-{hi} seconds, starts at a line's start time and ends at a line's end time (copy the numbers exactly).
- Self-contained: a viewer with no context understands it. The first 2 seconds must hook (a strong line, a reaction, a question, conflict) - start late rather than on filler.
- Ends on the payoff (punchline, reveal, reaction), not mid-thought.
- Prefer: funny moments, rage/hype reactions, hot takes, surprising stories, clutch gameplay moments, useful one-liners, emotional moments, drama.
- Skip: intros, "wait for chat", sponsor reads, ads, giveaways, dead air, technical issues, anything that needs the previous 5 minutes.
- Score 0-100 = honest chance this clip performs on short-form. Return fewer clips rather than weak ones.
- title: {hook_words} word on-screen hook, punchy, no clickbait lies{script_rule}. Wrap its one key word in *asterisks* (shown in colour), e.g. "Five people. One is *not* human."
- caption: one line of context + a genuine question to the viewer (no "tag a friend", no "comment YES"){script_rule}.
- hashtags: 3-5 specific ones (topic, game, creator niche, language), no generic #viral #fyp spam.

Return ONLY JSON, no prose:
{{"clips": [{{"start": 0.0, "end": 0.0, "score": 0, "title": "", "caption": "", "hashtags": ["#a"], "why": ""}}]}}

TRANSCRIPT:
{lines}"""


LIMIT_WORDS = ("out of usage", "usage limit", "rate limit", "limit reached", "credits")


def _claude_cli(prompt, model=None, images=(), system="You are a precise short-form video editor. Answer with JSON only.",
                json_reply=True, timeout=600):
    """One headless Claude Code call (uses the logged-in account). Without a model it tries
    sonnet, then haiku when the account hits a usage limit. images: files Claude may Read."""
    exe = shutil.which("claude")
    if not exe:
        raise RuntimeError("claude CLI not found")
    err = "no model worked"
    for m in ([model] if model else ["sonnet", "haiku"]):
        cmd = [exe, "-p", "--output-format", "text", "--no-session-persistence", "--setting-sources", "",
               "--system-prompt", system, "--model", m]
        if images:
            dirs = sorted({str(Path(i).resolve().parent) for i in images})
            cmd += ["--tools", "Read", "--allowedTools", "Read", "--add-dir", *dirs]
        else:
            cmd += ["--tools", ""]
        proc = subprocess.run(cmd, input=prompt, capture_output=True, text=True, timeout=timeout)
        out = (proc.stdout or "") + (proc.stderr or "")
        if proc.returncode == 0 and ("{" in proc.stdout or not json_reply) and proc.stdout.strip() and not any(w in proc.stdout.lower()[:200] for w in LIMIT_WORDS):
            return proc.stdout
        err = out.strip()[-300:]
        if not any(w in out.lower() for w in LIMIT_WORDS):
            break
        log(f"  Claude {m} hit a usage limit; trying the next model")
    raise RuntimeError(err)


def _claude_api(prompt, model=None):
    import anthropic
    client = anthropic.Anthropic()
    resp = client.beta.messages.create(
        model=model or "claude-opus-5-5", max_tokens=16000,
        betas=["server-side-fallback-2026-07-01"], fallbacks="default",
        output_config={"effort": "medium"},
        messages=[{"role": "user", "content": prompt}])
    if resp.stop_reason == "refusal":
        raise RuntimeError("model declined this chunk")
    return "".join(b.text for b in resp.content if b.type == "text")


def llm_backend(name):
    if name == "none":
        return None
    if name in ("auto", "api"):
        try:
            import anthropic  # noqa: F401
            if os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN") or name == "api":
                return "api"
        except ImportError:
            if name == "api":
                raise SystemExit("--llm api needs: pip install anthropic (and ANTHROPIC_API_KEY or `ant auth login`)")
    if name in ("auto", "claude") and shutil.which("claude"):
        return "claude"
    if name == "claude":
        raise SystemExit("--llm claude needs the Claude Code CLI on PATH")
    return None


def _parse_json(text):
    """The first JSON object in a reply that carries "clips" (replies can add prose or a second object after it)."""
    dec, first = json.JSONDecoder(), None
    for m in re.finditer(r"\{", text):
        try:
            obj, _ = dec.raw_decode(text, m.start())
        except ValueError:
            continue
        if isinstance(obj, dict):
            if "clips" in obj:
                return obj
            first = first or obj
    if first is None:
        raise ValueError("no JSON in reply")
    return first


def llm_rank(transcript, sig, meta, brief, backend, model=None, workers=3, chunk_s=900, per_chunk=4,
             t_min=0.0, end_after=None, script="roman"):
    """Ask Claude for the best clips, chunk by chunk, in parallel. Returns candidate dicts."""
    segs = [s for s in transcript["segments"] if s["start"] >= t_min]
    if not segs:
        return [], []
    lang = transcript.get("language") or "en"
    lang_name = {"hi": "Hindi/Hinglish", "en": "English"}.get(lang, lang)
    script_rule = ""
    if lang == "hi":
        script_rule = (", in Roman Hinglish (e.g. 'Bhai ne kya kar diya')" if script == "roman"
                       else ", in Hindi (Devanagari)")
    chunks, cur, start = [], [], segs[0]["start"]
    for s in segs:
        if cur and s["end"] - start > chunk_s:
            chunks.append(cur)
            # overlap one minute so a moment on the border isn't lost
            cur = [x for x in cur if x["start"] >= s["start"] - 60]
            start = cur[0]["start"] if cur else s["start"]
        cur.append(s)
    if cur:
        chunks.append(cur)
    cs = cumsums(sig)

    def hints(ch):
        a, b = int(ch[0]["start"]), int(ch[-1]["end"])
        out = []
        for key, label in (("loud", "loud"), ("chat", "chat spike"), ("heat", "most replayed")):
            arr = sig[key][a:b]
            if len(arr) and arr.max() > (1.5 if key != "heat" else 0.5):
                for k in np.argsort(arr)[-3:][::-1]:
                    out.append(f"{label} at {a + int(k)}s")
        return ", ".join(out) or "none"

    def run(ch):
        lines = "\n".join(f"[{s['start']:.1f}-{s['end']:.1f}] {s['text']}" for s in ch)
        prompt = PROMPT.format(lang_name=lang_name, title=meta.get("title"), channel=meta.get("uploader") or "the creator",
                               hints=hints(ch), k=per_chunk, lo=brief["min_seconds"], hi=brief["max_seconds"],
                               script_rule=script_rule, lines=lines, hook_words=brief.get("hook_words") or "3-8",
                               notes=f"Campaign brief (follow it): {brief['notes']}\n" if brief.get("notes") else "")
        fn = _claude_api if backend == "api" else _claude_cli
        for attempt in range(2):
            try:
                return ch, _parse_json(fn(prompt, model)).get("clips", [])
            except Exception as exc:  # one retry, then this chunk falls back to heuristics
                err = exc
                time.sleep(2)
        log(f"  Claude failed on {ch[0]['start'] / 60:.0f}-{ch[-1]['end'] / 60:.0f} min ({err}); using signals there")
        return ch, None

    log(f"Claude ({backend}) is ranking {len(chunks)} transcript chunk(s), {workers} in parallel...")
    starts = np.array([s["start"] for s in transcript["segments"]])
    ends = np.array([s["end"] for s in transcript["segments"]])
    out, failed = [], []
    with cf.ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        for ch, clips in pool.map(run, chunks):
            if clips is None:
                failed.append((ch[0]["start"], ch[-1]["end"]))
                continue
            for c in clips:
                try:
                    i = int(np.argmin(np.abs(starts - float(c["start"]))))
                    j = int(np.argmin(np.abs(ends - float(c["end"]))))
                except (KeyError, TypeError, ValueError):
                    continue
                # repair lengths the model got wrong by extending/shrinking on sentence boundaries
                while j < len(ends) - 1 and ends[j] - starts[i] < brief["min_seconds"]:
                    j += 1
                while j > i and ends[j] - starts[i] > brief["max_seconds"]:
                    j -= 1
                s, e = float(starts[i]), float(ends[j])
                if not brief["min_seconds"] <= e - s <= brief["max_seconds"]:
                    continue
                if end_after is not None and e <= end_after:
                    continue
                segs_all = transcript["segments"]
                h, why = score_window(sig, cs, s, e, segs_all[i]["text"], segs_all[j]["text"])
                llm = float(c.get("score") or 50)
                out.append({"start": s, "end": e, "i": i, "j": j, "heuristic": h, "llm": llm,
                            "score": round(0.65 * llm + 0.35 * h, 1), "why": why,
                            "title": c.get("title"), "caption": c.get("caption"),
                            "hashtags": c.get("hashtags") or [], "reason": c.get("why")})
    return out, failed


# --- layout + render --------------------------------------------------------------------------

def sample_frames(input_args, start, dur, fps=1.0, width=480):
    proc = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{start:.2f}", *input_args, "-t", f"{dur:.2f}",
                           "-vf", f"fps={fps},scale={width}:-2", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                          capture_output=True)
    raw = proc.stdout
    return raw, width


def plan_layout(input_args, start, dur, src_w, src_h, layout="auto"):
    """Choose how a 16:9 moment becomes 9:16, from the faces in it.
    track: one big face (talking head, IRL, podcast) -> crop follows the face
    stack: small face in a fixed spot (gaming facecam) -> facecam on top, gameplay below
    fit:   no faces (gameplay, screen, b-roll) -> whole frame over a blurred fill
    """
    if src_h >= src_w:
        return {"mode": "fill"}
    from . import vision
    fps = 1.5
    raw, width = sample_frames(input_args, start, dur, fps)
    height = round(src_h * width / src_w / 2) * 2
    n = len(raw) // (width * height * 3)
    frames = [np.frombuffer(raw[k * width * height * 3:(k + 1) * width * height * 3], np.uint8).reshape(height, width, 3)
              for k in range(n)]
    found = []
    for k, f in enumerate(frames):
        fs = vision.faces(f)
        if fs is None:  # no face backend: centre crop
            return {"mode": "fit" if layout == "auto" else layout, "cx": 0.5}
        found.append((k / fps, fs[0] if fs else None))
    with_face = [(t, f) for t, f in found if f]
    share = len(with_face) / max(len(found), 1)
    mode = layout
    if mode == "auto":
        if share < 0.35:
            mode = "fit"
        else:
            widths = np.array([f[2] for _, f in with_face])
            cx = np.array([f[0] + f[2] / 2 for _, f in with_face])
            cy = np.array([f[1] + f[3] / 2 for _, f in with_face])
            corner = (cx.mean() < 0.33 or cx.mean() > 0.67 or cy.mean() > 0.62 or cy.mean() < 0.3)
            if np.median(widths) < 0.10 and cx.std() < 0.05 and cy.std() < 0.05 and corner:
                mode = "stack"
            else:
                mode = "track"
    plan = {"mode": mode, "face_share": round(share, 2)}
    if mode == "zoom":  # aim the zoomed crop at the faces (static per clip: no camera wobble)
        plan["cx"] = float(np.median([f[0] + f[2] / 2 for _, f in with_face])) if with_face else 0.5
    if mode == "stack" and with_face:
        fx = float(np.median([f[0] for _, f in with_face])); fy = float(np.median([f[1] for _, f in with_face]))
        fw = float(np.median([f[2] for _, f in with_face])); fh = float(np.median([f[3] for _, f in with_face]))
        plan["cam"] = (fx, fy, fw, fh)
    if mode == "track":
        times = [t for t, _ in found]
        last, centers = 0.5, []
        for _, f in found:
            if f:
                last = f[0] + f[2] / 2
            centers.append(last)
        plan["track"] = (times, centers)
    return plan


def _hold_path(times, centers, dead=0.06, hold=1.5, jump=0.20):
    """Camera centre per sample. Dead zone: move only when the face drifts > `dead` of the frame.
    Hysteresis: after a move, hold at least `hold` s (head turns read as jitter) unless the face
    jumps > `jump` (a new speaker), which is followed at once."""
    pos, last_move = [centers[0]], times[0]
    for t, v in zip(times[1:], centers[1:]):
        shift = abs(v - pos[-1])
        if shift > jump or (shift > dead and t - last_move >= hold):
            pos.append(v)
            last_move = t
        else:
            pos.append(pos[-1])
    return pos


def _track_expr(times, centers, crop_w, src_w):
    """Smoothed, dead-zoned camera path as a piecewise-linear ffmpeg expression."""
    c = _smooth(np.array(centers), 3) if len(centers) >= 3 else np.array(centers)
    pos = _hold_path(times, c)
    xs = [min(max(p * src_w - crop_w / 2, 0), src_w - crop_w) for p in pos]
    keys = [(times[0], xs[0])]
    for t, x in zip(times[1:], xs[1:]):
        if abs(x - keys[-1][1]) > 1:
            keys.append((max(t - 0.6, keys[-1][0] + 0.01), keys[-1][1]))   # ease into the move over 0.6 s
            keys.append((t, x))
    if len(keys) == 1:
        return f"{xs[0]:.0f}"
    keys = keys[:120]
    expr = f"{keys[-1][1]:.0f}"
    for (t0, a), (t1, b) in reversed(list(zip(keys, keys[1:]))):
        expr = f"if(lt(t,{t1:.2f}),{a:.0f}+({b - a:.0f})*(t-{t0:.2f})/{t1 - t0:.2f},{expr})"
    return f"if(lt(t,{keys[0][0]:.2f}),{keys[0][1]:.0f},{expr})"


def zoom_box(src_w, src_h, zoom=1.7):
    """Zoom layout geometry: (scaled width, picture height, picture top) in the 1080x1920 frame."""
    fh = min(round(W * src_h / src_w * zoom / 2) * 2, H)
    fw = max(round(W * zoom / 2) * 2, W)
    return fw, fh, (H - fh) // 2


def video_filter(plan, src_w, src_h, top_band=0.36):
    mode = plan["mode"]
    if mode == "fill":
        return f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H}"
    if mode in ("track", "center"):
        cw = min(src_w, round(src_h * W / H / 2) * 2)
        x = _track_expr(*plan["track"], cw, src_w) if mode == "track" else f"{(src_w - cw) // 2}"
        return f"crop={cw}:{src_h}:'{x}':0,scale={W}:{H}"
    if mode == "stack":
        cam_h = round(H * top_band / 2) * 2
        game_h = H - cam_h
        fx, fy, fw, fh = plan["cam"]
        aspect = W / cam_h
        cw = min(src_w, max(fw * src_w * 3.8, 200))
        ch = cw / aspect
        if ch > src_h:
            ch, cw = src_h, src_h * aspect
        cx = (fx + fw / 2) * src_w
        cy = (fy + fh / 2) * src_h
        x0 = min(max(cx - cw / 2, 0), src_w - cw)
        y0 = min(max(cy - ch * 0.42, 0), src_h - ch)   # face a little above centre: headroom
        gw = min(src_w, round(src_h * W / game_h / 2) * 2)
        gx = (src_w - gw) // 2
        # the facecam overlay also sits inside the game picture: smudge it out of the bottom half
        # so the streamer's face isn't shown twice
        bx0, by0 = max(int((fx - fw * 1.0) * src_w), 2), max(int((fy - fh * 0.8) * src_h), 2)
        bx1, by1 = min(int((fx + fw * 2.0) * src_w), src_w - 3), min(int((fy + fh * 2.0) * src_h), src_h - 3)
        hide = ""
        if bx1 > gx and bx0 < gx + gw and bx1 - bx0 > 8 and by1 - by0 > 8:
            hide = f"delogo=x={bx0}:y={by0}:w={bx1 - bx0}:h={by1 - by0},"
        return (f"split=2[c][g];[c]crop={cw:.0f}:{ch:.0f}:{x0:.0f}:{y0:.0f},scale={W}:{cam_h}[top];"
                f"[g]{hide}crop={gw}:{src_h}:{gx}:0,scale={W}:{game_h}[bot];[top][bot]vstack")
    if mode == "zoom":
        fw, fh, top = zoom_box(src_w, src_h, plan.get("zoom", 1.7))
        x = min(max(round(plan.get("cx", 0.5) * fw - W / 2), 0), fw - W)
        return (f"split=2[b][f];[b]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},"
                f"boxblur=28:2,eq=saturation=1.1[bg];[f]scale={fw}:{fh},crop={W}:{fh}:{x}:0[fg];"
                f"[bg][fg]overlay=0:{top}")
    # fit: whole frame, blurred zoomed copy behind it
    return (f"split=2[b][f];[b]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},"
            f"boxblur=24:2,eq=brightness=-0.10:saturation=1.15[bg];[f]scale={W}:-2[fg];"
            f"[bg][fg]overlay=0:(H-h)/2-{round(H * 0.04)}")


EMOJI = re.compile("[\U00010000-\U0010FFFF\u2600-\u27BF\uFE0F\u200D]")


def _ass_escape(text):
    # the caption fonts have no emoji: libass would draw empty boxes, so on-screen text drops them
    text = EMOJI.sub("", text).strip()
    return text.replace("\\", "\\\\").replace("{", "(").replace("}", ")").replace("\n", " ")


HOOK_KEY = "&H1B20E0&"  # the hook's key word: red (#e0201b) on the white box


def hook_markup(title):
    """'Five people. One is *not* human.' -> ASS with the starred word in red."""
    t = _ass_escape(title)
    if t.count("*") < 2:
        return t.replace("*", "")
    t = re.sub(r"\*([^*]+)\*", lambda m: f"{{\\c{HOOK_KEY}}}{m.group(1)}{{\\c&H111111&}}", t, count=1)
    return t.replace("*", "")


def write_clip_ass(words, out, title=None, credit=None, disclosure=False, style="pop", caption_pos=0.70,
                   devanagari=False, accent="#ffd400", title_seconds=None, dur=0.0, title_y=0.125,
                   hook_style="plate", hook_bottom=None, hook_top=None, hook_size=None):
    """Word captions (contentkit's caption engine) + hook title + credit + Ad label, one ASS file."""
    from .captions import write_ass
    font = "Noto Sans Devanagari:bold" if devanagari else None
    if words:
        write_ass(words, out, W, H, font=font, accent=accent, style=style, position=caption_pos)
        body = out.read_text(encoding="utf-8")
    else:
        body = ("[Script Info]\nScriptType: v4.00+\nPlayResX: %d\nPlayResY: %d\nWrapStyle: 0\n"
                "ScaledBorderAndShadow: yes\n\n[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, "
                "SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, "
                "Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n\n"
                "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n") % (W, H)
    tfont = "Noto Sans Devanagari" if devanagari and title and has_devanagari(title) else "Inter Display"
    if hook_style == "lines":
        # a white box behind each line, bottom edge resting on the picture's top edge (grows upward)
        # hook_top: hang the boxes down from that line instead (stack layout: on the cam/game seam)
        align, margin = (8, hook_top) if hook_top else (2, H - (hook_bottom or round(H * 0.23)))
        hook = (f"Style: Hook,{tfont},{round(W * (hook_size or 0.08))},&H00111111,&H00111111,&H00FFFFFF,&H00FFFFFF,900,0,0,0,100,100,0,0,3,"
                f"{round(W * 0.018)},0,{align},{round(W * 0.06)},{round(W * 0.06)},{margin},1")
    else:
        # hook title: black text on a white plate, top safe zone (platform UI covers the top ~220 px)
        hook = (f"Style: Hook,{tfont},{round(W * (hook_size or 0.062))},&H00111111,&H00111111,&H00FFFFFF,&H00FFFFFF,900,0,0,0,100,100,0,0,3,"
                f"{round(W * 0.022)},0,8,{round(W * 0.09)},{round(W * 0.09)},{round(H * title_y)},1")
    styles = [
        hook,
        f"Style: Credit,Inter Display,{round(W * 0.034)},&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,700,0,0,0,100,100,0,0,1,"
        f"{round(W * 0.004)},{round(W * 0.003)},8,40,40,{round(H * 0.215)},1",
        # "Ad" on the credit row, left: top-right sat under the hook plate and was hidden by it
        f"Style: Ad,Inter Display,{round(W * 0.03)},&H00FFFFFF,&H00FFFFFF,&H64000000,&H64000000,700,0,0,0,100,100,0,0,3,"
        f"6,0,7,{round(W * 0.06)},0,{round(H * 0.215)},1",
    ]
    body = body.replace("\n\n[Events]", "\n" + "\n".join(styles) + "\n\n[Events]", 1)
    from .captions import _ts
    end = _ts(dur + 1)
    events = []
    if title:
        tend = _ts(title_seconds) if title_seconds else end
        events.append(f"Dialogue: 2,{_ts(0)},{tend},Hook,,0,0,0,,{{\\fad(120,200)}}{hook_markup(title)}")
    if credit:
        events.append(f"Dialogue: 1,{_ts(0)},{end},Credit,,0,0,0,,{_ass_escape(credit)}")
    if disclosure:
        events.append(f"Dialogue: 3,{_ts(0)},{end},Ad,,0,0,0,,Ad")
    out.write_text(body.rstrip("\n") + "\n" + "\n".join(events) + "\n", encoding="utf-8")
    return out


def clip_words(transcript, s, e, script):
    words = []
    for seg in transcript["segments"]:
        if seg["end"] < s or seg["start"] > e:
            continue
        for ws, we, w in seg["words"]:
            if ws >= s - 0.05 and we <= e + 0.3:
                text = EMOJI.sub("", to_hinglish(w) if script == "roman" else w).strip()
                if not text:
                    continue
                words.append((max(ws - s, 0), max(we - s, 0.05), text))
    # bridge short pauses so caption groups don't blink off between words
    for k in range(len(words) - 1):
        if 0 < words[k + 1][0] - words[k][1] < 0.35:
            words[k] = (words[k][0], words[k + 1][0], words[k][2])
    return words


def render_clip(input_args, src_w, src_h, c, transcript, out_dir, brief, script="roman", style=None,
                layout=None, title_seconds=None, accent="#ffd400", base=0.0):
    """One candidate -> out_dir/{clip.mp4, cover.jpg, captions.srt}. Returns render facts.
    base: timeline time at which input_args starts (live segments); 0 for a whole file."""
    from .captions import write_srt
    out_dir = Path(out_dir).resolve()   # ffmpeg runs inside out_dir (for the .ass file)
    out_dir.mkdir(parents=True, exist_ok=True)
    s = max(c["start"] - 0.08, base)
    e = c["end"] + 0.35
    dur = e - s
    seek = s - base
    if layout in (None, "auto") and brief.get("layout"):
        layout = brief["layout"]
    style = style or brief.get("caption_style") or "pop"
    pre = ""
    if brief.get("crop"):
        x0, y0, x1, y1 = brief["crop"]
        cw, ch = round((x1 - x0) * src_w / 2) * 2, round((y1 - y0) * src_h / 2) * 2
        pre = f"crop={cw}:{ch}:{round(x0 * src_w)}:{round(y0 * src_h)},"
        src_w, src_h = cw, ch
    if pre and layout in ("zoom", "fit"):
        plan = {"mode": layout, "cx": 0.5}   # face sampling reads the uncropped frame: aim at the centre
    else:
        plan = plan_layout(input_args, seek, dur, src_w, src_h, layout or "auto")
    words = clip_words(transcript, s, e, script) if brief["captions"] else []
    deva = script != "roman" and any(has_devanagari(w[2]) for w in words)
    title = c.get("title")
    if title and script == "roman":
        title = to_hinglish(title)
    ass = out_dir / "captions.ass"
    caption_pos, hook_bottom, hook_top = (0.60 if plan["mode"] == "stack" else 0.70), None, None
    hook_style = brief.get("hook_style") or ("lines" if plan["mode"] == "zoom" else "plate")
    if plan["mode"] == "stack" and hook_style == "lines":
        hook_top = round(H * 0.36 / 2) * 2 - round(H * 0.012)   # boxes hang from the cam/game seam
    if plan["mode"] == "zoom":
        plan["zoom"] = float(brief.get("zoom") or 1.7)
        _, fh, top = zoom_box(src_w, src_h, plan["zoom"])
        hook_bottom = top - round(H * 0.008)                  # hook boxes rest on the picture's top edge
        caption_pos = (top + fh - round(H * 0.045)) / H      # captions on the picture's bottom edge
    write_clip_ass(words, ass, title=title, credit=brief["credit"] if brief["credit_on_screen"] else None,
                   disclosure=brief["disclosure"] and brief.get("disclosure_on_screen", True), style=style,
                   devanagari=deva, accent=accent, caption_pos=caption_pos, title_seconds=title_seconds, dur=dur,
                   title_y=0.325 if plan["mode"] == "stack" else 0.125,
                   hook_style=hook_style, hook_bottom=hook_bottom, hook_top=hook_top,
                   hook_size=brief.get("hook_size"))
    if words:
        write_srt(words, out_dir / "captions.srt")
    vf = video_filter(plan, src_w, src_h)
    wm_args, wm = [], ""
    if brief.get("watermark"):
        # the campaign's watermark is a full-frame PNG with the logo already placed: lay it over the picture,
        # under the hook and captions
        wm_args = ["-loop", "1", "-i", brief["watermark"]]
        wm = (f"[{input_args.count('-i')}:v]scale={W}:{H},format=rgba[wm];"
              f"[base0][wm]overlay=0:0:shortest=1[base];")
    vf = (f"[0:v]{pre}{vf}[{'base0' if wm else 'base'}];{wm}"
          f"[base]fps={FPS},ass={ass.name}:fontsdir='{FONT_DIR}',setsar=1,format=yuv420p[v]")
    target = out_dir / "clip.mp4"
    ff.run(["-ss", f"{seek:.3f}", *input_args, *wm_args, "-t", f"{dur:.3f}", "-filter_complex", vf, "-map", "[v]", "-map", "0:a:0?",
            "-af", "loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-profile:v", "high", "-c:a", "aac", "-b:a", "160k",
            "-movflags", "+faststart", target], cwd=out_dir)
    ff.run(["-ss", f"{min(1.2, dur / 2):.2f}", "-i", target, "-frames:v", "1", "-q:v", "3", out_dir / "cover.jpg"])
    return {"layout": plan["mode"], "face_share": plan.get("face_share"), "seconds": round(dur, 2),
            "words": len(words), "title_shown": (title or "").replace("*", ""), "caption_style": style}


# --- metadata + gate ---------------------------------------------------------------------------

def _tags(c, brief, meta, lang):
    req = list(brief["hashtags_required"] or [])
    tags = [t if t.startswith("#") else f"#{t}" for t in (c.get("hashtags") or [])]
    if not tags:
        who = re.sub(r"\W", "", (meta.get("uploader") or "").lower())
        tags = [f"#{who}" if who else None, "#hinglish" if lang == "hi" else None, "#streamclips"]
    tags = [t.replace(" ", "") for t in tags if t]
    seen, out = set(), []
    for t in req + tags:
        if t.lower() not in seen:
            seen.add(t.lower())
            out.append(t)
    return out[: max(brief["hashtags_max"], len(req))]


def post_text(c, brief, meta, lang, script):
    title = (c.get("title") or (c.get("text") or "")[:60]).replace("*", "")
    cap = c.get("caption") or title
    if script == "roman":
        title, cap = to_hinglish(title), to_hinglish(cap)
    if brief.get("caption_cta"):
        cap = f"{cap}\n{brief['caption_cta']}"
    tags = " ".join(_tags(c, brief, meta, lang))
    credit = brief["credit"] or (f"🎥 {meta['uploader']}" if meta.get("uploader") else "")
    ad = "#ad " if brief["disclosure"] else ""
    src = meta.get("url") or ""
    p = {
        "youtube": {"title": f"{ad}{title}"[:95].rstrip() + " #shorts", "description": f"{ad}{cap}\n\n{credit}\n{src}\n\n{tags}".strip()},
        "tiktok": {"caption": f"{ad}{cap} {credit} {tags}".strip()[:2200]},
        "instagram": {"caption": f"{ad}{cap}\n\n{credit}\n{tags}".strip()[:2200]},
        "facebook": {"caption": f"{ad}{cap}\n{credit}\n{tags}".strip()},
        "x": {"text": f"{ad}{cap} {credit} {tags}".strip()[:280]},
    }
    return {k: v for k, v in p.items() if k in brief["platforms"]}


def gate(c, facts, brief, text):
    """Brief rules this clip breaks (empty = publishable)."""
    bad = []
    if not brief["min_seconds"] - 0.5 <= facts["seconds"] <= brief["max_seconds"] + 1.0:
        bad.append(f"length {facts['seconds']:.0f}s outside {brief['min_seconds']}-{brief['max_seconds']}s")
    if brief["captions"] and facts["words"] < 3:
        bad.append("no captions (no speech found)")
    low = f"{text} {c.get('title') or ''} {c.get('caption') or ''}".lower()
    for w in brief["banned_words"] or []:
        if w.lower() in low:
            bad.append(f"banned phrase: {w}")
    if brief.get("min_score") and c["score"] < brief["min_score"]:
        bad.append(f"score {c['score']} below {brief['min_score']}")
    return bad


def write_post_files(clip_dir, c, facts, meta, brief, lang, script, text):
    posts = post_text(c, brief, meta, lang, script)
    lines = [f"# {(c.get('title') or 'Clip').replace('*', '')}   (score {c['score']}, {facts['seconds']:.0f}s, {facts['layout']})", ""]
    for plat, fields in posts.items():
        lines.append(f"== {plat.upper()} ==")
        for k, v in fields.items():
            lines.append(f"{k}: {v}" if "\n" not in v else f"{k}:\n{v}")
        lines.append("")
    lines += ["== SOURCE ==", f"{meta.get('title')} - {meta.get('uploader') or ''}", meta.get("url") or "",
              f"at {fmt_t(c['start'] + meta.get('offset', 0))} - {fmt_t(c['end'] + meta.get('offset', 0))}", "",
              "== WHY ==", c.get("reason") or "", json.dumps(c.get("why"), ensure_ascii=False), "",
              "== TRANSCRIPT ==", to_hinglish(text) if script == "roman" else text]
    (clip_dir / "post.txt").write_text("\n".join(lines), encoding="utf-8")
    record = {k: c.get(k) for k in ("start", "end", "score", "heuristic", "llm", "title", "caption", "hashtags", "reason", "why")}
    record.update(facts=facts, posts=posts, source={k: meta.get(k) for k in ("title", "uploader", "url", "id", "offset")},
                  language=lang)
    (clip_dir / "clip.json").write_text(json.dumps(record, indent=1, ensure_ascii=False), encoding="utf-8")
    return record


def fmt_t(t):
    t = int(t)
    return f"{t // 3600}:{t % 3600 // 60:02d}:{t % 60:02d}" if t >= 3600 else f"{t // 60}:{t % 60:02d}"


# --- the whole pipeline -------------------------------------------------------------------------

def run(source, n=8, brief=None, out_root=OUT_ROOT, language="auto", script="auto", model="auto",
        llm="auto", llm_model=None, workers=3, layout=None, style=None, browser=None, section=None,
        chat=True, drive=True, plan_only=False, title_seconds=None, job=None):
    brief = brief or load_brief()
    t0 = time.time()
    local = Path(source).expanduser().exists()
    if not job:
        if local:
            job = slug(Path(source).stem)
        else:
            vid = re.search(r"(?:v=|youtu\.be/|/videos?/|/live/|shorts/)([\w-]{6,})", source)
            job = slug(vid.group(1) if vid else source.rsplit("/", 1)[-1])
        if section:
            job += f"-{section.replace('-', '_')}"
    job_dir = Path(out_root) / job
    job_dir.mkdir(parents=True, exist_ok=True)

    path, meta, msgs = ingest(source, job_dir, browser, section, chat)
    v = next(s for s in ff.probe(path)["streams"] if s["codec_type"] == "video")
    src_w, src_h = int(v["width"]), int(v["height"])
    duration = ff.duration(path)
    log(f"source: {meta['title']} ({fmt_t(duration)}, {src_w}x{src_h})")

    samples = load_audio(path)
    lang = None if language == "auto" else language
    tfile = job_dir / "transcript.json"
    transcript = json.loads(tfile.read_text()) if tfile.exists() else None
    if transcript and (lang and transcript.get("language") != lang):
        transcript = None
    if not transcript:
        if lang is None:
            lang, prob = detect_language(samples)
            log(f"language: {lang} ({prob:.0%})")
        mdl = pick_model(model, lang)
        est = duration / (1.2 if "large" in mdl or "turbo" in mdl else 8)
        log(f"transcribing with '{mdl}' (about {est / 60:.0f} min on this CPU)...")
        transcript = transcribe(samples, mdl, lang)
        transcript["model"] = mdl
        tfile.write_text(json.dumps(transcript, ensure_ascii=False))
    lang = transcript["language"]
    if script == "auto":
        script = "roman" if lang == "hi" else "native"
    log(f"transcript: {len(transcript['segments'])} lines, language {lang}, captions {script}")

    sig = build_signals(duration, loudness(samples), transcript, msgs, meta.get("heatmap"), meta.get("offset", 0))
    del samples
    avoid, off = avoid_ranges(brief), meta.get("offset", 0)
    if avoid:  # the brief's no-go parts never reach ranking (times are in the full source's seconds)
        transcript = {**transcript, "segments": [s for s in transcript["segments"] if _clear(s, avoid, off)]}
        log(f"avoiding {', '.join(f'{fmt_t(a)}-{fmt_t(b) if b != math.inf else 'end'}' for a, b in avoid)}")
    cands = candidates(transcript, sig, brief)
    if not cands:
        raise SystemExit(f"no {brief['min_seconds']}-{brief['max_seconds']}s windows with speech found")
    backend = llm_backend(llm)
    failed = []
    if backend:
        ranked, failed = llm_rank(transcript, sig, meta, brief, backend, llm_model, workers, script=script)
        # signal-only picks fill any chunk Claude couldn't do
        extra = [c for c in cands if any(a <= c["start"] <= b for a, b in failed)]
        pool = ranked + extra
    else:
        log("no Claude backend: ranking on signals only (install the claude CLI or set ANTHROPIC_API_KEY)")
        pool = cands
    if avoid:
        pool = [c for c in pool if _clear(c, avoid, off)]
    chosen = pick(pool, n, brief.get("min_score") or 0)
    (job_dir / "candidates.json").write_text(json.dumps(
        sorted(pool, key=lambda c: -c["score"])[:200], indent=1, ensure_ascii=False))
    for k, c in enumerate(chosen, 1):
        c["text"] = window_text(transcript, c["start"], c["end"])
        if not c.get("title"):
            first = re.split(r"(?<=[.!?।])\s", c["text"])[0]
            c["title"] = " ".join(first.split()[:8])
        log(f"  #{k} {fmt_t(c['start'])}-{fmt_t(c['end'])}  score {c['score']}  {c.get('title')}")
    if plan_only:
        return job_dir, chosen

    input_args = ["-i", str(path)]
    made, rejected = [], []
    clips_dir = job_dir / "clips"
    for k, c in enumerate(chosen, 1):
        name = f"{k:02d}_{slug(to_hinglish(c.get('title') or ''), 40)}"
        d = clips_dir / name
        log(f"rendering {name} ...")
        try:
            facts = render_clip(input_args, src_w, src_h, c, transcript, d, brief, script, style, layout, title_seconds)
        except RuntimeError as exc:
            log(f"  render failed: {str(exc)[-400:]}")
            continue
        rec = write_post_files(d, c, facts, meta, brief, lang, script, c["text"])
        problems = gate(c, facts, brief, c["text"])
        rec["problems"] = problems
        (d / "clip.json").write_text(json.dumps(rec, indent=1, ensure_ascii=False), encoding="utf-8")
        (rejected if problems else made).append((d, rec))
        if problems:
            log(f"  held back: {'; '.join(problems)}")
    report(job_dir, meta, made, rejected, brief, time.time() - t0)
    if drive and (made or rejected):
        from . import drive as gdrive
        gdrive.publish(job_dir, meta, made, rejected)
    return job_dir, [r for _, r in made]


def report(job_dir, meta, made, rejected, brief, secs):
    lines = [f"# Clips: {meta.get('title')}", "", f"Source: {meta.get('url') or ''}  ",
             f"Channel: {meta.get('uploader') or '-'}  ", f"Brief: {brief.get('name') or 'default'}  ",
             f"Made {len(made)} clip(s), held back {len(rejected)}, in {secs / 60:.1f} min", "",
             "| # | score | len | layout | title | at |", "|---|---|---|---|---|---|"]
    for d, r in made:
        lines.append(f"| {d.name[:2]} | {r['score']} | {r['facts']['seconds']:.0f}s | {r['facts']['layout']} | "
                     f"{r.get('title')} | {fmt_t(r['start'])} |")
    for d, r in rejected:
        lines.append(f"| {d.name[:2]} (held) | {r['score']} | {r['facts']['seconds']:.0f}s | - | {r.get('title')} | "
                     f"{'; '.join(r['problems'])} |")
    (job_dir / "REPORT.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
