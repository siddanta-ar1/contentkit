"""Clip while it's happening: live streams and channels.

watch_live(url):    record the stream into N-second segments (streamlink, or yt-dlp), transcribe
                    each finished segment, score the moments that just ended, render the strong
                    ones and push them to Drive, while the stream keeps going. Latency is about
                    one segment plus processing (default 3 min segments -> clips ~5 min after
                    the moment).
watch_channel(url): poll a channel. A live stream starts watch_live; each new VOD/upload
                    gets the full `clip.run` pipeline. A ledger stops it re-doing old ones.
"""
import csv
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

from . import clip as C
from . import ff, ytdlp

LEDGER = Path.home() / ".contentkit" / "clips" / "ledger.json"


def _ledger():
    return json.loads(LEDGER.read_text()) if LEDGER.exists() else {}


def _remember(key, info):
    led = _ledger()
    led[key] = {**info, "at": time.strftime("%Y-%m-%d %H:%M")}
    LEDGER.parent.mkdir(parents=True, exist_ok=True)
    LEDGER.write_text(json.dumps(led, indent=1, ensure_ascii=False))


def _streamlink():
    venv = Path(sys.executable).with_name("streamlink")
    return str(venv) if venv.exists() else shutil.which("streamlink")


QUALITY = {"1080p": ("1080p60,1080p,720p60,720p,best", "best[height<=1080]/best"),
           "720p": ("720p60,720p,480p,best", "best[height<=720]/best[height<=1080]/best")}


def start_recorder(url, seg_dir, seg_seconds, browser=None, quality="1080p"):
    """-> (source process, ffmpeg segmenter process). Segments land in seg_dir, finished ones
    are listed in seg_dir/segments.csv (name,start,end)."""
    seg_dir.mkdir(parents=True, exist_ok=True)
    sl = _streamlink()
    if sl:
        src_cmd = [sl, "--stdout", "--retry-streams", "10", "--retry-max", "30", "--hls-playlist-reload-attempts", "10",
                   "--stream-segment-timeout", "60", url, QUALITY[quality][0]]
    else:
        exe = ytdlp.binary()
        src_cmd = [exe, *ytdlp.base_args(exe), "-f", QUALITY[quality][1], "-o", "-", "--no-part", url]
        if browser:
            src_cmd[1:1] = ["--cookies-from-browser", browser]
    src = subprocess.Popen(src_cmd, stdout=subprocess.PIPE, stderr=open(seg_dir / "source.log", "ab"))
    seg = subprocess.Popen(["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", "pipe:0", "-map", "0:v:0", "-map", "0:a:0",
                            "-c", "copy", "-f", "segment", "-segment_time", str(seg_seconds), "-segment_format", "mpegts",
                            "-segment_list", str(seg_dir / "segments.csv"), "-segment_list_type", "csv",
                            "-reset_timestamps", "1", str(seg_dir / "seg_%05d.ts")],
                           stdin=src.stdout, stderr=open(seg_dir / "ffmpeg.log", "ab"))
    src.stdout.close()
    return src, seg


def _finished(seg_dir, final=False):
    """Finished segments of every recorder run (run_00, run_01, ... after reconnects) on one
    timeline. A dead run's last segment, which ffmpeg never listed, is included too; for the
    run still recording only when final=True (its recorder has stopped)."""
    runs = sorted(p for p in seg_dir.glob("run_*") if p.is_dir()) or [seg_dir]
    out, offset = [], 0.0
    for k, run in enumerate(runs):
        f = run / "segments.csv"
        rows = [(run / r[0], float(r[1]), float(r[2])) for r in csv.reader(f.read_text().splitlines())
                if len(r) >= 3] if f.exists() else []
        if final or k < len(runs) - 1:
            listed = {p.name for p, _, _ in rows}
            end = rows[-1][2] if rows else 0.0
            for p in sorted(run.glob("seg_*.ts")):
                if p.name in listed or p.stat().st_size < 100_000:
                    continue
                try:
                    d = ff.duration(p)
                except Exception:
                    continue
                rows.append((p, end, end + d))
                end += d
        out += [(p, s + offset, e + offset) for p, s, e in rows]
        if rows:
            offset += rows[-1][2]
    return out


def _still_live(url, browser=None):
    try:
        return C.source_info(url, browser).get("live_status") == "is_live"
    except Exception:
        return False


def _concat_input(segs, s, e, work):
    """Input args covering [s, e] of the stream timeline + the timeline time they start at."""
    use = [x for x in segs if x["end"] > s - 1 and x["start"] < e + 1]
    lst = work / f"concat_{int(s)}.txt"
    # absolute paths: the concat demuxer resolves relative ones against the list file's folder
    lst.write_text("".join(f"file '{Path(x['path']).resolve()}'\n" for x in use))
    return ["-f", "concat", "-safe", "0", "-i", str(lst.resolve())], use[0]["start"]


def _caption_pass(input_args, base, c, lang, model):
    """Re-transcribe just the clip window with the caption-quality model."""
    s, e = c["start"] - 0.3, c["end"] + 0.5
    samples = C.load_audio(None, ["-ss", f"{max(s - base, 0):.2f}", "-t", f"{e - s:.2f}", *input_args])
    return C.transcribe(samples, model, lang, offset=max(s, base))


def watch_live(url, brief=None, out_root=C.OUT_ROOT, seg_seconds=180, language="auto", script="auto",
               model="auto", llm="auto", llm_model=None, per_segment=2, min_score=55, layout="auto",
               style="pop", browser=None, drive=True, max_hours=12.0, title_seconds=None, from_dir=None,
               detect_model="base"):
    """Record and clip a live stream until it ends (or max_hours). from_dir re-processes an
    existing recording folder (for testing / catching up) instead of recording.

    Two passes keep it real time on a CPU: `detect_model` (fast, rough) transcribes the whole
    stream only to find moments; `model` (good) re-transcribes just the chosen clips for captions."""
    brief = brief or C.load_brief()
    info = C.source_info(url, browser) if url else {}
    meta = {"title": info.get("title") or "Live stream", "uploader": info.get("channel") or info.get("uploader"),
            "url": info.get("webpage_url") or url, "id": info.get("id") or "live", "offset": 0.0,
            "upload_date": time.strftime("%Y%m%d")}
    if from_dir:
        job_dir = Path(from_dir).parent
        seg_dir = Path(from_dir)
        procs = None
    else:
        job_dir = Path(out_root) / f"live-{C.slug(meta['uploader'] or meta['id'], 30)}-{time.strftime('%Y%m%d-%H%M')}"
        seg_dir = job_dir / "segments"
        C.log(f"recording {meta['title']} ({meta['uploader']}) in {seg_seconds}s segments -> {seg_dir}")
        procs = start_recorder(url, seg_dir / "run_00", seg_seconds, browser)
    (job_dir / "work").mkdir(parents=True, exist_ok=True)
    runs, stopping = 0, False
    lang = None if language == "auto" else language
    timeline = {"language": lang, "segments": []}
    levels, segs, taken, made_all, rejected_all = [], [], [], [], []
    backend = C.llm_backend(llm)
    started, k = time.time(), 0
    while True:
        alive = procs is not None and procs[1].poll() is None
        done = _finished(seg_dir, final=not alive)
        new = done[len(segs):]
        if not new:
            if not alive:
                # big streams' feeds drop for a moment ("Stream ended"): reconnect while it's live
                if procs is not None and not stopping and runs < 30 and _still_live(url, browser):
                    runs += 1
                    C.log(f"feed dropped but the stream is still live: reconnecting (#{runs})")
                    time.sleep(3)
                    procs = start_recorder(url, seg_dir / f"run_{runs:02d}", seg_seconds, browser)
                    continue
                break
            if time.time() - started > max_hours * 3600 and not stopping:
                C.log("max hours reached: stopping the recorder")
                stopping = True
                for p in procs:
                    p.terminate()
                continue
            time.sleep(5)
            continue
        for path, st, en in new:
            if not path.exists() or en - st < 5:
                segs.append({"path": str(path), "start": st, "end": en})
                continue
            samples = C.load_audio(path)
            lvl = C.loudness(samples)
            want = int(round((en - st) / 0.5))
            lvl = np.pad(lvl, (0, max(want - len(lvl), 0)), mode="edge")[:want] if len(lvl) else np.full(want, -60.0)
            levels.append(lvl)
            if timeline["language"] is None:
                lang, prob = C.detect_language(samples, detect_model)
                timeline["language"] = lang
                C.log(f"language: {lang} ({prob:.0%})")
            part = C.transcribe(samples, detect_model, timeline["language"], offset=st)
            timeline["segments"] += part["segments"]
            segs.append({"path": str(path), "start": st, "end": en})
            C.log(f"segment {len(segs)} ({C.fmt_t(st)}-{C.fmt_t(en)}): {len(part['segments'])} lines")
            if script == "auto":
                script = "roman" if timeline["language"] == "hi" else "native"

            # score the windows that end in this segment, against everything heard so far
            duration = segs[-1]["end"]
            sig = C.build_signals(duration, np.concatenate(levels), timeline)
            t_min = segs[-2]["start"] if len(segs) > 1 else 0.0
            pool = C.candidates(timeline, sig, brief, t_min=t_min, end_after=st)
            if backend and pool:
                ranked, failed = C.llm_rank(timeline, sig, meta, brief, backend, llm_model, workers=1,
                                            chunk_s=seg_seconds * 2 + 60, per_chunk=per_segment, t_min=t_min,
                                            end_after=st, script=script)
                pool = ranked + (pool if failed else [])
            picks = C.pick(pool, per_segment, min_score, taken)
            for c in picks:
                k += 1
                taken.append(c)
                c["text"] = C.window_text(timeline, c["start"], c["end"])
                if not c.get("title"):
                    c["title"] = " ".join(c["text"].split()[:8])
                d = job_dir / "clips" / f"{k:02d}_{C.slug(C.to_hinglish(c['title']), 40)}"
                C.log(f"  clip #{k} at {C.fmt_t(c['start'])} score {c['score']}: {c['title']}")
                input_args, base = _concat_input(segs, c["start"] - 0.5, c["end"] + 0.6, job_dir / "work")
                v = next(s for s in ff.probe(segs[-1]["path"])["streams"] if s["codec_type"] == "video")
                try:
                    cap_model = C.pick_model(model, timeline["language"])
                    words_src = _caption_pass(input_args, base, c, timeline["language"], cap_model) \
                        if cap_model != detect_model else timeline
                    if words_src is not timeline and words_src["segments"]:
                        c["text"] = " ".join(x["text"] for x in words_src["segments"])
                    facts = C.render_clip(input_args, int(v["width"]), int(v["height"]), c, words_src, d, brief,
                                          script, style, layout, title_seconds, base=base)
                except RuntimeError as exc:
                    C.log(f"  render failed: {str(exc)[-300:]}")
                    continue
                rec = C.write_post_files(d, c, facts, meta, brief, timeline["language"], script, c["text"])
                rec["problems"] = C.gate(c, facts, brief, c["text"])
                (d / "clip.json").write_text(json.dumps(rec, indent=1, ensure_ascii=False), encoding="utf-8")
                batch = ([], [(d, rec)]) if rec["problems"] else ([(d, rec)], [])
                made_all += batch[0]
                rejected_all += batch[1]
                if drive:
                    from . import drive as gdrive
                    gdrive.publish(job_dir, meta, *batch)
        (job_dir / "transcript.json").write_text(json.dumps(timeline, ensure_ascii=False))
    C.report(job_dir, meta, made_all, rejected_all, brief, time.time() - started)
    C.log(f"stream finished: {len(made_all)} clip(s) in {job_dir}")
    return job_dir


def watch_channel(url, every_minutes=15, backfill=1, live=True, **kw):
    """Poll a channel / playlist URL forever: clip new VODs and (optionally) live streams."""
    first = not any(k.startswith(url + "|") for k in _ledger())
    while True:
        args = ["-J", "--flat-playlist", "--playlist-end", "8"]
        proc = ytdlp.run(args, url)
        try:
            info = json.loads(proc.stdout) if proc.stdout.strip() else {}
        except json.JSONDecodeError:
            info = {}
        entries = info.get("entries") or ([info] if info.get("id") else [])
        seen = _ledger()
        fresh = [e for e in entries if f"{url}|{e.get('id')}" not in seen]
        if first and len(fresh) > backfill:
            for e in fresh[backfill:]:   # old backlog: remember without clipping
                _remember(f"{url}|{e.get('id')}", {"title": e.get("title"), "skipped": "backlog"})
            fresh = fresh[:backfill]
        first = False
        for e in fresh:
            link = e.get("webpage_url") or e.get("url") or url
            status = e.get("live_status") or ("is_live" if e.get("is_live") else None)
            key = f"{url}|{e.get('id')}"
            if status == "is_upcoming":
                continue
            if status == "is_live":
                if not live:
                    continue
                C.log(f"LIVE now: {e.get('title')}")
                job = watch_live(link, **{k: v for k, v in kw.items() if k in (
                    "brief", "out_root", "language", "script", "model", "llm", "llm_model", "layout", "style",
                    "browser", "drive", "title_seconds")})
                _remember(key, {"title": e.get("title"), "job": str(job), "live": True})
                continue
            C.log(f"new video: {e.get('title')}")
            try:
                job, clips = C.run(link, **kw)
                _remember(key, {"title": e.get("title"), "job": str(job), "clips": len(clips)})
            except SystemExit as exc:
                C.log(f"  failed: {exc}")
                _remember(key, {"title": e.get("title"), "error": str(exc)[:300]})
        C.log(f"next check in {every_minutes} min")
        time.sleep(every_minutes * 60)


def watch_topic(topic, top=3, every_minutes=10, platform_urls=(), max_streams=None, **kw):
    """Keep the `top` most-watched live streams about `topic` clipped at the same time.
    Each stream runs in its own process with its share of the CPU; when one ends, the next
    most-watched stream that isn't done yet takes its slot. Extra URLs (e.g. TikTok lives)
    are added to the queue first."""
    import os
    from . import discover
    running, done = {}, set()
    cores = os.cpu_count() or 4
    out_root = Path(kw.get("out_root") or C.OUT_ROOT)
    out_root.mkdir(parents=True, exist_ok=True)
    started = 0
    while True:
        for key, (proc, row) in list(running.items()):
            if proc.poll() is not None:
                C.log(f"[{row['channel']}] finished (exit {proc.returncode})")
                done.add(key)
                del running[key]
        if max_streams and started >= max_streams and not running:
            break
        if len(running) < top and not (max_streams and started >= max_streams):
            queue = [{"url": u, "channel": u.split("@")[-1].split("/")[0] if "@" in u else u, "viewers": 0,
                      "followers": 0, "title": "", "platform": "other", "id": u} for u in platform_urls]
            try:
                queue += discover.youtube_live(topic, top=top * 3)
            except Exception as exc:
                C.log(f"discovery failed: {exc}")
            (out_root / "live_ranking.json").write_text(json.dumps(queue, indent=1, ensure_ascii=False))
            C.log("live now, most watched first:\n" + discover.table([q for q in queue if q["platform"] == "youtube"][:10]))
            for row in queue:
                key = row.get("channel") or row["id"]
                if len(running) >= top or (max_streams and started >= max_streams):
                    break
                if key in running or key in done:
                    continue
                env = dict(os.environ, CONTENTKIT_THREADS=str(max(1, cores // top)))
                log = out_root / f"{C.slug(key, 30)}.log"
                cmd = [sys.executable, "-m", "contentkit", "clip", row["url"], "--live"]
                for flag, val in (("--lang", kw.get("language")), ("--model", kw.get("model")),
                                  ("--segment", kw.get("seg_seconds")), ("--llm", kw.get("llm")),
                                  ("--min-score", kw.get("min_score")), ("--per-segment", kw.get("per_segment")),
                                  ("--max-hours", kw.get("max_hours")), ("--out", str(out_root)),
                                  ("--brief", kw.get("brief_path")), ("--detect-model", kw.get("detect_model")),
                                  ("--min", kw.get("min_seconds")), ("--max", kw.get("max_seconds"))):
                    if val not in (None, "", "auto") or flag == "--lang" and val:
                        cmd += [flag, str(val)]
                if not kw.get("drive", True):
                    cmd.append("--no-drive")
                C.log(f"start clipping {row['channel']} ({row['viewers']:,} watching): {row['url']}")
                running[key] = (subprocess.Popen(cmd, stdout=open(log, "ab"), stderr=subprocess.STDOUT, env=env), row)
                started += 1
        time.sleep(every_minutes * 60 if running else 60)
