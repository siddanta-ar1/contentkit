"""A YouTube tutorial (one video, a whole playlist, or local course videos) -> a study-guide PDF
that teaches the way the tutor teaches.

    source(s)   video URL, playlist URL, or local video files (any number, in course order)
      -> lessons     one lesson per video; playlist order kept; --only 3-7 picks a range
      -> transcript  the video's own captions (manual > auto) via yt-dlp; none -> faster-whisper
      -> screen      720p video, keyframes only, small grey thumbnails compared with the last
                     stable picture: one frame per stable screen (slide, code, diagram, board),
                     duplicates dropped across the lesson (captube / lecture2notes approach);
                     the video is deleted afterwards
      -> parts       ~12 min pieces, cut on the video's chapters when it has them
      -> notes       Claude writes each part in parallel: the tutor's order, examples, analogies,
                     warnings and demos, complete but without filler; it reads the part's
                     screenshots, copies code/formulas from them and embeds the useful ones
      -> review      per lesson: overview, objectives, summary, key terms, common mistakes,
                     practice questions (answers at the back), one-page cheat sheet
      -> book        cover, contents, lessons, glossary, answers -> HTML -> PDF (headless Chrome),
                     plus course.md for editing; timestamps link back to the video

Everything is cached in <out>/work/<lesson id>/, so a rerun resumes where it stopped and
changing only the layout (--render-only) costs nothing.
"""
import concurrent.futures as cf
import hashlib
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from . import ytdlp

FONTS = Path(__file__).parent / "assets" / "fonts"
DEFAULT_OUT = Path("out/study")


def log(msg):
    print(f"[study] {msg}", file=sys.stderr, flush=True)


def _slug(text, n=60):
    s = re.sub(r"[^\w]+", "-", (text or "course").lower(), flags=re.UNICODE).strip("-")
    return s[:n].strip("-") or "course"


def _hms(t):
    t = int(t or 0)
    return f"{t // 3600}:{t // 60 % 60:02d}:{t % 60:02d}" if t >= 3600 else f"{t // 60}:{t % 60:02d}"


def _secs(stamp):
    n = 0
    for p in stamp.split(":"):
        n = n * 60 + int(p)
    return n


# ---------------------------------------------------------------------------- lessons

def _is_file(src):
    return Path(src).expanduser().exists()


def lessons_from(sources, browser=None):
    """-> (course title, channel, [lesson dicts]) in course order."""
    out, course, channel = [], None, None
    for src in sources:
        if _is_file(src):
            files = sorted(Path(src).expanduser().iterdir()) if Path(src).expanduser().is_dir() else [Path(src).expanduser()]
            for f in files:
                if f.suffix.lower() in (".mp4", ".mkv", ".webm", ".mov", ".m4v", ".avi", ".mp3", ".m4a", ".wav"):
                    h = hashlib.sha1(str(f.resolve()).encode()).hexdigest()[:8]
                    out.append({"id": f"{_slug(f.stem, 40)}-{h}", "file": str(f.resolve()), "title": f.stem, "url": None})
            course = course or (Path(src).expanduser().resolve().name if Path(src).expanduser().is_dir() else None)
            continue
        args = ["--flat-playlist", "-J"] + (["--cookies-from-browser", browser] if browser else [])
        proc = ytdlp.run(args, src)
        if proc.returncode != 0 or not proc.stdout.strip():
            raise SystemExit(f"{src}: {getattr(proc, 'error', 'yt-dlp failed')}")
        info = json.loads(proc.stdout)
        if info.get("_type") == "playlist":
            course = course or info.get("title")
            channel = channel or info.get("channel") or info.get("uploader")
            for e in info.get("entries") or []:
                if not e or e.get("title") in ("[Private video]", "[Deleted video]"):
                    continue
                url = e.get("url") or f"https://www.youtube.com/watch?v={e['id']}"
                if not url.startswith("http"):
                    url = f"https://www.youtube.com/watch?v={e['id']}"
                out.append({"id": e["id"], "url": url, "title": e.get("title"), "file": None})
        else:
            out.append({"id": info["id"], "url": info.get("webpage_url") or src, "title": info.get("title"), "file": None})
            channel = channel or info.get("channel") or info.get("uploader")
    if not out:
        raise SystemExit("no videos found in the given source(s)")
    if not course:
        course = out[0]["title"] if len(out) == 1 else f"{out[0]['title']} and {len(out) - 1} more"
    return course, channel, out


def pick(lessons, only):
    """--only '3', '3-7', '1,4,9-10' (1-based, playlist order)."""
    if not only:
        return lessons
    keep = set()
    for part in only.split(","):
        a, _, b = part.strip().partition("-")
        keep.update(range(int(a), int(b or a) + 1))
    return [l for i, l in enumerate(lessons, 1) if i in keep]


# ---------------------------------------------------------------------------- fetch

def _yt(args, url, browser):
    extra = ["--no-playlist"] + (["--cookies-from-browser", browser] if browser else [])
    return ytdlp.run(extra + args, url)


def _info(lesson, work, browser):
    f = work / "info.json"
    if f.exists():
        return json.loads(f.read_text())
    if lesson["file"]:
        from . import ff
        dur = float(ff.probe(lesson["file"])["format"].get("duration") or 0)
        info = {"id": lesson["id"], "title": lesson["title"], "duration": dur, "chapters": [], "webpage_url": None}
    else:
        proc = _yt(["-J"], lesson["url"], browser)
        if proc.returncode != 0 or not proc.stdout.strip():
            raise RuntimeError(getattr(proc, "error", "yt-dlp failed"))
        full = json.loads(proc.stdout)
        info = {k: full.get(k) for k in ("id", "title", "channel", "uploader", "duration", "chapters", "webpage_url",
                                         "language", "description", "upload_date")}
        info["description"] = (info.get("description") or "")[:3000]
        info["subs"] = sorted((full.get("subtitles") or {}).keys())
        info["auto"] = sorted((full.get("automatic_captions") or {}).keys())
    f.write_text(json.dumps(info, indent=1, ensure_ascii=False))
    return info


def _caption_track(info, want=None):
    """(kind, key) of the best caption track: manual in the spoken language, else auto 'xx-orig'."""
    lang = (want or info.get("language") or "").split("-")[0]
    subs = [k for k in info.get("subs") or [] if k != "live_chat"]
    auto = info.get("auto") or []
    for k in subs:
        if lang and k.split("-")[0] == lang:
            return "manual", k
    if subs and not lang:
        return "manual", subs[0]
    for k in ([f"{lang}-orig", lang] if lang else []) + [k for k in auto if k.endswith("-orig")] + ["en"]:
        if k in auto:
            return "auto", k
    if subs:
        return "manual", subs[0]
    return None, None


def _parse_json3(path):
    segs = []
    for ev in json.loads(Path(path).read_text()).get("events", []):
        text = "".join(s.get("utf8", "") for s in ev.get("segs") or []).replace("\n", " ").strip()
        if text:
            t = ev.get("tStartMs", 0) / 1000
            segs.append({"start": t, "end": t + ev.get("dDurationMs", 0) / 1000, "text": text})
    return segs


def _whisper(lesson, work, browser, model):
    from . import captions
    audio = lesson["file"]
    if not audio:
        proc = _yt(["-f", "bestaudio/best", "-o", str(work / "audio.%(ext)s"), "--print", "after_move:filepath"],
                   lesson["url"], browser)
        if proc.returncode != 0:
            raise RuntimeError(getattr(proc, "error", "audio download failed"))
        audio = proc.stdout.strip().splitlines()[-1]
    log(f"  transcribing with whisper ({model}); this takes a while on long videos")
    words = captions.transcribe(audio, model=model)
    if not lesson["file"]:
        Path(audio).unlink(missing_ok=True)
    if not words:
        raise RuntimeError("no captions and faster-whisper is not installed (pip install faster-whisper)")
    segs, cur = [], None
    for s, e, w in words:
        if cur and (s - cur["start"] > 12 or cur["text"].endswith((".", "?", "!", "।"))):
            segs.append(cur)
            cur = None
        cur = cur or {"start": s, "end": e, "text": ""}
        cur["text"] = (cur["text"] + " " + w.strip()).strip()
        cur["end"] = e
    return segs + ([cur] if cur else [])


def transcript(lesson, info, work, browser, force_whisper=False, whisper_model="small"):
    f = work / "transcript.json"
    if f.exists():
        return json.loads(f.read_text())
    segs, source = [], None
    kind, key = (None, None) if (force_whisper or lesson["file"]) else _caption_track(info)
    if kind:
        flag = "--write-subs" if kind == "manual" else "--write-auto-subs"
        proc = _yt(["--skip-download", "--no-simulate", "--print", "id", flag, "--sub-langs", key,
                    "--sub-format", "json3", "-o", str(work / "subs.%(ext)s")], lesson["url"], browser)
        found = sorted(work.glob("subs*.json3"))
        if found:
            segs, source = _parse_json3(found[0]), f"{kind} captions ({key})"
            for g in found:
                g.unlink()
        else:
            log(f"  caption download failed ({getattr(proc, 'error', '?')}); using whisper")
    if not segs:
        segs, source = _whisper(lesson, work, browser, whisper_model), f"whisper {whisper_model}"
    data = {"source": source, "segments": segs}
    f.write_text(json.dumps(data, ensure_ascii=False))
    return data


# ---------------------------------------------------------------------------- screen frames

THUMB_W, THUMB_H = 320, 180
CHANGE = 0.02      # share of thumbnail pixels that must change (by > 30 grey levels) to call it a new screen


def _video(lesson, work, browser):
    if lesson["file"]:
        return lesson["file"], False
    proc = _yt(["-f", "bv*[height<=720][vcodec^=avc1]/bv*[height<=720]/b[height<=720]/b",
                "-o", str(work / "video.%(ext)s"), "--print", "after_move:filepath"], lesson["url"], browser)
    if proc.returncode != 0 or not proc.stdout.strip():
        raise RuntimeError(getattr(proc, "error", "video download failed"))
    return proc.stdout.strip().splitlines()[-1], True


def frames(lesson, work, browser, keep_video=False):
    """Unique stable screens -> [{"t": seconds, "file": name, "stable": seconds}], cached."""
    import numpy as np
    f = work / "frames.json"
    if f.exists():
        return json.loads(f.read_text())
    video, temp = _video(lesson, work, browser)
    from . import ff
    if not any(s["codec_type"] == "video" for s in ff.probe(video)["streams"]):
        f.write_text("[]")
        return []
    # keyframes only: 20-50x faster than decoding every frame, and YouTube puts one every few seconds
    proc = subprocess.run(["ffmpeg", "-v", "info", "-skip_frame", "nokey", "-i", str(video), "-an",
                           "-vf", f"showinfo,scale={THUMB_W}:{THUMB_H},format=gray", "-fps_mode", "passthrough",
                           "-f", "rawvideo", "-"], capture_output=True)
    times = [float(m) for m in re.findall(rb"pts_time:\s*([\d.]+)", proc.stderr)]
    thumbs = np.frombuffer(proc.stdout, np.uint8)
    n = min(len(times), len(thumbs) // (THUMB_W * THUMB_H))
    thumbs = thumbs[: n * THUMB_W * THUMB_H].reshape(n, THUMB_H, THUMB_W)   # uint8: 3 h of keyframes stays small
    times = times[:n]
    # stable runs: a run ends when the screen has drifted far enough from where the run began,
    # so live typing / slides that build up are captured in their finished state
    changed = lambda x, y: (np.abs(x.astype(np.int16) - y) > 30).mean()   # pixel share: a typed line moves the mean, not this
    runs, start = [], 0
    for i in range(1, n + 1):
        if i == n or changed(thumbs[i], thumbs[start]) > CHANGE:
            runs.append((start, i - 1))
            start = i
    kept = []
    for a, b in runs:
        img = thumbs[b]
        if img.std() < 6:                      # black / blank / fade
            continue
        if any(changed(img, thumbs[k["i"]]) < CHANGE / 2 for k in kept):   # came back to an earlier screen
            continue
        stable = times[b] - times[a] + (times[b + 1] - times[b] if b + 1 < n else 2)
        if stable >= 3:
            kept.append({"i": b, "t": round(times[b], 2), "stable": round(stable, 1)})
    out_dir = work / "frames"
    out_dir.mkdir(exist_ok=True)
    result = []
    for k in kept:
        name = f"frame_{int(k['t']):05d}.jpg"
        dest = out_dir / name
        if not dest.exists():
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{k['t']:.2f}", "-i", str(video), "-frames:v", "1",
                            "-vf", "scale='min(1280,iw)':-2", "-q:v", "3", str(dest)], check=False)
        if dest.exists():
            result.append({"t": k["t"], "file": name, "stable": k["stable"]})
    if temp and not keep_video:
        Path(video).unlink(missing_ok=True)
    f.write_text(json.dumps(result))
    log(f"  {len(result)} unique screens from {n} keyframes")
    return result


# ---------------------------------------------------------------------------- parts

def parts(info, segs, minutes=12):
    """Split a lesson into ~minutes-long [start, end) windows, on chapter boundaries when possible."""
    dur = info.get("duration") or (segs[-1]["end"] if segs else 0)
    target, cap = minutes * 60, minutes * 60 * 1.4
    cuts = [0.0]
    chapters = [c for c in info.get("chapters") or [] if c.get("start_time") is not None]
    marks = sorted({float(c["start_time"]) for c in chapters if 0 < float(c["start_time"]) < dur})
    t = 0.0
    while dur - t > cap:
        window = [m for m in marks if t + target * 0.5 <= m <= t + cap]
        if window:
            nxt = min(window, key=lambda m: abs(m - (t + target)))
        else:   # cut in the longest pause near the target
            near = [(s2["start"] - s1["end"], s2["start"]) for s1, s2 in zip(segs, segs[1:])
                    if t + target * 0.8 <= s2["start"] <= t + target * 1.2]
            nxt = max(near)[1] if near else t + target
        cuts.append(nxt)
        t = nxt
    cuts.append(dur + 1)
    out = []
    for a, b in zip(cuts, cuts[1:]):
        out.append({"start": a, "end": b,
                    "chapters": [c["title"] for c in chapters if a <= float(c["start_time"]) < b]})
    return out


def _lines(segs, a, b, every=20):
    """Transcript of [a, b) as '[m:ss] text' lines of about `every` seconds."""
    out, cur, t0 = [], [], None
    for s in segs:
        if not (a <= s["start"] < b):
            continue
        if cur and s["start"] - t0 >= every:      # a pause: the next words get their own time
            out.append(f"[{_hms(t0)}] {' '.join(cur)}")
            cur, t0 = [], None
        if t0 is None:
            t0 = s["start"]
        cur.append(s["text"])
        if s["end"] - t0 >= every:
            out.append(f"[{_hms(t0)}] {' '.join(cur)}")
            cur, t0 = [], None
    if cur:
        out.append(f"[{_hms(t0)}] {' '.join(cur)}")
    # auto captions repeat words across lines; collapse exact consecutive duplicates
    return "\n".join(re.sub(r"\b(\w+)( \1\b)+", r"\1", l) for l in out)


def _choose_frames(fr, a, b, n):
    inside = [f for f in fr if a <= f["t"] < b]
    best = sorted(sorted(inside, key=lambda f: -f["stable"])[:n], key=lambda f: f["t"])
    return best


# ---------------------------------------------------------------------------- Claude

SYSTEM = ("You are an expert tutor's assistant who turns video lessons into excellent study notes. "
          "You are faithful to what the tutor taught and write in simple, clear language.")

DEPTH = {
    "full": ("Be complete: every concept, step, command, formula, definition, example, demo and warning in this part "
             "must appear, so a student who never watches the video still learns everything. Drop only filler "
             "(greetings, sponsor reads, 'like and subscribe', repetition, false starts)."),
    "concise": ("Write compact revision notes: every concept, step, formula and example the tutor gives, but in "
                "tight bullets and short sentences, about a third of the length of full notes."),
}

PART_PROMPT = """Turn this part of a video lesson into study notes.

Course: {course}
Lesson {num}: {title}{by}
This is part {pi} of {pn} of the lesson ({a} - {b}).{chapters}

How to write
- Teach it the way this tutor teaches it: keep their order, their explanations, analogies, stories, examples,
  worked problems, demos and mnemonics, and their simple wording where it helps ("the tutor compares X to ...").
  Do not add topics the tutor did not cover. If a short clarification is really needed, mark it "*(Note: ...)*".
- {depth}
- The transcript is speech-to-text: fix misheard technical words from context, and turn speech into clean prose,
  bullet lists, numbered steps (for procedures) and tables (for comparisons). Short paragraphs.
- Use `## ` headings for each topic in this part (reuse chapter titles when they fit) and `### ` for sub-topics.
  Right after every `## ` heading write the time it starts as `[▶ m:ss]` on its own line.
- Code, commands, file names and formulas exactly as shown or said: fenced code blocks with the language
  (```python), math in LaTeX between $...$ (inline) or $$...$$ (display).
- Special boxes are blockquotes that start with one of these labels, exactly:
  > **Key idea:** ...      (the core point of a section)
  > **Example:** ...       (a worked example or the tutor's demo)
  > **Tutor's tip:** ...   (advice, shortcut, best practice the tutor gives)
  > **Watch out:** ...     (common mistake, pitfall, warning)
  > **Definition:** term - meaning
  Use them where the tutor actually says such things; do not force one into every section.
{frames_rule}- Write in {language}.

Reply with only the Markdown for this part, starting with a `## ` heading. No preamble, no closing remarks.

TRANSCRIPT ({source}):
{lines}
"""

FRAMES_RULE = """- Screenshots of what was on screen in this part are attached (file name and time):
{flist}
  Look at every one. Copy code, formulas, diagram labels and slide text you need from them (the transcript misses
  what is only shown) - typed code and formulas are better than pictures of them.
  Embed a screenshot only when seeing it teaches more than text can: diagrams, charts, slides with visuals,
  board work, a UI / settings screen, a visual result. Place it where it belongs as
  `![short caption](frame_00123.jpg)` on its own line (caption without square brackets). Never embed
  talking-head, blurry, transition or near-duplicate shots, or a screen whose code you already typed out.
  Usually 0-3 per part.
"""

REVIEW_PROMPT = """Below are the complete study notes of one lesson from the course "{course}".
Lesson {num}: {title}

Write the lesson's study aids, in {language}, as JSON only (no prose, no code fence), with these keys:
{{
 "overview": "2-3 sentences: what this lesson teaches and why it matters",
 "objectives": ["After this lesson you can ... (4-7 items)"],
 "summary": "Markdown, 5-10 bullets: the main points in the order taught",
 "key_terms": [{{"term": "...", "meaning": "one plain sentence, as the tutor uses it"}}],
 "mistakes": ["common mistakes or misunderstandings the tutor warns about or that learners typically make here"],
 "questions": [{{"q": "question", "options": ["A ...", "B ...", "C ...", "D ..."], "answer": "the answer", "why": "one-line explanation"}}],
 "cheatsheet": "Markdown: the lesson on half a page - formulas, syntax, steps, rules, a small table if useful"
}}
Questions: {nq}, mixing recall, understanding and applying it to a new case; use "options" only for multiple choice
(otherwise an empty list). Everything must come from the notes. Use $...$ for math.

NOTES:
{notes}
"""

COURSE_PROMPT = """These are the lessons of the course "{course}"{by}, with what each one teaches.
Write, in {language}, JSON only: {{"intro": "Markdown, one short paragraph: what the whole course teaches and who it is for",
"roadmap": "Markdown, 3-6 bullets: how the lessons build on each other",
"how_to_study": "Markdown, 3-5 bullets of practical advice for studying this particular course with this guide"}}

{items}
"""


def ask(prompt, backend, model=None, images=(), json_reply=False):
    from . import clip
    if backend == "api":
        import anthropic
        import base64
        content = []
        for img in images:
            content.append({"type": "text", "text": Path(img).name})
            content.append({"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                                        "data": base64.b64encode(Path(img).read_bytes()).decode()}})
        content.append({"type": "text", "text": prompt})
        resp = anthropic.Anthropic().messages.create(
            model=model or "claude-opus-5-5", max_tokens=32000, system=SYSTEM,
            messages=[{"role": "user", "content": content}])
        if resp.stop_reason == "refusal":
            raise RuntimeError("model declined")
        return "".join(b.text for b in resp.content if b.type == "text")
    if images:
        prompt = ("First Read each screenshot file listed below (absolute paths), then do the task.\n"
                  + "\n".join(str(Path(i).resolve()) for i in images) + "\n\n" + prompt)
    return clip._claude_cli(prompt, model, images=images, system=SYSTEM, json_reply=json_reply, timeout=1500)


def _json(text):
    dec = json.JSONDecoder()
    for m in re.finditer(r"\{", text):
        try:
            obj, _ = dec.raw_decode(text, m.start())
            if isinstance(obj, dict):
                return obj
        except ValueError:
            continue
    raise ValueError("no JSON in reply")


def _clean_md(text):
    text = text.strip()
    text = re.sub(r"^```(?:markdown|md)?\s*\n(.*)\n```$", r"\1", text, flags=re.S)
    i = text.find("## ")
    return text[i:] if i > 0 else text


def _retry(fn, what, tries=3):
    for k in range(tries):
        try:
            return fn()
        except Exception as e:  # noqa: BLE001 - one bad reply must not stop a 40-lesson course
            if k == tries - 1:
                raise RuntimeError(f"{what}: {e}") from e
            log(f"  {what} failed ({str(e)[:160]}); retrying")
            time.sleep(3 * (k + 1))


# ---------------------------------------------------------------------------- pipeline

def build(sources, out=None, language=None, depth="full", only=None, with_frames=True, force_whisper=False,
          whisper_model="small", llm="auto", model=None, workers=3, browser=None, part_minutes=12,
          keep_video=False, questions=8, title=None, render_only=False, pdf=True):
    from . import clip
    try:
        import markdown  # noqa: F401 - needed for the book; fail before any download or Claude call
    except ImportError:
        raise SystemExit("study needs the markdown package: pip install 'contentkit[study]'") from None
    course, channel, lessons = lessons_from(sources, browser)
    course = title or course
    lessons = pick(lessons, only)
    out = Path(out or DEFAULT_OUT / _slug(course))
    work = out / "work"
    work.mkdir(parents=True, exist_ok=True)
    language = language or "the same language the tutor speaks in the video"
    backend = None if render_only else clip.llm_backend(llm)
    if not render_only and not backend:
        raise SystemExit("study needs Claude: install the claude CLI (logged in) or `pip install anthropic` + ANTHROPIC_API_KEY")
    log(f"{course}: {len(lessons)} lesson(s) -> {out}")

    # 1. fetch: sequential (YouTube rate limits), notes for earlier lessons start meanwhile
    pool = cf.ThreadPoolExecutor(max_workers=max(1, workers))
    jobs = []   # (lesson index, part index, future)
    for li, L in enumerate(lessons, 1):
        lw = work / L["id"]
        lw.mkdir(exist_ok=True)
        try:
            log(f"lesson {li}/{len(lessons)}: {L['title']}")
            info = L["info"] = _info(L, lw, browser)
            L["title"] = info.get("title") or L["title"]
            tr = L["transcript"] = transcript(L, info, lw, browser, force_whisper, whisper_model)
            fr = L["frames"] = frames(L, lw, browser, keep_video) if with_frames and not render_only else (
                json.loads((lw / "frames.json").read_text()) if (lw / "frames.json").exists() else [])
        except Exception as e:  # noqa: BLE001
            log(f"  skipped: {e}")
            L["error"] = str(e)
            continue
        L["parts"] = parts(info, tr["segments"], part_minutes)
        for pi, P in enumerate(L["parts"], 1):
            f = lw / f"part_{pi:02d}.md"
            if f.exists() or render_only:
                continue
            chosen = _choose_frames(fr, P["start"], P["end"], max(4, part_minutes)) if with_frames else []
            by = f" (by {info.get('channel') or info.get('uploader') or channel})" if (info.get("channel") or channel) else ""
            prompt = PART_PROMPT.format(
                course=course, num=li, title=L["title"], by=by, pi=pi, pn=len(L["parts"]),
                a=_hms(P["start"]), b=_hms(min(P["end"], info.get("duration") or P["end"])),
                chapters=("\nChapters in this part: " + "; ".join(P["chapters"])) if P["chapters"] else "",
                depth=DEPTH[depth], language=language, source=tr["source"],
                frames_rule=FRAMES_RULE.format(flist="\n".join(f"  {c['file']} at {_hms(c['t'])}" for c in chosen)) if chosen else "",
                lines=_lines(tr["segments"], P["start"], P["end"]))
            imgs = [lw / "frames" / c["file"] for c in chosen]

            def job(prompt=prompt, imgs=imgs, f=f, what=f"lesson {li} part {pi}"):
                text = _retry(lambda: _clean_md(ask(prompt, backend, model, imgs)), what)
                f.write_text(text)
                log(f"  notes done: {what}")
            jobs.append(pool.submit(job))
    errors = []
    for j in cf.as_completed(jobs):
        try:
            j.result()
        except Exception as e:  # noqa: BLE001
            errors.append(str(e))
            log(f"  {e}")

    # 2. per-lesson review aids (parallel)
    def review(li, L):
        lw = work / L["id"]
        f = lw / "review.json"
        if f.exists() or render_only:
            return
        notes = "\n\n".join(p.read_text() for p in sorted(lw.glob("part_*.md")))
        if not notes:
            return
        prompt = REVIEW_PROMPT.format(course=course, num=li, title=L["title"], language=language,
                                      nq=questions, notes=notes)
        data = _retry(lambda: _json(ask(prompt, backend, model, json_reply=True)), f"lesson {li} review")
        f.write_text(json.dumps(data, indent=1, ensure_ascii=False))
        log(f"  review done: lesson {li}")
    ok = [(li, L) for li, L in enumerate(lessons, 1) if "error" not in L]
    for fut in [pool.submit(review, li, L) for li, L in ok]:
        try:
            fut.result()
        except Exception as e:  # noqa: BLE001
            errors.append(str(e))
            log(f"  {e}")
    pool.shutdown()

    # 3. course intro (playlists)
    intro = {}
    cf_ = work / "course.json"
    if cf_.exists():
        intro = json.loads(cf_.read_text())
    elif len(ok) > 1 and not render_only:
        items = []
        for li, L in ok:
            r = work / L["id"] / "review.json"
            ov = json.loads(r.read_text()).get("overview", "") if r.exists() else ""
            items.append(f"Lesson {li}: {L['title']} - {ov}")
        try:
            intro = _json(ask(COURSE_PROMPT.format(course=course, by=f" by {channel}" if channel else "",
                                                   language=language, items="\n".join(items)),
                              backend, model, json_reply=True))
            cf_.write_text(json.dumps(intro, indent=1, ensure_ascii=False))
        except Exception as e:  # noqa: BLE001
            log(f"  course intro failed: {e}")

    # 4. book
    book = render(course, channel, lessons, work, out, intro)
    result = {"html": str(book["html"]), "markdown": str(book["md"])}
    if pdf:
        result["pdf"] = str(print_pdf(book["html"], out / f"{_slug(course)}.pdf"))
    if errors or any("error" in L for L in lessons):
        log(f"finished with {len(errors) + sum('error' in L for L in lessons)} problem(s); rerun the same command to retry them")
    return result


# ---------------------------------------------------------------------------- render

CALLOUTS = {"key idea": "key", "example": "example", "tutor's tip": "tip", "tutor’s tip": "tip",
            "watch out": "warn", "definition": "def", "note": "note"}


def _protect_math(md):
    """Pull $...$ / $$...$$ out of Markdown (outside code) so emphasis rules can't mangle them."""
    store = []

    def keep(tex, display):
        store.append((tex, display))
        return f"KXMATH{len(store) - 1}XK"

    def fix(chunk):
        chunk = re.sub(r"\$\$(.+?)\$\$", lambda m: keep(m.group(1), True), chunk, flags=re.S)
        return re.sub(r"(?<![\\$\w])\$(?=\S)([^$\n]+?)(?<=\S)\$(?![\w$])", lambda m: keep(m.group(1), False), chunk)

    pieces = re.split(r"(```.*?```|`[^`\n]+`)", md, flags=re.S)
    md = "".join(p if i % 2 else fix(p) for i, p in enumerate(pieces))

    def one(m):
        tex, display = store[int(m.group(1))]
        left, right = ("\\[", "\\]") if display else ("\\(", "\\)")
        return f'<span class="math">{left}{html.escape(tex)}{right}</span>'

    def restore(h):
        return re.sub(r"KXMATH(\d+)XK", one, h)
    return md, restore


def md_to_html(md, frame_dir=None, rel=None, video_url=None, video_id=None):
    import markdown
    # screenshots -> figures (only ones that exist)
    def fig(m):
        cap, name = m.group(1), Path(m.group(2)).name
        if not frame_dir or not (frame_dir / name).exists():
            return ""
        t = re.search(r"(\d+)", name)
        stamp = f' · ▶ {_hms(int(t.group(1)))}' if t else ""
        return (f'\n\n<figure><img src="{rel}/{name}" alt="{html.escape(cap)}">'
                f'<figcaption>{html.escape(cap)}{stamp}</figcaption></figure>\n\n')
    md = re.sub(r"!\[(.*?)\]\(<?((?:[^()\s]*/)?frame_\d+\.jpg)>?\)", fig, md)
    md = re.sub(r"\n\s*\n(?=>)", "\n\n<!-- -->\n\n", md)   # keep back-to-back boxes apart
    md, restore = _protect_math(md)
    h = markdown.markdown(md, extensions=["fenced_code", "tables", "sane_lists"])
    h = restore(h)

    def ts(m):
        sec = _secs(m.group(1))
        if video_url and "youtu" in video_url:
            return f'<a class="ts" href="https://youtu.be/{video_id}?t={sec}">▶ {m.group(1)}</a>'
        return f'<span class="ts">▶ {m.group(1)}</span>'
    h = re.sub(r"\[▶\s*((?:\d+:)?\d{1,2}:\d{2})\]", ts, h)

    def box(m):
        label = re.sub(r"[:\s]+$", "", html.unescape(m.group(2))).lower()
        kind = CALLOUTS.get(label)
        if not kind:
            return m.group(0)
        return f'<blockquote class="callout {kind}">\n<p><strong class="label">{m.group(2)}</strong>'
    h = re.sub(r"<blockquote>\s*<p><strong>(([^<]{2,30}?):?)</strong>:?", lambda m: box(m), h)
    return h


CSS = """
@font-face{font-family:Inter;src:url('{F}/Inter-Regular.otf');font-weight:400}
@font-face{font-family:Inter;src:url('{F}/Inter-Medium.otf');font-weight:500}
@font-face{font-family:Inter;src:url('{F}/Inter-SemiBold.otf');font-weight:600 700}
@font-face{font-family:Serif;src:url('{F}/InstrumentSerif-Regular.ttf')}
@font-face{font-family:Mono;src:url('{F}/IBMPlexMono-Regular.ttf');font-weight:400}
@font-face{font-family:Mono;src:url('{F}/IBMPlexMono-Medium.ttf');font-weight:500 700}
:root{--ink:#1b2130;--soft:#5b6475;--line:#e3e6ec;--accent:#2b59c3;--paper:#fff}
@page{size:A4;margin:18mm 17mm 20mm;
  @bottom-center{content:counter(page);font:9pt Inter,sans-serif;color:#8a92a3}}
@page:first{@bottom-center{content:none}}
*{box-sizing:border-box}
html{font:10.5pt/1.6 Inter,"Noto Sans Devanagari","Mukta","Kohinoor Devanagari",sans-serif;color:var(--ink);
  -webkit-print-color-adjust:exact;print-color-adjust:exact}
body{margin:0}
h1,h2,h3,h4{line-height:1.25;break-after:avoid;page-break-after:avoid}
h1{font:400 30pt/1.1 Serif,Georgia,serif;margin:0 0 6pt}
h2{font-size:14.5pt;font-weight:600;margin:20pt 0 4pt;padding-top:6pt;border-top:1px solid var(--line)}
h3{font-size:11.5pt;font-weight:600;margin:14pt 0 2pt}
p{margin:5pt 0}
ul,ol{padding-left:16pt;margin:5pt 0}
li{margin:2pt 0}
a{color:var(--accent);text-decoration:none}
a.ts,span.ts{font:500 8pt Mono,monospace;color:var(--soft);background:#f2f4f7;border-radius:3pt;padding:1pt 4pt}
code{font:9pt Mono,monospace;background:#f2f4f7;border-radius:3pt;padding:0 3pt}
pre{background:#f6f7f9;border:1px solid var(--line);border-radius:5pt;padding:7pt 9pt;white-space:pre-wrap;
  word-break:break-word;break-inside:avoid;font-size:8.6pt;line-height:1.45}
pre code{background:none;padding:0;font-size:inherit}
table{border-collapse:collapse;width:100%;margin:8pt 0;font-size:9.5pt;break-inside:avoid}
th,td{border-bottom:1px solid var(--line);padding:4pt 6pt;text-align:left;vertical-align:top}
th{font-weight:600;background:#f6f7f9}
figure{margin:10pt 0;break-inside:avoid;text-align:center}
figure img{max-width:100%;max-height:80mm;border:1px solid var(--line);border-radius:4pt}
figcaption{font-size:8.5pt;color:var(--soft);margin-top:3pt}
blockquote{margin:8pt 0;padding:6pt 10pt;border-left:3pt solid #c9ced8;background:#f7f8fa;border-radius:0 5pt 5pt 0;
  break-inside:avoid}
blockquote p{margin:3pt 0}
.callout .label{display:block;font-size:8pt;letter-spacing:.06em;text-transform:uppercase;margin-bottom:1pt}
.callout.key{border-color:#2b59c3;background:#eef3fd}.callout.key .label{color:#2b59c3}
.callout.example{border-color:#7a8496;background:#f5f6f8}.callout.example .label{color:#5b6475}
.callout.tip{border-color:#1f8a5b;background:#ecf7f1}.callout.tip .label{color:#1f8a5b}
.callout.warn{border-color:#c77d0a;background:#fdf5e8}.callout.warn .label{color:#a86605}
.callout.def{border-color:#7a4fc0;background:#f4effb}.callout.def .label{color:#7a4fc0}
.math{font-size:1.02em}
.cover{height:257mm;display:flex;flex-direction:column;justify-content:space-between;break-after:page}
.cover .kicker{font:600 9pt Inter;letter-spacing:.14em;text-transform:uppercase;color:var(--accent)}
.cover h1{font-size:40pt;margin-top:60mm}
.cover .by{font-size:13pt;color:var(--soft)}
.cover .meta{display:flex;gap:18pt;font-size:9.5pt;color:var(--soft);border-top:1px solid var(--line);padding-top:8pt}
.cover .meta b{display:block;color:var(--ink);font-size:13pt;font-weight:600}
.cover .fine{font-size:8pt;color:#8a92a3}
.front{break-after:page}
.toc.own{break-before:page}
.toc ol{list-style:none;padding:0}
.toc li{display:flex;gap:8pt;padding:5pt 0;border-bottom:1px solid var(--line);font-size:10.5pt}
.toc .n{color:var(--soft);font:500 9pt Mono,monospace;min-width:22pt;padding-top:2pt}
.toc .d{margin-left:auto;color:var(--soft);font-size:9pt;white-space:nowrap}
.lesson{break-before:page}
.lesson-head{border-bottom:2px solid var(--ink);padding-bottom:8pt;margin-bottom:10pt}
.lesson-head .kicker{font:600 9pt Inter;letter-spacing:.14em;text-transform:uppercase;color:var(--accent)}
.lesson-head .meta{font-size:9pt;color:var(--soft)}
.glance{background:#f6f7f9;border-radius:6pt;padding:9pt 12pt;margin:10pt 0 4pt;break-inside:avoid}
.glance h4,.review h4{margin:0 0 3pt;font-size:8pt;letter-spacing:.08em;text-transform:uppercase;color:var(--soft)}
.review{break-before:page}
.review>h2{border-top:none;font:400 20pt Serif,serif}
.cheat{border:1.5px solid var(--ink);border-radius:6pt;padding:8pt 12pt;margin-top:12pt;break-inside:avoid}
.q{margin:7pt 0;break-inside:avoid}
.q ol{list-style:upper-alpha;margin:2pt 0}
.answers .a{margin:4pt 0;break-inside:avoid}
.terms td:first-child{font-weight:600;width:32%}
.back{break-before:page}
.back>h1{font-size:24pt}
"""


def _md(text):
    return md_to_html(str(text or ""))


OPT = re.compile(r"^[A-Da-d][.)]\s+")


def _inline(text):
    """Markdown for one line, without the wrapping <p>."""
    h = _md(text).strip()
    return h[3:-4] if h.startswith("<p>") and h.endswith("</p>") and h.count("<p>") == 1 else h


def render(course, channel, lessons, work, out, intro):
    out.mkdir(parents=True, exist_ok=True)
    ok = [(li, L) for li, L in enumerate(lessons, 1) if "error" not in L]
    total = sum((L.get("info") or {}).get("duration") or 0 for _, L in ok)
    body, md_all, glossary, answers = [], [f"# {course}\n"], {}, []
    toc = []
    for li, L in ok:
        lw = work / L["id"]
        info = L.get("info") or {}
        review = json.loads((lw / "review.json").read_text()) if (lw / "review.json").exists() else {}
        notes = "\n\n".join(p.read_text() for p in sorted(lw.glob("part_*.md")))
        url, vid = info.get("webpage_url"), info.get("id")
        toc.append(f'<li><span class="n">{li:02d}</span><a href="#lesson-{li}">{html.escape(L["title"])}</a>'
                   f'<span class="d">{_hms(info.get("duration"))}</span></li>')
        head = (f'<section class="lesson" id="lesson-{li}"><div class="lesson-head">'
                f'<div class="kicker">Lesson {li}</div><h1>{html.escape(L["title"])}</h1>'
                f'<div class="meta">{_hms(info.get("duration"))}'
                + (f' · <a href="{html.escape(url)}">{html.escape(url)}</a>' if url else "")
                + f' · {html.escape((L.get("transcript") or {}).get("source") or "")}</div></div>')
        glance = ""
        if review.get("overview") or review.get("objectives"):
            glance = ('<div class="glance"><h4>At a glance</h4>' + _md(review.get("overview"))
                      + ("<h4 style='margin-top:6pt'>You will learn to</h4><ul>"
                         + "".join(f"<li>{_inline(o)}</li>" for o in review.get("objectives") or []) + "</ul>"
                         if review.get("objectives") else "") + "</div>")
        notes_html = md_to_html(notes, lw / "frames", f"work/{L['id']}/frames", url, vid) if notes else \
            "<p><em>Notes for this lesson are not ready yet; rerun the same command.</em></p>"
        rev = ""
        if review:
            qs = review.get("questions") or []
            terms = review.get("key_terms") or []
            for t in terms:
                glossary.setdefault(t.get("term", "").strip().lower(), (t.get("term", ""), t.get("meaning", ""), []))[2].append(li)
            rev = ('<section class="review"><h2>Lesson ' + str(li) + ' review</h2>'
                   + ("<h4>Summary</h4>" + _md(review.get("summary")) if review.get("summary") else "")
                   + ("<h4>Key terms</h4><table class='terms'>" + "".join(
                       f"<tr><td>{html.escape(t.get('term', ''))}</td><td>{_inline(t.get('meaning', ''))}</td></tr>" for t in terms)
                      + "</table>" if terms else "")
                   + ("<h4>Common mistakes</h4><ul>" + "".join(f"<li>{_inline(m)}</li>" for m in review.get("mistakes") or [])
                      + "</ul>" if review.get("mistakes") else "")
                   + ("<h4>Practice questions</h4>" + "".join(
                       f'<div class="q"><b>{li}.{qi}</b> {_inline(q.get("q", ""))}'
                       + ("<ol>" + "".join(f"<li>{_inline(OPT.sub('', o))}</li>" for o in q.get("options") or []) + "</ol>"
                          if q.get("options") else "") + "</div>" for qi, q in enumerate(qs, 1)) if qs else "")
                   + ('<div class="cheat"><h4>Cheat sheet</h4>' + _md(review.get("cheatsheet")) + "</div>"
                      if review.get("cheatsheet") else "")
                   + "</section>")
            for qi, q in enumerate(qs, 1):
                answers.append(f'<div class="a"><b>{li}.{qi}</b> {_inline(q.get("answer", ""))}'
                               + (f' <span style="color:var(--soft)">- {_inline(q.get("why", ""))}</span>' if q.get("why") else "")
                               + "</div>")
        body.append(head + glance + notes_html + rev + "</section>")
        md_all.append(f"\n\n# Lesson {li}: {L['title']}\n\n" + (f"{review.get('overview', '')}\n\n" if review else "")
                      + re.sub(r"\]\((frame_\d+\.jpg)\)", lambda m, d=L["id"]: f"](work/{d}/frames/{m.group(1)})", notes)
                      + (("\n\n## Review\n\n" + review.get("summary", "") + "\n\n### Cheat sheet\n\n" + review.get("cheatsheet", ""))
                         if review else ""))

    cover = (f'<section class="cover"><div><div class="kicker">Study guide</div><h1>{html.escape(course)}</h1>'
             + (f'<div class="by">from the lessons of {html.escape(channel)}</div>' if channel else "")
             + '</div><div><div class="meta">'
             + f"<div><b>{len(ok)}</b>lesson{'s' if len(ok) != 1 else ''}</div><div><b>{_hms(total)}</b>of video</div>"
             + f"<div><b>{sum(len(json.loads((work / L['id'] / 'review.json').read_text()).get('questions', [])) if (work / L['id'] / 'review.json').exists() else 0 for _, L in ok)}</b>practice questions</div>"
             + f"<div><b>{time.strftime('%d %b %Y')}</b>made</div></div>"
             + '<p class="fine">Notes written from the video lessons for personal study. The teaching, examples and '
               'screenshots belong to the original creator; watch and support the original course.</p></div></section>')
    front = '<section class="front">'
    if intro:
        front += ("<h1>About this course</h1>" + _md(intro.get("intro")) + "<h3>Roadmap</h3>" + _md(intro.get("roadmap"))
                  + "<h3>How to study with this guide</h3>" + _md(intro.get("how_to_study")))
    else:
        front += ("<h1>How to use this guide</h1>" + _md(
            "- Read a lesson's **At a glance** box first, then the notes.\n"
            "- Coloured boxes mark key ideas, examples, the tutor's tips and common mistakes.\n"
            "- `▶ m:ss` stamps jump to that moment in the video when something needs to be seen.\n"
            "- Try the practice questions before checking the answers at the back; revise with the cheat sheet."))
    front += f'<div class="toc{" own" if intro else ""}"><h3>Contents</h3><ol>' + "".join(toc) + (
        '<li><span class="n">—</span><a href="#glossary">Glossary</a></li>' if glossary else "") + (
        '<li><span class="n">—</span><a href="#answers">Answers</a></li>' if answers else "") + "</ol></div></section>"
    back = ""
    if glossary:
        rows = "".join(f"<tr><td>{html.escape(t)}</td><td>{_inline(m)}</td><td style='color:var(--soft);white-space:nowrap'>"
                       f"L{', L'.join(map(str, sorted(set(ls))))}</td></tr>" for t, m, ls in sorted(glossary.values(), key=lambda x: x[0].lower()))
        back += f'<section class="back" id="glossary"><h1>Glossary</h1><table class="terms">{rows}</table></section>'
    if answers:
        back += f'<section class="back answers" id="answers"><h1>Answers</h1>{"".join(answers)}</section>'

    katex = ("https://cdn.jsdelivr.net/npm/katex@0.16.11/dist/")
    page = f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>{html.escape(course)}</title>
<link rel="stylesheet" href="{katex}katex.min.css">
<script defer src="{katex}katex.min.js"></script>
<script defer src="{katex}contrib/auto-render.min.js"
 onload="renderMathInElement(document.body,{{delimiters:[{{left:'\\\\[',right:'\\\\]',display:true}},{{left:'\\\\(',right:'\\\\)',display:false}}],throwOnError:false}})"></script>
<style>{CSS.replace('{F}', FONTS.resolve().as_uri())}</style></head><body>
{cover}{front}{''.join(body)}{back}</body></html>"""
    h = out / "course.html"
    h.write_text(page)
    m = out / "course.md"
    m.write_text("".join(md_all))
    return {"html": h, "md": m}


def _chrome():
    env = os.environ.get("CONTENTKIT_CHROME")
    if env:
        return env
    for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "chrome", "brave-browser",
                 "microsoft-edge"):
        if shutil.which(name):
            return shutil.which(name)
    for p in ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
              "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
              "/Applications/Chromium.app/Contents/MacOS/Chromium",
              "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"):
        if Path(p).exists():
            return p
    raise SystemExit("no Chrome/Chromium found for the PDF (set CONTENTKIT_CHROME); course.html is ready to print")


def print_pdf(html_file, pdf):
    with tempfile.TemporaryDirectory() as prof:
        cmd = [_chrome(), "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
               f"--user-data-dir={prof}", "--no-pdf-header-footer", "--generate-pdf-document-outline",
               "--allow-file-access-from-files", "--virtual-time-budget=30000", "--run-all-compositor-stages-before-draw",
               f"--print-to-pdf={Path(pdf).resolve()}", Path(html_file).resolve().as_uri()]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    if not Path(pdf).exists():
        raise SystemExit(f"Chrome did not write the PDF: {proc.stderr.strip()[-400:]}")
    return pdf
