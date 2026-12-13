"""SFX restraint: the rules every rendered cue list passes through (on by default; `sfx_policy: off` disables).

Why: hand-built promos stacked 86 cues in 58 s (ticks, pops, whips and "Bump"/"Dhung" impacts) at mixed levels.
An editor uses few sounds, each with a job. The rules:

  * at most one transition cue per scene change
  * never the same sound (file) twice in a row. A transition cue that would repeat its neighbour is rotated to
    another library sound of the same family (whoosh -> swish, swoosh-up, real recordings of the role ...); it is
    dropped only when the library has no alternative. Other repeats are dropped. Names that resolve through a
    role's recordings (whoosh and swish once real whoosh takes exist) count as one sound
  * no two cues closer than MIN_GAP (0.6 s)
  * a cue budget: `sfx_budget` from the recipe, else max(3, number of scenes)
  * harsh sounds (impact, boom, hit, thud, bump, dhung, slam ...; a library entry with `harsh: true` or a harsh
    tag/role; any name in ~/.contentkit/sfx/blocklist.json) are dropped unless the recipe sets `sfx_allow_harsh: true`
  * the SFX bus peaks at PEAK_DBFS (-18 dBFS, before the master): each cue's volume is capped from its file's
    measured peak and a limiter sits on the bus (applied in video._mix)

Dropping is deterministic: harsh first, then extra transition cues, then the rest by priority (the hook cue
first, then one cue per scene change in time order, then in-scene cues loudest first) against the gap, repeat and
budget rules. Every dropped cue is reported with its reason; a rotated cue keeps "rotated_from".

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


def _role_of(name, manifest):
    role = name if name in _sfx.ROLES else _sfx.ALIASES.get(name)
    return role or (manifest.get(name) or {}).get("role") or _sfx._role(Path(str(name)).name)


def _key(name, manifest):
    """What a name plays: a role whose recordings it resolves through, else its library file, else the name."""
    role = name if name in _sfx.ROLES else _sfx.ALIASES.get(name)
    if role and any(v.get("role") == role for v in manifest.values()):
        return ("role", role)
    entry = manifest.get(name)
    return ("file", entry["file"]) if entry and entry.get("file") else ("name", name)


def _same_sound(a, b, manifest=None):
    return a == b or _key(a, manifest or {}) == _key(b, manifest or {})


def alternatives(name, manifest, allow_harsh=False, blocked=()):
    """Library sounds of `name`'s family, in rotation order: the role name, its real recordings, its aliases, then
    other sounds filed under the role. `name` itself is included (rotation starts after it)."""
    fam = _role_of(name, manifest)
    if not fam:
        return []
    takes = sorted(k for k, v in manifest.items() if v.get("role") == fam)
    alias = sorted(k for k in manifest if _sfx.ALIASES.get(k) == fam)
    other = sorted(k for k in manifest if _role_of(k, manifest) == fam)
    out = []
    for k in ([fam] if fam in manifest or takes else []) + takes + alias + other + [name]:
        if k not in out and (allow_harsh or not harsh_reason(k, manifest, blocked)):
            out.append(k)
    return out


def _rotate(cue, prev, nxt, manifest, allow_harsh, blocked):
    """Another sound of the cue's family that differs from both neighbours, or None."""
    alts = alternatives(cue["name"], manifest, allow_harsh, blocked)
    if cue["name"] not in alts:
        return None
    k = alts.index(cue["name"])
    near = [n["name"] for n in (prev, nxt) if n is not None]
    for alt in alts[k + 1:] + alts[:k]:
        if not _same_sound(alt, cue["name"], manifest) and not any(_same_sound(alt, n, manifest) for n in near):
            return alt
    return None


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
    norot = set()          # transition cues that found no alternative in the library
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
        # A transition cue that loses is rotated to another sound of its family instead, when the library has one
        newly, rotated, k = [], False, 0
        while k < len(kept) - 1:
            x, y = kept[k], kept[k + 1]
            if _same_sound(x["name"], y["name"], manifest):
                lose = y if rank[id(y)] > rank[id(x)] else x
                j = kept.index(lose)
                alt = None
                if lose.get("kind") == "transition":
                    alt = _rotate(lose, kept[j - 1] if j else None, kept[j + 1] if j + 1 < len(kept) else None,
                                  manifest, allow_harsh, blocked)
                if alt:
                    lose.setdefault("rotated_from", lose["name"])
                    lose["name"] = alt
                    rotated = True
                else:
                    if lose.get("kind") == "transition":
                        norot.add(id(lose))
                    newly.append(lose)
                k += 2
            else:
                k += 1
        if not newly and not rotated:
            break
        repeats.update(id(c) for c in newly)
    dropped += [(c, why[id(c)]) for c in order if id(c) in why]
    dropped += [(c, "same sound as its neighbour" + (" (no alternative of its family in the library)"
                                                      if id(c) in norot else ""))
                for c in order if id(c) in repeats]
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
        if _same_sound(a["name"], b["name"], manifest):
            out.append(f"{a['at']:6.2f}s {a['name']} twice in a row")
    return out


def summary(kept, dropped):
    rot = [c for c in kept if c.get("rotated_from")]
    rot = ("; rotated " + ", ".join(f"{c['rotated_from']}->{c['name']}@{c['at']:.2f}s" for c in rot)) if rot else ""
    if not dropped:
        return f"sfx policy: {len(kept)} cues, none dropped{rot}"
    why = {}
    for _, r in dropped:
        key = r.split(" (")[0]
        why[key] = why.get(key, 0) + 1
    names = ", ".join(f"{c['name']}@{c['at']:.2f}s" for c, _ in dropped[:12])
    more = f" (+{len(dropped) - 12} more)" if len(dropped) > 12 else ""
    return (f"sfx policy: kept {len(kept)} of {len(kept) + len(dropped)} cues; dropped "
            + "; ".join(f"{n} {k}" for k, n in why.items()) + f": {names}{more}{rot}")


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
              + (f"  (rotated from {c['rotated_from']})" if c.get("rotated_from") else "")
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
