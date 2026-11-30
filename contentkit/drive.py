"""Google Drive delivery for clips, via rclone (resumable chunked uploads, no API quota games).

Drive layout (root = config `drive_root`, default "gdrive:ContentKit Clips"):

    Ready to Post/<Channel>/<YYYY-MM-DD> <source title>/
        01 <clip title>.mp4   01 <clip title>.jpg   01 <clip title>.srt   01 <clip title>.txt
    Held Back/<Channel>/...       clips that failed the campaign brief (reasons in the .txt)
    Posted/                       move a clip here after posting it (`contentkit drive posted ...`)
    clips.csv                     one row per clip: score, length, language, where it is, status
    README.txt                    how the folder works

Setup once: `rclone config` -> new remote "gdrive", type "drive" (an own OAuth client_id is
faster than rclone's shared one). `contentkit config drive_root "gdrive:Some Folder"` to move it.
"""
import csv
import io
import json
import re
import shutil
import subprocess
import time
from pathlib import Path

from . import config

# --tpslimit: rclone's shared Google client has a tiny per-minute quota; going over it gets
# 403 "Quota exceeded for quota metric 'Queries'" and rclone backs off for minutes (looks hung).
# Your own client_id in `rclone config` lifts that limit.
FLAGS = ["--transfers", "2", "--checkers", "2", "--retries", "5", "--low-level-retries", "10",
         "--drive-stop-on-upload-limit", "--tpslimit", "4", "--tpslimit-burst", "4"]
COLUMNS = ["created", "channel", "source_title", "source_url", "clip", "category", "title", "score", "seconds", "language",
           "layout", "status", "drive_folder", "problems"]
README = """ContentKit Clips - maintained by `contentkit clip`

Ready to Post/  finished 9:16 clips, newest source first. Each clip has:
                .mp4 (upload this), .jpg (cover), .srt (captions file), .txt (titles,
                captions and hashtags for YouTube / TikTok / Instagram / Facebook).
Held Back/      clips that broke a campaign rule; the .txt says which.
Posted/         drag a clip here once it is live (or run `contentkit drive posted <name>`).
clips.csv       index of every clip: open with Google Sheets to sort by score.
"""


_ROOTS = {}
_INIT = set()


def root():
    """The library root as an rclone path. Addressed by folder ID once known (cached in
    config `drive_ids`), so rclone doesn't walk the folder path on every call: that walk costs
    API queries, and the shared rclone client runs out of them quickly."""
    import os
    path = os.environ.get("CONTENTKIT_DRIVE_ROOT") or config.get("drive_root", "gdrive:ContentKit Clips")
    if path in _ROOTS:
        return _ROOTS[path]
    ids = config.get("drive_ids") or {}
    rid = ids.get(path) or _resolve_id(path)
    if rid and rid != ids.get(path):
        config.set_value("drive_ids", {**ids, path: rid})
    remote, _, sub = path.partition(":")
    _ROOTS[path] = f"{remote},root_folder_id={rid}:" if rid and "," not in remote else path
    return _ROOTS[path]


def _resolve_id(path):
    remote, _, sub = path.partition(":")
    if not sub.strip("/"):
        return None
    parent, _, name = sub.strip("/").rpartition("/")
    proc = _rc("lsjson", f"{remote}:{parent}", "--dirs-only", "--tpslimit", "2", check=False)
    try:
        return next((d["ID"] for d in json.loads(proc.stdout or "[]") if d["Name"] == name), None)
    except (json.JSONDecodeError, KeyError):
        return None


def rclone():
    exe = shutil.which("rclone") or str(Path.home() / ".local/bin/rclone")
    if not Path(exe).exists():
        raise SystemExit("rclone not found: install it (https://rclone.org/install/) and run `rclone config`")
    return exe


def _rc(*args, check=True, input=None):
    proc = subprocess.run([rclone(), *args], capture_output=True, text=True, input=input)
    if check and proc.returncode != 0:
        raise RuntimeError(f"rclone {' '.join(args[:2])} failed: {proc.stderr.strip()[-400:]}")
    return proc


def _safe(name, n=80):
    return re.sub(r"[\\/:*?\"<>|\n\r\t]+", " ", name or "").strip()[:n].strip() or "untitled"


def init():
    r = root()
    if r in _INIT:   # once per process: each check is an API query
        return r
    _INIT.add(r)
    for sub in ("Ready to Post", "Held Back", "Posted"):
        _rc("mkdir", f"{r}/{sub}")
    if _rc("lsf", f"{r}/README.txt", check=False).stdout.strip() == "":
        _rc("rcat", f"{r}/README.txt", input=README)
    return r


def _index_rows():
    proc = _rc("cat", f"{root()}/clips.csv", "--tpslimit", "4", check=False)
    if proc.returncode != 0 or not proc.stdout.strip():
        return []
    return list(csv.DictReader(io.StringIO(proc.stdout)))


def _write_index(rows):
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=COLUMNS, extrasaction="ignore")
    w.writeheader()
    w.writerows(rows)
    _rc("rcat", f"{root()}/clips.csv", "--tpslimit", "4", input=buf.getvalue())


def publish(job_dir, meta, made, rejected):
    """Upload rendered clips with readable names and add them to clips.csv."""
    try:
        r = init()
    except (RuntimeError, SystemExit) as exc:
        print(f"[drive] skipped: {exc}")
        return None
    channel = _safe(meta.get("uploader") or "Local videos", 60)
    date = meta.get("upload_date") or time.strftime("%Y%m%d")
    date = f"{date[:4]}-{date[4:6]}-{date[6:8]}" if re.fullmatch(r"\d{8}", date) else date
    folder = f"{date} {_safe(meta.get('title'), 70)}"
    stage = Path(job_dir) / "drive"
    if stage.exists():
        shutil.rmtree(stage)
    rows = []
    for kind, items in (("Ready to Post", made), ("Held Back", rejected)):
        if not items:
            continue
        dest = stage / kind
        dest.mkdir(parents=True, exist_ok=True)
        for d, rec in items:
            cat = f"{rec['category'].upper()} - " if rec.get("category") else ""
            base = f"{d.name[:2]} {cat}{_safe(rec.get('title') or d.name, 60)}"
            for src, ext in (("clip.mp4", ".mp4"), ("cover.jpg", ".jpg"), ("captions.srt", ".srt"), ("post.txt", ".txt")):
                if (d / src).exists():
                    try:
                        (dest / f"{base}{ext}").hardlink_to(d / src)
                    except OSError:
                        shutil.copy(d / src, dest / f"{base}{ext}")
            rows.append({"created": time.strftime("%Y-%m-%d %H:%M"), "channel": channel,
                         "source_title": meta.get("title"), "source_url": meta.get("url") or "", "clip": base,
                         "category": rec.get("category") or "", "title": rec.get("title"), "score": rec.get("score"), "seconds": rec["facts"]["seconds"],
                         "language": rec.get("language"), "layout": rec["facts"]["layout"],
                         "status": "ready" if kind == "Ready to Post" else "held back",
                         "drive_folder": f"{kind}/{channel}/{folder}", "problems": "; ".join(rec.get("problems") or [])})
        print(f"[drive] uploading {len(items)} clip(s) to {r}/{kind}/{channel}/{folder} ...")
        _rc("copy", str(dest), f"{r}/{kind}/{channel}/{folder}", *FLAGS)
    fresh = {(row["drive_folder"], row["clip"]) for row in rows}
    old = [x for x in _index_rows() if (x.get("drive_folder"), x.get("clip")) not in fresh]
    _write_index(old + rows)
    (Path(job_dir) / "drive.json").write_text(json.dumps({"root": r, "folder": f"{channel}/{folder}", "rows": rows},
                                                         indent=1, ensure_ascii=False))
    shutil.rmtree(stage, ignore_errors=True)
    print(f"[drive] done: {len(rows)} clip(s) in {r} (index: clips.csv)")
    return rows


def status():
    r = root()
    rows = _index_rows()
    lines = [f"{r}: {len(rows)} clip(s) indexed"]
    by = {}
    for x in rows:
        by.setdefault((x["channel"], x["status"]), 0)
        by[(x["channel"], x["status"])] += 1
    for (ch, st), k in sorted(by.items()):
        lines.append(f"  {ch:<30} {st:<10} {k}")
    size = _rc("size", r, "--json", check=False)
    if size.returncode == 0:
        info = json.loads(size.stdout)
        lines.append(f"  total {info.get('count')} files, {info.get('bytes', 0) / 1e9:.2f} GB")
    return "\n".join(lines)


def mark_posted(name):
    """Move every file of a clip (matched by name prefix) from Ready to Post to Posted."""
    r = root()
    rows = _index_rows()
    hits = [x for x in rows if name.lower() in (x["clip"] + " " + x["title"]).lower() and x["status"] == "ready"]
    if not hits:
        raise SystemExit(f"no ready clip matches '{name}'")
    for x in hits:
        src_dir = f"{r}/{x['drive_folder']}"
        dst_dir = f"{r}/Posted/{x['drive_folder'].split('/', 1)[1]}"
        files = [f for f in _rc("lsf", src_dir).stdout.splitlines() if f.startswith(x["clip"])]
        for f in files:
            _rc("moveto", f"{src_dir}/{f}", f"{dst_dir}/{f}")
        x["status"] = "posted"
        x["drive_folder"] = dst_dir[len(r) + 1:]
        print(f"posted: {x['clip']}")
    _write_index(rows)
