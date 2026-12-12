"""SFX restraint: the rules every rendered cue list passes through (on by default; `sfx_policy: off` disables).

Why: hand-built promos stacked 86 cues in 58 s (ticks, pops, whips and "Bump"/"Dhung" impacts) at mixed levels.
An editor uses few sounds, each with a job. The rules:

  * at most one transition cue per scene change
  * never the same sound twice in a row (aliases count as the same sound: swish = whoosh)
  * no two cues closer than MIN_GAP (0.6 s)
  * a cue budget: `sfx_budget` from the recipe, else max(3, number of scenes)
  * harsh sounds (impact, boom, hit, thud, bump, dhung, slam ...; a library entry with `harsh: true` or a harsh
    tag/role; any name in ~/.contentkit/sfx/blocklist.json) are dropped unless the recipe sets `sfx_allow_harsh: true`
  * the SFX bus peaks at PEAK_DBFS (-18 dBFS, before the master): each cue's volume is capped from its file's
    measured peak and a limiter sits on the bus (applied in video._mix)

Dropping is deterministic: harsh first, then extra transition cues, then the rest by priority (the hook cue
first, then one cue per scene change in time order, then in-scene cues loudest first) against the gap, repeat and
budget rules. Every dropped cue is reported with its reason.

Cue dicts: {"name", "at" (seconds in the edit), "volume", "kind": "transition" | "scene", "scene": index}.
"""
import fnmatch
import json
import re
from pathlib import Path

from . import sfx as _sfx

MIN_GAP = 0.6
PEAK_DBFS = -18.0
HARSH_WORDS = {"impact", "boom", "hit", "hits", "thud", "bump", "dhung", "dhum", "slam", "punch", "explosion",
               "bassdrop"}
HARSH_ROLES = {"impact", "boom"}
OFF = {"off", "false", "no", "0", "none"}


def enabled(recipe):
    v = recipe.get("sfx_policy", True)
    return not (v is False or (isinstance(v, str) and v.strip().lower() in OFF))


def budget(recipe, n_scenes):
    b = recipe.get("sfx_budget")
    return int(b) if b is not None else max(3, int(n_scenes))


def blocklist(library=None):
    """Names or glob patterns from <library>/blocklist.json: a list, or {"names": [...]}."""
    path = Path(library or _sfx.LIBRARY) / "blocklist.json"
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return []
    if isinstance(data, dict):
        data = data.get("names") or data.get("blocked") or []
    return [str(x).lower() for x in data if x]


def _tokens(name):
    stem = Path(name).stem if ("/" in name and Path(name).suffix) else name
    words = [w for w in re.split(r"[^a-z0-9]+", stem.lower()) if w]
    return set(words) | {"".join(words)}


def harsh_reason(name, manifest=None, blocked=()):
    """Why a sound counts as harsh (a short reason), or None."""
    low = str(name).lower()
    for pat in blocked:
        if low == pat or fnmatch.fnmatch(low, pat):
            return f"blocklist ({pat})"
    hit = _tokens(low) & HARSH_WORDS
    if hit:
        return f"harsh name ({sorted(hit)[0]})"
    entry = (manifest or {}).get(name) or {}
    if entry.get("harsh"):
        return "marked harsh in the library"
    if entry.get("role") in HARSH_ROLES:
        return f"harsh role ({entry['role']})"
    tags = entry.get("tags") or []
    tags = [tags] if isinstance(tags, str) else tags
    bad = [t for t in tags if str(t).lower() in HARSH_WORDS or str(t).lower() == "harsh"]
    if bad:
        return f"harsh tag ({bad[0]})"
    return None


def _same_sound(a, b):
    alias = _sfx.ALIASES
    return a == b or alias.get(a, a) == alias.get(b, b)


def apply(cues, recipe, n_scenes, manifest=None, blocked=None):
    """(kept cues, dropped [(cue, reason)]). `cues` are dicts (see the module doc); kept ones come back sorted
    by time. Pure: no files are read unless `manifest` / `blocked` are left as None (then the library's)."""
    cues = [dict(c) for c in cues]
    if not enabled(recipe):
        return sorted(cues, key=lambda c: c["at"]), []
    if manifest is None:
        manifest = _sfx.list_sfx()
    if blocked is None:
        blocked = blocklist()
    dropped = []
    allow_harsh = bool(recipe.get("sfx_allow_harsh", False))

    pool = []
    for c in sorted(cues, key=lambda c: (c["at"], c.get("kind") != "transition")):
        why = None if allow_harsh else harsh_reason(c["name"], manifest, blocked)
        if why:
            dropped.append((c, why))
        else:
            pool.append(c)

    # one transition cue per scene change: the first one at that change
    seen, rest = set(), []
    for c in pool:
        if c.get("kind") == "transition":
            if c.get("scene") in seen:
                dropped.append((c, "extra transition cue at this scene change"))
                continue
            seen.add(c.get("scene"))
        rest.append(c)

    hook = next((c for c in rest if c.get("kind") != "transition" and c.get("scene", 0) == 0), None)
    trans = [c for c in rest if c.get("kind") == "transition"]
    others = sorted((c for c in rest if c is not hook and c.get("kind") != "transition"),
                    key=lambda c: (-float(c.get("volume", 0.8)), c["at"]))
    order = ([hook] if hook else []) + trans + others

    cap = budget(recipe, n_scenes)
    gap = float(recipe.get("sfx_min_gap", MIN_GAP))
    rank = {id(c): k for k, c in enumerate(order)}
    repeats = set()        # dropped for good: the same sound as its neighbour
    while True:
        kept, why = [], {}
        for c in order:    # greedy by priority against the budget and the gap
            if id(c) in repeats:
                continue
            if len(kept) >= cap:
                why[id(c)] = f"over the budget of {cap} cues"
            elif any(abs(k["at"] - c["at"]) < gap for k in kept):
                why[id(c)] = f"closer than {gap:g} s to another cue"
            else:
                kept.append(c)
        kept.sort(key=lambda c: c["at"])
        # same sound twice in a row: in each disjoint pair the lower-priority cue goes, then the freed budget
        # is refilled (a cue in between can now separate the rest) and the list is checked again
        newly, k = [], 0
        while k < len(kept) - 1:
            x, y = kept[k], kept[k + 1]
            if _same_sound(x["name"], y["name"]):
                newly.append(y if rank[id(y)] > rank[id(x)] else x)
                k += 2
            else:
                k += 1
        if not newly:
            break
        repeats.update(id(c) for c in newly)
    dropped += [(c, why[id(c)]) for c in order if id(c) in why]
    dropped += [(c, "same sound as its neighbour") for c in order if id(c) in repeats]
    dropped.sort(key=lambda d: (d[0]["at"], d[0]["name"]))
    return kept, dropped


def violations(cues, recipe, n_scenes, manifest=None, blocked=None):
    """Human-readable rule breaks in a cue list as it stands (before the policy trims it)."""
    if manifest is None:
        manifest = _sfx.list_sfx()
    if blocked is None:
        blocked = blocklist()
    cues = sorted(cues, key=lambda c: c["at"])
    out = []
    cap = budget(recipe, n_scenes)
    if len(cues) > cap:
        out.append(f"{len(cues)} cues, budget {cap}")
    if not recipe.get("sfx_allow_harsh"):
        for c in cues:
            why = harsh_reason(c["name"], manifest, blocked)
            if why:
                out.append(f"{c['at']:6.2f}s {c['name']}: {why}")
    per = {}
    for c in cues:
        if c.get("kind") == "transition":
            per[c.get("scene")] = per.get(c.get("scene"), 0) + 1
    out += [f"scene change {k}: {n} transition cues" for k, n in sorted(per.items()) if n > 1]
    gap = float(recipe.get("sfx_min_gap", MIN_GAP))
    for a, b in zip(cues, cues[1:]):
        if b["at"] - a["at"] < gap:
            out.append(f"{a['at']:6.2f}s {a['name']} -> {b['at']:.2f}s {b['name']}: {b['at'] - a['at']:.2f} s apart")
        if _same_sound(a["name"], b["name"]):
            out.append(f"{a['at']:6.2f}s {a['name']} twice in a row")
    return out


def summary(kept, dropped):
    if not dropped:
        return f"sfx policy: {len(kept)} cues, none dropped"
    why = {}
    for _, r in dropped:
        key = r.split(" (")[0]
        why[key] = why.get(key, 0) + 1
    names = ", ".join(f"{c['name']}@{c['at']:.2f}s" for c, _ in dropped[:12])
    more = f" (+{len(dropped) - 12} more)" if len(dropped) > 12 else ""
    return (f"sfx policy: kept {len(kept)} of {len(kept) + len(dropped)} cues; dropped "
            + "; ".join(f"{n} {k}" for k, n in why.items()) + f": {names}{more}")


def lint(recipe, voice_end=0.0):
    """Plan the recipe's timeline (no rendering) and run the rules: {cues, violations, kept, dropped, scenes,
    budget}. Scene lengths left open follow `scene_duration` (or `voice_end` when given), so times are approximate
    for voice-timed edits; a beat-synced edit is checked without its beat grid."""
    from . import kits
    from .video import _cues, plan
    scenes, trans, starts, _ = plan(recipe, voice_end)
    scenes = [kits.expand(s) for s in scenes]
    cues = _cues(recipe, scenes, trans, starts, log=None, raw=True)
    on = dict(recipe, sfx_policy=True)
    kept, dropped = apply(cues, on, len(scenes))
    return {"cues": cues, "violations": violations(cues, on, len(scenes)), "kept": kept, "dropped": dropped,
            "scenes": len(scenes), "budget": budget(recipe, len(scenes)), "enabled": enabled(recipe)}


def lint_report(res):
    lines = [f"{len(res['cues'])} cues over {res['scenes']} scenes (budget {res['budget']})"
             + ("" if res["enabled"] else "  [sfx_policy: off in this recipe: the render will NOT trim]")]
    lines += ["violations:"] + [f"  {v}" for v in res["violations"]] if res["violations"] else ["no violations"]
    if res["dropped"]:
        lines.append(f"policy drops {len(res['dropped'])}:")
        lines += [f"  {c['at']:6.2f}s {c['name']:<18} {why}" for c, why in res["dropped"]]
    lines.append(f"trimmed plan ({len(res['kept'])} cues):")
    lines += [f"  {c['at']:6.2f}s {c['name']:<18} vol {float(c['volume']):.2f}  {c.get('kind', 'scene')}"
              for c in res["kept"]]
    return "\n".join(lines)


# --- level cap (used by video._mix) ---------------------------------------------------------

_PEAKS = {}


def file_peak_db(path):
    from . import ff
    p = Path(path)
    try:
        key = (str(p.resolve()), p.stat().st_mtime_ns)
    except OSError:
        return 0.0
    if key not in _PEAKS:
        _PEAKS[key] = ff.peak_db(p)
    return _PEAKS[key]


def cap_volume(volume, peak_db, ceiling=PEAK_DBFS):
    """Linear volume no higher than what puts a file peaking at `peak_db` on the ceiling."""
    return min(float(volume), 10 ** ((ceiling - float(peak_db)) / 20))


def bus_limiter(ceiling=PEAK_DBFS):
    """The SFX bus limiter (samples, a 0.3 dB margin for overlaps between capped cues)."""
    return f"alimiter=limit={10 ** ((ceiling - 0.3) / 20):.4f}:attack=1:release=50:level=disabled"
