"""Whop clipping campaigns through Whop's official developer API -> rule-checked clips in an upload folder.

    contentkit whop list                          # open clipping bounties your key can see
    contentkit whop show <bounty_id>              # full details + the rules read from the brief
    contentkit whop make <bounty_id> -n 3         # find the source video, clip it by the rules, fill upload/
    contentkit whop make <bounty_id> --video URL  # the brief names no video (or you want another one)
    contentkit whop make --file bounty.json       # work from a saved API response (offline / testing)

API (read 2026-11-30 from docs.whop.com): base https://api.whop.com/api/v1, `Authorization: Bearer <key>`,
`Api-Version-Date` header. Whop has no "Content Rewards campaign" endpoint; clipping campaigns are Bounties
(`business_goal_type: clipping`), whose rules are the free-text `description` and whose pay is per accepted
submission (`gross_reward_amount`). Key: Whop dashboard -> Developer -> Account API Keys (read-only bounty
access is enough), then `contentkit config whop_api_key <key>` or WHOP_API_KEY. This module only reads; it
never creates or submits anything on Whop.

Folder per campaign, content/whop/<slug>/:
    bounty.json      the API response, as read
    RULES.md         every rule found, and whether the edit enforces it, checks it, or you must check it
    brief.yaml       the clip brief built from those rules (usable with `contentkit clip --brief`)
    upload/          clips that pass every automatic check: NN_title/{clip.mp4, cover.jpg, captions.srt, post.txt}
    held_back/       clips that broke a rule (reason in clip.json "problems")
    (upload/, UPLOAD.md and RULES.md are also copied to the shared Drive folder DRIVE_ROOT/<slug>/)
    UPLOAD.md        what's ready, the caption to paste, and the by-hand checklist
    work/            download + transcript cache (safe to delete after uploading)
"""
import json
import os
import re
import shutil
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from . import config
from .campaigns import rules_from_text

API = "https://api.whop.com/api/v1"
API_DATE = "2026-07-23"
OUT_ROOT = Path("content/whop")
DRIVE_ROOT = "gdrive:ContentKit Clips/Whop Campaigns"  # link-shared with the person who posts; override: whop_drive_root
UA = "contentkit-whop/0.1"


def log(msg):
    print(f"[whop] {msg}", flush=True)


# --- API -----------------------------------------------------------------------------------------

def api_key():
    key = os.environ.get("WHOP_API_KEY") or config.get("whop_api_key")
    if not key:
        raise SystemExit("no Whop API key. Create one at https://whop.com/dashboard/developer (Account API Keys),\n"
                         "then: contentkit config whop_api_key <key>   (or export WHOP_API_KEY=...)")
    return key


def _get(path, params=None):
    url = f"{API}{path}" + (f"?{urllib.parse.urlencode(params)}" if params else "")
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {api_key()}", "Accept": "application/json",
                                               "Api-Version-Date": API_DATE, "User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=40) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")[:400]
        hint = {401: "key invalid or expired", 403: "key lacks permission to read bounties",
                404: "no such bounty (or not visible to this key)"}.get(e.code, "")
        raise SystemExit(f"Whop API {e.code} on {path}: {hint}\n{body}")


def list_bounties(goal="clipping", status="open", max_pages=20):
    """Bounties visible to the key, filtered here (the list endpoint's filters vary by version)."""
    out, after = [], None
    for _ in range(max_pages):
        page = _get("/bounties", {"first": 50, **({"after": after} if after else {})})
        rows = page.get("data", page if isinstance(page, list) else [])
        out += rows
        info = page.get("page_info") or {} if isinstance(page, dict) else {}
        after = info.get("end_cursor")
        if not (info.get("has_next_page") and after):
            break
    if goal:
        out = [b for b in out if (b.get("business_goal_type") or "") in (goal, "")]
    if status:
        out = [b for b in out if (b.get("status") or status) == status]
    return out


def get_bounty(bounty_id):
    bounty_id = bounty_id.rstrip("/").rsplit("/", 1)[-1].split("?")[0]  # a pasted Whop link works too
    b = _get(f"/bounties/{bounty_id}")
    return b.get("data", b) if isinstance(b, dict) and "id" not in b else b


# --- reading the rules ---------------------------------------------------------------------------

URL_RX = r"https?://[^\s<>()\"']+"
VIDEO_HOSTS = ("youtube.com", "youtu.be", "twitch.tv", "kick.com", "drive.google.com", "dropbox.com", "vimeo.com",
               "streamable.com", "tiktok.com", "instagram.com", "x.com", "twitter.com", "rumble.com", "frame.io")
REFERENCE_WORDS = r"example|reference|inspiration|like this|similar to|style|sample|good clip|viral clip"
SOURCE_WORDS = r"source|footage|clip (from|this|these)|stream|vod|podcast|episode|video to clip|raw|content library|use (this|these)"
PLATFORMS = {"tiktok": r"tiktok", "instagram": r"instagram|\big\b|reels?", "youtube": r"youtube|shorts",
             "x": r"\bx\.com|twitter|\bon x\b", "facebook": r"facebook|\bfb\b"}
BANNED_RX = r"(?:don'?t|do not|never|no)\s+(?:say|mention|use|include|show)\s+([\"“'])?([^\"”'.,;\n]{2,40})"


def _secs(num, unit):
    return float(num) * (60 if unit and unit.lower().startswith("m") else 1)


def length_rules(text):
    """(min_s, max_s) from phrases like '15-60 seconds', 'under 60s', 'at least 10 sec', 'max 1 min'."""
    # only lines about the clip's own length: "hook them in 1-2 seconds" is not a length rule
    low = "\n".join(l for l in text.lower().splitlines()
                    if re.search(r"clip|video|short|reel|length|long|duration", l) and not re.search(r"hook|first|within", l))
    unit = r"(s|sec|secs|seconds?|m|mins?|minutes?)\b"
    lo = hi = None
    m = re.search(rf"(\d+(?:\.\d+)?)\s*(?:{unit})?\s*(?:-|–|to)\s*(\d+(?:\.\d+)?)\s*{unit}", low)
    if m:
        u = m.group(4)
        lo, hi = _secs(m.group(1), m.group(2) or u), _secs(m.group(3), u)
    m = re.search(rf"(?:under|less than|shorter than|no longer than|max(?:imum)?|up to|at most|<)\s*(\d+(?:\.\d+)?)\s*{unit}", low)
    if m:
        hi = _secs(m.group(1), m.group(2)) - (1 if re.search(r"under|less than|shorter than|<", m.group(0)) else 0)
    m = re.search(rf"(?:at least|min(?:imum)?|longer than|over|>)\s*(\d+(?:\.\d+)?)\s*{unit}", low)
    if m:
        lo = _secs(m.group(1), m.group(2))
    return lo, hi


TS = r"\d{1,2}:\d{2}(?::\d{2})?"


def avoid_ranges(text):
    """'Do NOT use 13:58 – 15:09', 'don't use 29:50 to the end' -> ["13:58-15:09", "29:50-end"]."""
    out = []
    for line in (text or "").splitlines():
        if not re.search(r"(do not|don'?t|never|not) (use|clip|include)|\bskip\b|\bad\b|ending|credits|spoiler", line, re.I):
            continue
        for m in re.finditer(rf"({TS})\s*(?:-|–|—|to)\s*(?:the\s+)?({TS}|end\b)", line, re.I):
            out.append(f"{m.group(1)}-{m.group(2).lower()}")
    return list(dict.fromkeys(out))


def video_links(text):
    """Links in the brief that point at video hosts, each tagged source/reference by the words around it."""
    out = []
    for m in re.finditer(URL_RX, text or ""):
        url = m.group(0).rstrip(".,;:!?)]")
        if not any(h in url.lower() for h in VIDEO_HOSTS):
            continue
        ctx = text[max(0, m.start() - 120): m.start()].lower()
        line = ctx.rsplit("\n", 1)[-1]
        if re.search(REFERENCE_WORDS, line) or (not re.search(SOURCE_WORDS, line) and re.search(REFERENCE_WORDS, ctx)):
            kind = "reference"
        elif re.search(SOURCE_WORDS, ctx):
            kind = "source"
        else:
            kind = "unclear"
        out.append({"url": url, "kind": kind})
    return list({x["url"]: x for x in out}.values())


def analyse(b):
    """Everything the brief says that an edit has to follow, with how each rule gets handled."""
    title, text = b.get("title") or "", b.get("description") or ""
    whole = f"{title}\n{text}"
    low = whole.lower()
    lo, hi = length_rules(whole)
    handles = list(dict.fromkeys(re.findall(r"(?<![\w.])@[A-Za-z0-9_.]{2,30}", whole)))
    tags = list(dict.fromkeys(t for t in re.findall(r"(?<![\w&])#[A-Za-z0-9_]{2,40}", whole) if t.lower() != "#ad"))
    only = [l for l in low.splitlines() if re.search(r"\bonly\b", l) and re.search(r"post|platform|shorts|tiktok|reels", l)]
    plats = [p for p, rx in PLATFORMS.items() if re.search(rx, "\n".join(only) if only else low)]
    found = [(q, w) for q, w in re.findall(BANNED_RX, low) if not re.match(r"\s*\d", w)]  # "don't use 13:58-..." is a range
    banned = [w.strip() for q, w in found if q]       # a quoted phrase can be matched in the transcript
    judge = [w.strip() for q, w in found if not q]    # "competitor brands": a judgement call, so by hand
    links = video_links(text)
    avoid = avoid_ranges(text)
    rules = []  # (rule, how): how = edit (enforced by the render) | check (auto-checked) | manual

    def add(rule, how):
        rules.append({"rule": rule, "how": how})

    if lo or hi:
        add(f"length {lo or 0:g}-{hi or '?'} s", "edit")
    for r in avoid:
        add(f"never use {r} of the source", "edit")
    for h in handles[:1]:
        add(f"credit {h} on screen and in the caption", "edit")
    if tags:
        add(f"hashtags {' '.join(tags[:5])} first in the caption", "edit")
    add("#ad first in the caption + on-screen Ad label (paid clip: FTC, Whop/Content Rewards terms)", "edit")
    add("burned-in captions", "edit" if not re.search(r"no (captions|subtitles)", low) else "manual")
    for w in banned:
        add(f"don't say/show \"{w}\"", "check")
    for w in judge:
        add(f"don't mention {w}", "manual")
    if plats:
        add(f"post on: {', '.join(plats)}", "manual")
    for r in rules_from_text(text):
        if not any(k in r for k in ("#ad", "hashtag", "captions", "tag the creator")):
            add(r, "manual")
    add("post from your own connected account, then submit the post URL on Whop", "manual")
    return {
        "id": b.get("id"), "title": title, "status": b.get("status"), "goal": b.get("business_goal_type"),
        "reward": b.get("gross_reward_amount"), "net_reward": b.get("net_reward_amount"),
        "currency": (b.get("currency") or "").upper(), "spots_remaining": b.get("spots_remaining"),
        "budget": b.get("budget_amount"), "per_user_limit": b.get("accepted_submissions_per_user_limit"),
        "deliverables": b.get("accepted_deliverable_types") or [], "countries": b.get("allowed_country_codes") or [],
        "min_seconds": lo, "max_seconds": hi, "credit": handles[0] if handles else None, "handles": handles,
        "hashtags": tags, "platforms": plats, "banned_words": banned, "links": links, "rules": rules, "avoid": avoid,
        "description": text,
    }


def brief_for(a):
    """A contentkit clip brief (clip.load_brief format) from the analysis."""
    lo, hi = a["min_seconds"] or 15, a["max_seconds"] or 59
    if hi < lo:
        lo, hi = hi, lo
    return {
        "name": a["title"], "min_seconds": lo, "max_seconds": hi, "target_seconds": round((lo + hi) / 2),
        "credit": a["credit"], "credit_on_screen": bool(a["credit"]),
        "hashtags_required": a["hashtags"][:5], "hashtags_max": max(5, len(a["hashtags"][:5])),
        "disclosure": True, "captions": not any(r["rule"] == "burned-in captions" and r["how"] == "manual" for r in a["rules"]),
        "banned_words": a["banned_words"],
        "platforms": [p for p in a["platforms"] if p in ("youtube", "tiktok", "instagram", "facebook")]
        or ["youtube", "tiktok", "instagram"],
        "min_score": 45,
        "avoid": a.get("avoid") or [],
    }


def rules_md(a):
    how = {"edit": "enforced by the edit", "check": "checked on every clip", "manual": "**check by hand**"}
    money = f"{a['reward']} {a['currency']}".strip() if a["reward"] is not None else "?"
    lines = [f"# {a['title']}", "", f"Whop bounty `{a['id']}` · {a['goal'] or '?'} · {a['status'] or '?'}",
             f"Pay per accepted submission: {money} (net {a['net_reward'] if a['net_reward'] is not None else '?'}) · "
             f"spots left {a['spots_remaining'] if a['spots_remaining'] is not None else '?'} · "
             f"per-person limit {a['per_user_limit'] or '-'}",
             f"Deliverable: {', '.join(a['deliverables']) or '?'} · countries: {', '.join(a['countries']) or 'any'}",
             "", "## Rules", "", "| Rule | How it's handled |", "|---|---|"]
    lines += [f"| {r['rule']} | {how[r['how']]} |" for r in a["rules"]]
    lines += ["", "## Video links in the brief", ""]
    lines += [f"- {x['kind']}: {x['url']}" for x in a["links"]] or ["- none: pass the source with --video"]
    lines += ["", "## Brief, as written", "", a["description"] or "(empty)"]
    return "\n".join(lines) + "\n"


# --- making the clips ----------------------------------------------------------------------------

def _slug(s):
    return re.sub(r"[^a-z0-9]+", "-", (s or "").lower()).strip("-")[:50] or "campaign"


def prepare(bounty, out_root=OUT_ROOT, brief_path=None):
    import yaml
    a = analyse(bounty)
    d = Path(out_root) / f"{_slug(a['title'])}-{str(a['id'] or 'x')[-6:]}"
    d.mkdir(parents=True, exist_ok=True)
    (d / "bounty.json").write_text(json.dumps(bounty, indent=1, ensure_ascii=False))
    (d / "RULES.md").write_text(rules_md(a))
    if brief_path:  # a hand-tuned brief wins over the one read from the text
        if Path(brief_path).resolve() != (d / "brief.yaml").resolve():
            shutil.copyfile(brief_path, d / "brief.yaml")
    else:
        (d / "brief.yaml").write_text(f"# {a['title']}  (Whop bounty {a['id']})\n"
                                      + yaml.safe_dump(brief_for(a), sort_keys=False, allow_unicode=True, width=110))
    return d.resolve(), a


def make(bounty, videos=None, n=3, out_root=OUT_ROOT, use_unclear=True, drive=True, brief_path=None, **clip_opts):
    from . import clip
    d, a = prepare(bounty, out_root, brief_path)
    log(f"{a['title']}: {len(a['rules'])} rules -> {d}/RULES.md")
    if a["status"] and a["status"] not in ("open", "scheduled"):
        log(f"bounty is {a['status']}: clips will be made, but it may not accept submissions")
    sources = list(videos or [])
    if not sources:
        sources = [x["url"] for x in a["links"] if x["kind"] == "source" or (use_unclear and x["kind"] == "unclear")]
    if not sources:
        refs = [x["url"] for x in a["links"] if x["kind"] == "reference"]
        raise SystemExit(f"the brief names no source video{' (only references: ' + ', '.join(refs) + ')' if refs else ''}.\n"
                         f"Rules and brief are in {d}. Re-run with --video <url or file>.")
    brief = clip.load_brief(d / "brief.yaml")
    up, held = d / "upload", d / "held_back"
    up.mkdir(exist_ok=True)
    held.mkdir(exist_ok=True)
    for src in sources:
        log(f"source: {src}")
        job_dir, _ = clip.run(src, n=n, brief=brief, out_root=d / "work", drive=False, **clip_opts)
        for cdir in sorted((job_dir / "clips").glob("*")):
            rec_f = cdir / "clip.json"
            if not (cdir / "clip.mp4").exists() or not rec_f.exists():
                continue
            rec = json.loads(rec_f.read_text())
            dest = (held if rec.get("problems") else up) / f"{job_dir.name[:20]}_{cdir.name}"
            if dest.exists():
                shutil.rmtree(dest)
            shutil.move(str(cdir), dest)  # move, not copy: this machine is short on disk
    write_upload_md(d, a)
    if drive:
        to_drive(d)
    return d


def to_drive(d):
    """Copy what the poster needs (upload/, UPLOAD.md, RULES.md) to the shared Drive folder. bounty.json,
    held_back/ and work/ stay local. Local files are kept: delete content/whop/<slug>/ yourself once it's in Drive."""
    from . import drive
    b = json.loads((d / "bounty.json").read_text()) if (d / "bounty.json").exists() else {}
    dest = f"{config.get('whop_drive_root') or DRIVE_ROOT}/{b.get('drive_folder') or d.name}"  # e.g. a folder a teammate made
    for name in ("UPLOAD.md", "RULES.md"):
        drive._rc("copyto", str(d / name), f"{dest}/{name}", "--tpslimit", "2")
    drive._rc("copy", str(d / "upload"), f"{dest}/upload", "--tpslimit", "2", "--exclude", "*.ass", "--exclude", "clip.json")
    log(f"copied to Drive: {dest}")


def write_upload_md(d, a):
    ready = sorted(p for p in (d / "upload").glob("*") if (p / "clip.mp4").exists())
    held = sorted(p for p in (d / "held_back").glob("*") if (p / "clip.mp4").exists())
    lines = [f"# Upload: {a['title']}", "", f"{len(ready)} ready, {len(held)} held back. Rules: RULES.md", ""]
    for p in ready:
        rec = json.loads((p / "clip.json").read_text())
        posts = rec.get("posts") or {}
        cap = next((v.get("caption") or v.get("description") for v in posts.values() if isinstance(v, dict)), "")
        lines += [f"## {p.name}", f"- file: `upload/{p.name}/clip.mp4` ({rec['facts']['seconds']:.0f}s, score {rec['score']})",
                  f"- captions for every platform: `upload/{p.name}/post.txt`", "", "```", cap or "", "```", ""]
    for p in held:
        rec = json.loads((p / "clip.json").read_text())
        lines.append(f"- held: {p.name}: {'; '.join(rec.get('problems') or [])}")
    lines += ["", "## Before you submit (by hand)", ""]
    lines += [f"- [ ] {r['rule']}" for r in a["rules"] if r["how"] == "manual"]
    lines += ["- [ ] turn on the platform's paid-partnership / paid-promotion label",
              "- [ ] watch each clip once end to end", ""]
    if "media" in a["deliverables"]:
        lines.append("This bounty accepts media: the clip.mp4 itself can be the submission.")
    if "content_url" in a["deliverables"] or not a["deliverables"]:
        lines.append("Post the clip, then submit the post URL on the bounty page.")
    (d / "UPLOAD.md").write_text("\n".join(lines) + "\n")
    log(f"{len(ready)} ready in {d}/upload, {len(held)} held back; checklist {d}/UPLOAD.md")


def show(bounty):
    print(rules_md(analyse(bounty)))


def print_list(rows):
    if not rows:
        print("no open clipping bounties visible to this key")
        return
    for b in rows:
        print(f"{b.get('id')}  {b.get('gross_reward_amount')} {(b.get('currency') or '').upper():4} "
              f"spots {b.get('spots_remaining') if b.get('spots_remaining') is not None else '?':>4}  "
              f"{b.get('status') or '?':9} {(b.get('title') or '')[:70]}")
