"""Latest paid clipping campaigns (pay-per-view clip programs) from public sources, as CSV/JSON + a brief.

    contentkit campaigns                         # every open campaign, newest first
    contentkit campaigns --topic "gta 6"         # only campaigns matching words (title, brand, description)
    contentkit campaigns --topic gta --details   # + per-platform rates, min/max payout, status, views
    contentkit campaigns --min-rate 1 --drive    # $1+/1K only, and copy the brief + CSV to Drive

Sources (checked 2026-11-21; see SOURCES for why each is or isn't read automatically):
- Content Rewards (contentrewards.com, ex "Whop Content Rewards"): public discover pages, robots.txt
  allows them (only /api/ is disallowed), no scraping clause in its terms. Campaigns from ClipFarm,
  Medal, streamer clipping teams (Kai Cenat, Lacy, ...) are listed there too.
- Vyro, Whop, Clipping.net, Kick/Discord streamer programs: terms forbid scraping, bot-walled, or
  invite-only. They are listed in the brief as links to check by hand, never fetched.

Output: <out>/campaigns.csv, campaigns.json, LATEST.md (what's new since the last run, best rates first),
and seen.json (state for "new" detection). Requests are polite: one at a time, a pause between pages.
"""
import csv
import datetime as dt
import json
import re
import time
import urllib.request
from pathlib import Path

UA = "Mozilla/5.0 (X11; Linux x86_64) contentkit-campaigns/0.1"
CR = "https://contentrewards.com"
CR_LISTS = ("clipping", "tiktok", "ugc")
PAUSE = 1.5

SOURCES = [
    {"name": "Content Rewards", "url": f"{CR}/c/discover/clipping", "mode": "auto",
     "note": "public listing; robots.txt allows; biggest marketplace (ClipFarm, Medal, streamer pools post here)"},
    {"name": "Vyro (MrBeast)", "url": "https://vyro.com/campaigns", "mode": "manual",
     "note": "terms forbid scraping: open by hand (few, high-budget campaigns)"},
    {"name": "Whop", "url": "https://whop.com/discover/", "mode": "manual",
     "note": "terms forbid automated access; most Whop campaigns are mirrored on Content Rewards"},
    {"name": "Clipping.net", "url": "https://clipping.net", "mode": "manual", "note": "bot-walled (429 / checkpoint)"},
    {"name": "Kick + streamer Discords", "url": "https://kick.com", "mode": "manual",
     "note": "invite/Discord only (Kai Cenat, IShowSpeed, N3on ...): no public listing"},
    {"name": "OpenClip guides", "url": "https://openclip.app/clipping/gta-6-clipping", "mode": "manual",
     "note": "editorial rate round-ups per niche, useful to sanity-check"},
]

FIELDS = ["new", "title", "brand", "category", "type", "rate_per_1k", "pool_usd", "budget_usd", "spent_usd",
          "left_usd", "progress_pct", "platforms", "creators", "submissions", "application", "verified",
          "launched", "status", "min_payout_usd", "max_payout_usd", "rates_by_platform", "total_views",
          "min_clip_views", "min_creator_views", "pre_approval", "rules", "brief_items", "url", "source", "id"]


def log(msg):
    print(f"[campaigns] {msg}", flush=True)


def _get(url, tries=3):
    for k in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "text/html"})
            with urllib.request.urlopen(req, timeout=40) as r:
                return r.read().decode("utf-8", "replace")
        except Exception as e:  # noqa: BLE001 - network; retry politely then give up
            if k == tries - 1:
                log(f"skip {url}: {e}")
                return ""
            time.sleep(5 * (k + 1))


def _flight(html):
    """Join the Next.js streamed payload (self.__next_f.push([1,"..."])) into one decoded string."""
    out = []
    for m in re.finditer(r'self\.__next_f\.push\(\[1,"((?:[^"\\]|\\.)*)"\]\)', html):
        try:
            out.append(json.loads(f'"{m.group(1)}"'))
        except json.JSONDecodeError:
            pass
    return "".join(out)


def _objects(text, key):
    """Every JSON object in text that contains "key" at its top level."""
    dec, seen, found = json.JSONDecoder(), set(), []
    for m in re.finditer(re.escape(f'"{key}"'), text):
        j = m.start()
        for _ in range(12):  # walk outwards to the enclosing object
            j = text.rfind("{", 0, j)
            if j < 0:
                break
            try:
                obj, _ = dec.raw_decode(text, j)
            except json.JSONDecodeError:
                continue
            if isinstance(obj, dict) and key in obj:
                if j not in seen:
                    seen.add(j)
                    found.append(obj)
                break
    return found


def _clean(s):
    """Labels come as '$$2' and wrapped in invisible bidi marks, sometimes with ':<base64>' tails."""
    if not isinstance(s, str):
        return s
    s = re.sub(r"[⁦-⁩‎‏]", "", s).split(":ey")[0]
    return s.replace("$$", "$").strip()


def _money(s):
    m = re.search(r"([\d.,]+)\s*([KkMm]?)", _clean(s) or "")
    if not m:
        return None
    v = float(m.group(1).replace(",", ""))
    return v * {"k": 1e3, "m": 1e6}.get(m.group(2).lower(), 1)


def _row(o, source="contentrewards"):
    cpm = o.get("type") == "cpm"
    rate = _money(o.get("ratePer1kLabel")) if cpm else None
    return {
        "id": o.get("id"), "source": source, "title": _clean(o.get("title") or ""),
        "brand": o.get("brand") or o.get("organizationProfileHandle") or "", "category": o.get("category") or "",
        "type": o.get("type") or "", "rate_per_1k": rate,
        "pool_usd": (o.get("poolCents") or 0) / 100 or None,
        "budget_usd": o.get("budgetTotalRaw"), "spent_usd": o.get("budgetSpentRaw"),
        "left_usd": o.get("availableBudgetRaw"), "progress_pct": o.get("progressPercentage"),
        "platforms": ",".join(o.get("platforms") or []), "creators": o.get("creatorCountRaw"),
        "submissions": o.get("submissionCountRaw"), "application": bool(o.get("requiresApplication")),
        "verified": bool(o.get("isVerified")),
        "launched": dt.datetime.fromtimestamp(o["launchedAtMs"] / 1000).strftime("%Y-%m-%d %H:%M")
        if o.get("launchedAtMs") else "",
        "max_payout_usd": (o.get("maxPayoutCents") or 0) / 100 or None,
        "description": (o.get("description") or "").strip(),
        "url": f"{CR}/c/campaigns/{o.get('id')}",
    }


def content_rewards(max_pages=12):
    """All campaigns on the public discover lists, de-duplicated by id."""
    rows = {}
    for lst in CR_LISTS:
        for page in range(1, max_pages + 1):
            html = _get(f"{CR}/c/discover/{lst}?page={page}")
            objs = _objects(_flight(html), "availableBudgetRaw") if html else []
            fresh = [o for o in objs if o.get("id") and o["id"] not in rows]
            for o in fresh:
                rows[o["id"]] = _row(o)
            log(f"{lst} page {page}: {len(objs)} listed, {len(fresh)} new (total {len(rows)})")
            time.sleep(PAUSE)
            if not fresh:
                break
    return list(rows.values())


def details(row):
    """Per-campaign page: status, per-platform rates and payout limits, views so far."""
    text = _flight(_get(row["url"]))
    pm = next(iter(_objects(text, "payoutModel")), {})
    conf = pm.get("configuration") if "configuration" in pm else pm
    models = (conf or {}).get("payoutModel") or []
    if isinstance(models, list) and models:
        rates = {m.get("platform"): (m.get("rate") or 0) / 100 for m in models if isinstance(m, dict)}
        row["rates_by_platform"] = " ".join(f"{k}:${v:g}" for k, v in rates.items() if k and v)
        mins = [m.get("minPayout") for m in models if isinstance(m, dict) and m.get("minPayout")]
        maxs = [m.get("maxPayout") for m in models if isinstance(m, dict) and m.get("maxPayout")]
        row["min_payout_usd"] = min(mins) / 100 if mins else None
        row["max_payout_usd"] = max(maxs) / 100 if maxs else row.get("max_payout_usd")
        if not row.get("rate_per_1k") and rates:
            row["rate_per_1k"] = max(rates.values())
    st = next(iter(_objects(text, "approvedSubmissionCount")), {})
    row["total_views"] = st.get("totalViews")
    m = re.search(r'"status":"(active|paused|ended|completed|draft|closed)"', text)
    row["status"] = m.group(1) if m else ""
    # guidelines: structured requirements + the brief's own words
    for key, field in (("minClipViews", "min_clip_views"), ("minCreatorViews", "min_creator_views")):
        m = re.search(rf'"{key}":(\d+)', text)
        row[field] = int(m.group(1)) if m else None
    m = re.search(r'"preApproval":(true|false)', text)
    row["pre_approval"] = m.group(1) == "true" if m else None
    m = re.search(r'"briefCounts":\{"contentRules":(\d+),"creatorRequirements":(\d+),"references":(\d+)\}', text)
    row["brief_items"] = (f"{m.group(1)} content rules, {m.group(2)} creator requirements, {m.group(3)} references"
                          if m else "")
    full = next((o.get("description") for o in _objects(text, "feeSchedule") if o.get("description")), None)
    if full:
        row["description"] = full.strip()
    row["rules"] = "; ".join(rules_from_text(row.get("description") or ""))
    return row


RULE_PATTERNS = [  # (regex on the brief text, rule as we'll state it)
    (r"overlay|watermark", "keep the streamer's overlay/watermark visible"),
    (r"(gta ?(6|vi)|niche|theme)[- ]specific accounts?|accounts? (must|should) be", "use a niche-specific account (check brief)"),
    (r"streamer[- ]clips accounts?", "streamer-clips accounts preferred"),
    (r"drive viewers|link in bio|back to (his|her|their) (live)?stream|mention (the )?stream", "drive viewers to the stream (mention/tag it)"),
    (r"\btag\b|@\w+", "tag the creator's handle"),
    (r"#\w+", "use the brief's hashtags"),
    (r"#ad\b|sponsor|paid partnership|disclos", "disclose as an ad"),
    (r"no (reuploads?|re-uploads?|reposts?)|original|transformative|edit(ed)? (yourself|your own)", "original edit, no plain reuploads"),
    (r"caption|subtitle", "captions required"),
    (r"facecam|face cam|reaction", "show the facecam/reaction"),
    (r"english|spanish|french|\bfr\b|german|portuguese|hindi", "language-specific (see brief)"),
    (r"only (clip|use)|from (his|her|their) (gta 6 )?streams?|streams? (from|on)", "clip only the streams the brief names"),
    (r"scheduled|opens? (on|at)|submissions begin", "campaign opens later: don't post early"),
    (r"no (nsfw|sexual|gambling|politic)|family[- ]friendly|brand safe", "brand-safe content only"),
    (r"pre-?approv|apply|application", "apply/get approved first"),
]


def rules_from_text(text):
    low = (text or "").lower()
    return list(dict.fromkeys(rule for rx, rule in RULE_PATTERNS if re.search(rx, low)))


def brief_for(row):
    """A contentkit clip brief (examples/briefs format) that follows this campaign's rules."""
    text = row.get("description") or ""
    handles = list(dict.fromkeys(re.findall(r"@[A-Za-z0-9_.]{2,30}", text)))
    tags = list(dict.fromkeys(t for t in re.findall(r"#[A-Za-z0-9_]{2,40}", text) if t.lower() != "#ad"))
    plats = [p for p in (row.get("platforms") or "").split(",") if p] or ["youtube", "tiktok", "instagram"]
    return {
        "name": row["title"],
        "min_seconds": 15, "max_seconds": 59, "target_seconds": 30,
        "credit": handles[0] if handles else None,
        "credit_on_screen": True,
        "hashtags_required": tags[:5],
        "hashtags_max": 5,
        "disclosure": True,  # Content Rewards FTC Terms: paid clips need "#ad" up front, every campaign
        "captions": True,
        "banned_words": [],
        "platforms": plats,
        "min_score": 45,
        "campaign": {  # not used by the renderer: the human checklist for this campaign
            "url": row["url"], "brand": row["brand"], "type": row["type"],
            "rate_per_1k": row.get("rate_per_1k"), "rates_by_platform": row.get("rates_by_platform"),
            "min_payout_usd": row.get("min_payout_usd"), "max_payout_usd": row.get("max_payout_usd"),
            "min_clip_views": row.get("min_clip_views"), "min_creator_views": row.get("min_creator_views"),
            "pre_approval": row.get("pre_approval"), "rules": row.get("rules"),
            "brief_items_to_read_on_page": row.get("brief_items"), "brief_text": text,
        },
    }


def _match(row, words):
    hay = " ".join(str(row.get(k) or "") for k in ("title", "brand", "category", "description")).lower()
    hay = hay.replace("gta vi", "gta 6").replace("gtavi", "gta 6").replace("gta6", "gta 6")
    return all(w in hay for w in words)


def run(topic=None, min_rate=None, out=None, with_details=False, max_details=60, drive=False):
    out = Path(out or "content/campaigns").expanduser()
    out.mkdir(parents=True, exist_ok=True)
    rows = content_rewards()
    if not rows:
        raise SystemExit("no campaigns read (site down or its page format changed: check _flight/_objects)")
    words = [w for w in (topic or "").lower().replace("gta vi", "gta 6").split() if w]
    if words:
        rows = [r for r in rows if _match(r, words)]
    if min_rate is not None:
        rows = [r for r in rows if r["type"] == "pool" or (r["rate_per_1k"] or 0) >= min_rate]
    seen_file = out / "seen.json"
    seen = json.loads(seen_file.read_text()) if seen_file.exists() else {}
    now = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    for r in rows:
        r["new"] = "NEW" if r["id"] not in seen else ""
        seen.setdefault(r["id"], now)
    if with_details:
        for i, r in enumerate(sorted(rows, key=lambda r: (r["new"] != "NEW", -(r["rate_per_1k"] or 0)))[:max_details]):
            details(r)
            log(f"details {i + 1}: {r['title'][:50]} -> {r.get('status') or '?'} {r.get('rates_by_platform') or ''}")
            time.sleep(PAUSE)
    rows.sort(key=lambda r: (r["new"] != "NEW", -(r["left_usd"] or 0) if r["type"] == "pool" else 0,
                             -(r["rate_per_1k"] or 0), r["title"]))
    with open(out / "campaigns.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    (out / "campaigns.json").write_text(json.dumps(rows, indent=1, ensure_ascii=False))
    seen_file.write_text(json.dumps(seen, indent=0))
    brief = out / "LATEST.md"
    brief.write_text(_brief(rows, topic, min_rate, now))
    (out / "GUIDELINES.md").write_text(guidelines(rows, now))
    if with_details:
        import yaml
        bdir = out / "briefs"
        bdir.mkdir(exist_ok=True)
        for r in rows:
            if r.get("status") is not None:  # details were read for this one
                name = re.sub(r"[^a-z0-9]+", "-", r["title"].lower()).strip("-")[:50] or r["id"]
                (bdir / f"{name}.yaml").write_text(
                    f"# {r['title']}  {r['url']}\n# use: contentkit clip URL --brief {bdir}/{name}.yaml\n"
                    + yaml.safe_dump(brief_for(r), sort_keys=False, allow_unicode=True, width=110))
        log(f"briefs -> {bdir}/ (one per campaign, for contentkit clip --brief)")
    log(f"{len(rows)} campaigns ({sum(r['new'] == 'NEW' for r in rows)} new) -> {out}/campaigns.csv, LATEST.md")
    if drive:
        _to_drive(out)
    return rows


def _brief(rows, topic, min_rate, now):
    def money(v):
        return f"${v:,.0f}" if isinstance(v, (int, float)) and v else "-"

    def line(r):
        pay = f"${r['rate_per_1k']:g}/1K" if r.get("rate_per_1k") else f"pool {money(r.get('pool_usd') or r.get('budget_usd'))}"
        cap = f", cap {money(r['max_payout_usd'])}" if r.get("max_payout_usd") else ""
        left = f"{money(r.get('left_usd'))} left of {money(r.get('budget_usd'))}"
        return (f"| {r['new']} | [{r['title'][:60]}]({r['url']}) | {r['brand'][:24]} | {pay}{cap} | {left} | "
                f"{r['platforms']} | {r.get('creators') or '-'} |")

    head = "| | Campaign | Brand | Pay | Budget | Platforms | Clippers |\n|---|---|---|---|---|---|---|"
    scope = f" matching \"{topic}\"" if topic else ""
    scope += f", ${min_rate:g}+/1K or pools" if min_rate else ""
    lines = [f"# Clipping campaigns{scope}", "", f"Read {now} from Content Rewards. {len(rows)} open, "
             f"{sum(r['new'] == 'NEW' for r in rows)} new since the last run. Budgets move hourly: open the page "
             "before posting, and read the brief's rules (which streams, credit, #ad).", "", head]
    lines += [line(r) for r in rows[:80]]
    if len(rows) > 80:
        lines.append(f"\n...and {len(rows) - 80} more in campaigns.csv")
    lines += ["", "## Check by hand (not read automatically)", ""]
    lines += [f"- [{s['name']}]({s['url']}): {s['note']}" for s in SOURCES if s["mode"] == "manual"]
    return "\n".join(lines) + "\n"


def _to_drive(out):
    import os
    from . import drive
    os.environ.setdefault("CONTENTKIT_DRIVE_ROOT", "gdrive:ContentKit Clips")
    dest = f"{drive.root()}/Clipping Campaigns"
    for name in ("LATEST.md", "GUIDELINES.md", "campaigns.csv"):
        drive._rc("copyto", str(out / name), f"{dest}/{name}", "--tpslimit", "2")
    log(f"copied LATEST.md, GUIDELINES.md, campaigns.csv to {dest}")


# Platform-wide rules every Content Rewards campaign inherits. Read 2026-11-21 from the Creator Terms (T, updated
# 2026-11-17), FTC Terms (F, 2026-11-13), creators FAQ (C) and help articles (A1 why-clips-get-rejected,
# A2 clipping-payouts-explained, both 2026-11-09). Summary for planning, not legal advice: re-read before relying.
GENERAL_RULES = """\
## Rules every campaign inherits (Content Rewards)

Read 2026-11-21 from contentrewards.com: Creator Terms (T, updated 2026-11-17), FTC Terms (F, 2026-11-13),
creators FAQ (C), help articles (A1 why-clips-get-rejected, A2 clipping-payouts-explained, 2026-11-09).
A summary to plan with, not legal advice. The campaign brief adds rules on top; it can't remove these (T 7.5, F 7.2).

**Before posting**
- 18+, one account per person (T 2.1, 13.3). Post from a connected, verified account; Instagram must be a
  Professional/Creator account (T 14.1, A1). Some campaigns need the account connected first (T 14.5).
- Disclose every paid clip: "#ad", "Paid partnership with <Brand>", "Sponsored by <Brand>" or "Advertisement",
  at the start of the caption and the video (F 6.1, T 12.9). "#sp", "#spon", "#collab" or a brand tag alone don't count;
  nor does a disclosure hidden after "more" (F 6.2). Turn on the platform label too: TikTok paid-partnership toggle,
  YouTube paid-promotion box, IG/FB Paid Partnership (F 5.2-5.6). Missing disclosure = rejection and no pay,
  whatever the brief says (F 8.1, A1).
- No sexual, illegal, harassing content; follow the posting platform's rules (T 12.1). Political clips not on TikTok/X
  (T 12.11). Identifiable people may need releases (T 12.4). You warrant music/third-party content is cleared (T 17.2).
- Original final edits only: the same final clip in two campaigns, or a swapped logo, is rejected (A1).
  Instagram Collab co-posting only if the brand allows (T 12.6).

**Submitting**
- Submit within 30 minutes of publishing (T 7.12, A1). One campaign per post, ever; a rejected post can't be resubmitted (T 7.11).
- Rejections need a written reason tied to a rule in the brief; one appeal per clip; fake-view appeals answered in
  about 2-7 days (A1). Pending isn't rejected; there's no fixed review time (A1).
- Too many unapproved submissions can pause new ones (T 7.14).

**How pay works**
- CPM: (counted views / 1,000) x rate, up to the per-clip max; nothing until the clip passes the per-clip minimum,
  e.g. a $2 minimum at $1/1K needs 2,000 views (A2, T 6.1). Countries can pay different rates (T 6.1).
- Views earn for 30 days from submission, in 7-day rounds plus a 3-day hold (T 7.3, 7.7, A2). The rate locks at submission (T 6.11).
- Pools: shares are estimates until the pool ends (T 6.8).
- Bought or botted views mean a permanent ban; a bot flag pauses payout (T 12.2, 13.2, 9.2).
- Fees: 10% on CPM and pools (T 5.1); older campaigns may still show 7% (A2, not in the Terms).
  Withdraw from $1 via Whop, up to about 5 business days (C, A2).
- Approved but unsettled pay can be reversed if the clip is later rejected (T 11.1).
- The brand gets a perpetual licence to approved clips, including for paid ads (T 17.3).

**Unresolved**
- Deleted or edited posts: C says they can be rejected; T 7.9 and A1 say deletion alone doesn't cancel earnings already counted.
- Per-post payout timing: 15 minutes (A2) vs "within minutes" for verified orgs and 3 business days for others (T 7.3).
"""


def guidelines(rows, now):
    lines = ["# Clipping campaign guidelines", "", GENERAL_RULES, "## What each campaign adds", "",
             f"From each campaign's public page ({now}). The numbered brief items (rules, creator requirements, reference",
             "videos) are only shown on the campaign page itself: read them there before posting.", "",
             "| Campaign | Pay | Min views/clip | Approval | Its rules | Brief items |", "|---|---|---|---|---|---|"]
    for r in rows:
        if r.get("status") is None:
            continue
        pay = r.get("rates_by_platform") or (f"${r['rate_per_1k']:g}/1K" if r.get("rate_per_1k") else "pool")
        cap = f" (min ${r['min_payout_usd']:g}, cap ${r['max_payout_usd']:g})" if r.get("min_payout_usd") and r.get("max_payout_usd") else ""
        lines.append(f"| [{r['title'][:45]}]({r['url']}) | {pay}{cap} | {r.get('min_clip_views') or '-'} | "
                     f"{'pre-approval' if r.get('pre_approval') else 'open'} | {r.get('rules') or '-'} | {r.get('brief_items') or '-'} |")
    seen = [x for r in rows for x in (r.get("rules") or "").split("; ") if x]
    if seen:
        from collections import Counter
        lines += ["", "## Most common campaign rules", ""]
        lines += [f"- {k}: {v} of {sum(1 for r in rows if r.get('status') is not None)} campaigns"
                  for k, v in Counter(seen).most_common(12)]
    return "\n".join(lines) + "\n"
