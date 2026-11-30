"""Viggle Remake: swap the people in a video for your own characters, keeping the motion,
camera and timing. https://docs.viggle.ai/v1/video/remake

Keys come from $VIGGLE_API_KEY, else ~/.contentkit/secrets.env (VIGGLE_API_KEY, VIGGLE_API_KEY_2, ...).
With several keys, a submit that hits INSUFFICIENT_CREDITS moves on to the next one; a job is then
polled and downloaded with the key that created it (Viggle only shows a job to its own key).
Pricing is per driving-video second: normal 1 credit, planner 5, agent 10 (1 credit = $0.01).
Results are deleted by Viggle 24 h after the job ends, so they are downloaded straight away.
"""
import json
import os
import subprocess
import time
from pathlib import Path

import requests

BASE = "https://apis.viggle.ai/v1"
SECRETS = Path.home() / ".contentkit" / "secrets.env"
MODES = {"normal": (5, 16, 1), "planner": (5, 16, 5), "agent": (5, 60, 10)}  # min s, max s, credits/s
RETRYABLE_HTTP = {408, 429, 500, 503}


class ViggleError(RuntimeError):
    pass


def api_keys():
    if os.environ.get("VIGGLE_API_KEY"):
        return [os.environ["VIGGLE_API_KEY"]]
    keys = []
    if SECRETS.exists():
        for line in SECRETS.read_text().splitlines():
            name, _, val = line.strip().partition("=")
            if name.startswith("VIGGLE_API_KEY") and val.strip():
                keys.append(val.strip().strip("'\""))
    if not keys:
        raise ViggleError(f"no Viggle key: set VIGGLE_API_KEY or add VIGGLE_API_KEY=sk-... to {SECRETS}")
    return keys


def _tag(key):
    return f"key {api_keys().index(key) + 1}" if key in api_keys() else "key"


def _headers(key):
    return {"Authorization": f"Bearer {key}"}


def _error(r):
    try:
        e = r.json().get("error", {})
        return f"HTTP {r.status_code} {e.get('code')}: {e.get('message')} (request {e.get('request_id')})"
    except ValueError:
        return f"HTTP {r.status_code}: {r.text[:300]}"


def _duration(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                          "-of", "csv=p=0", str(path)], capture_output=True, text=True, check=True)
    return float(out.stdout.strip())


def estimate(video, mode="planner"):
    lo, hi, rate = MODES[mode]
    secs = _duration(video)
    if not lo <= secs <= hi:
        raise ViggleError(f"{mode} mode needs a {lo}-{hi} s driving video; this one is {secs:.2f} s "
                          f"(trim it with ffmpeg, or use agent mode for up to 60 s)")
    credits = -(-int(secs * 1000) // 1000) * rate  # rounded-up seconds
    return secs, credits


def submit(video, characters, prompt=None, mode="planner", watermark=False, tries=5, log=print):
    """POST /v1/videos with uploaded files, trying each key until one has credits.
    Returns (job id, key)."""
    if mode not in MODES:
        raise ViggleError(f"mode must be one of {', '.join(MODES)}")
    if not 1 <= len(characters) <= 10:
        raise ViggleError("give 1-10 character images")
    data = {"enhance_mode": mode, "watermark": str(bool(watermark)).lower()}
    if prompt:
        data["prompt"] = prompt
    for key in api_keys():
        try:
            return _submit(key, video, characters, data, tries), key
        except ViggleError as e:
            if "INSUFFICIENT_CREDITS" not in str(e):
                raise
            log(f"  {_tag(key)}: out of credits, trying the next key")
    raise ViggleError("every Viggle key is out of credits")


def _submit(key, video, characters, data, tries):
    for attempt in range(tries):
        files = [("driving_video", (Path(video).name, open(video, "rb"), "video/mp4"))]
        files += [("character_image", (Path(c).name, open(c, "rb"), "application/octet-stream"))
                  for c in characters]
        try:
            r = requests.post(f"{BASE}/videos", headers=_headers(key), data=data, files=files, timeout=660)
        finally:
            for _, (_, fh, _) in files:
                fh.close()
        if r.ok:
            return r.json()["id"]
        if r.status_code not in RETRYABLE_HTTP or attempt == tries - 1:
            raise ViggleError(_error(r))
        time.sleep(float(r.headers.get("Retry-After") or 2 ** attempt * 3))


def status(job_id, key):
    r = requests.get(f"{BASE}/videos/{job_id}", headers=_headers(key), timeout=60)
    if not r.ok:
        raise ViggleError(_error(r))
    return r.json()


def wait(job_id, key, every=10, limit=2.5 * 3600, log=print):
    t0, last = time.time(), None
    while time.time() - t0 < limit:
        try:
            job = status(job_id, key)
        except (requests.RequestException, ViggleError) as e:  # transient: keep polling
            log(f"  poll error ({e}); retrying")
            time.sleep(every)
            continue
        s = job["status"]
        note = s if s != "queued" else f"queued (position {job.get('queue_position')}, " \
                                        f"~{job.get('estimated_wait_seconds')} s)"
        if note != last:
            log(f"  {job_id}: {note}")
            last = note
        if s == "ready":
            return job
        if s in ("failed", "cancelled"):
            err = job.get("error") or {}
            raise ViggleError(f"job {s}: {err.get('code')} {err.get('message', '')}".strip())
        time.sleep(every)
    raise ViggleError(f"gave up waiting on {job_id}; check it later with `contentkit remake --resume {job_id}`")


def owner(job_id):
    """The key that can see this job (for --resume)."""
    for key in api_keys():
        try:
            status(job_id, key)
            return key
        except ViggleError:
            continue
    raise ViggleError(f"none of the keys can see {job_id}")


def download(job_id, key, dest):
    job = status(job_id, key)  # fresh signed URL (valid 1 h)
    url = job.get("video_url")
    if not url:
        raise ViggleError("no video_url: the result has expired (Viggle keeps results 24 h)")
    dest = Path(dest)
    with requests.get(url, stream=True, timeout=300) as r:
        r.raise_for_status()
        with open(dest, "wb") as f:
            for chunk in r.iter_content(1 << 20):
                f.write(chunk)
    return dest


def restore_audio(remade, original, out):
    """Viggle's file may lack (or re-encode) the sound: put the original track back, trimmed to fit."""
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(remade), "-i", str(original),
                    "-map", "0:v:0", "-map", "1:a:0?", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
                    "-shortest", "-movflags", "+faststart", str(out)], check=True)
    return Path(out)


def remake(video, characters, out, prompt=None, mode="planner", watermark=False, resume=None, log=print):
    """Whole run: check, submit, wait, download, restore audio. Writes <out> and <out>.json."""
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    if resume:
        job_id, key = resume, owner(resume)
    else:
        secs, credits = estimate(video, mode)
        log(f"Viggle Remake ({mode}): {secs:.2f} s driving video, ~{credits} credits (${credits / 100:.2f})")
        job_id, key = submit(video, characters, prompt, mode, watermark, log=log)
        log(f"  submitted {job_id} with {_tag(key)}")
    job = wait(job_id, key, log=log)
    raw = download(job_id, key, out.with_suffix(".viggle.mp4"))
    restore_audio(raw, video, out)
    meta = {"job": job_id, "mode": mode, "video": str(video), "characters": [str(c) for c in characters],
            "prompt": prompt, "key": _tag(key), "raw": str(raw), "output": str(out), "completed_at": job.get("completed_at")}
    out.with_suffix(".json").write_text(json.dumps(meta, indent=2))
    log(f"done: {out}")
    return out
