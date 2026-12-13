"""Small, validated edits to a video recipe, and a compact brief of it, so an agent never rewrites a recipe.

    contentkit recipe <recipe.yaml> --brief          20-40 lines: scenes (id, time, kind, text, media,
                                                    transition), voice lines, music, cue counts
    contentkit edit <recipe.yaml> <op> [args]        one operation on scenes addressed by a stable `id`
    contentkit edit <recipe.yaml> --ops ops.json     a list of operations, applied atomically

Scenes without an `id` get s1..sN (written back, the rest of the recipe kept in order). Every edit is applied to
a copy, validated (only problems the edit introduced count), and written once; an invalid result is refused and
the file is left untouched. With the scene cache (video.py), re-rendering touches only the scenes that changed.

Operations (CLI form / JSON form):
    ids                                   {"op": "ids"}                             write missing scene ids
    set <id> key=value ...                {"op": "set", "id": "s3", "set": {"title": "Hi", "lower_third.name": "Ram"}}
                                          (value null removes the key; dotted keys reach into mappings)
    text <id> "..." [--key title]         {"op": "text", "id": "s3", "text": "...", "key": "title"}
    move <id> --to N                      {"op": "move", "id": "s3", "to": 1}       (N is 1-based)
    swap-media <id> <path>                {"op": "swap-media", "id": "s3", "path": "media/new.jpg"}
    drop <id>                             {"op": "drop", "id": "s3"}
    insert --after <id> key=value ...     {"op": "insert", "after": "s3", "scene": {"title": "New", "duration": 2}}
    sfx add <id> <name> [at=.. volume=..] {"op": "sfx", "action": "add", "id": "s3", "name": "pop", "at": 0.4}
    sfx remove <id> <name>                {"op": "sfx", "action": "remove", "id": "s3", "name": "pop"}
    sfx clear <id>                        {"op": "sfx", "action": "clear", "id": "s3"}
    music key=value ... | music off       {"op": "music", "set": {"volume": 0.2}}   ({"op": "music", "off": true})
    voice key=value ...                   {"op": "voice", "set": {"speed": 1.05}}
    voice-line <n> "..."                  {"op": "voice-line", "n": 2, "text": "..."}
"""
from __future__ import annotations

import copy
import json
import os
import re
import sys
from collections import Counter
from pathlib import Path

import yaml

TEXT_KEYS = ("title", "text", "stat", "quote", "headline", "body", "dek", "kicker")
VIDEO_EXT = {".mp4", ".mov", ".m4v", ".webm", ".mkv", ".avi", ".gif"}
SCENE_OPS = ("set", "text", "move", "swap-media", "drop", "insert", "sfx")
OPS = ("ids", *SCENE_OPS, "music", "voice", "voice-line")

# The op schema an LLM is given (kept short: every line costs tokens on every edit).
OP_SCHEMA = """Answer with JSON only: {"ops": [ ... ]}. Scenes are addressed by id (s1, s2 ...). Operations:
{"op":"text","id":"s3","text":"New words"}                 on-screen text (optional "key": title|kicker|body|stat...)
{"op":"set","id":"s3","set":{"duration":2.5,"kicker":"NEW"}} any scene keys; null removes one; "a.b" reaches inside
{"op":"move","id":"s3","to":1}                             1-based position
{"op":"swap-media","id":"s3","path":"/abs/file.jpg"}         image or video file
{"op":"drop","id":"s3"}
{"op":"insert","after":"s3","scene":{"title":"...","duration":2}}
{"op":"sfx","action":"add|remove|clear","id":"s3","name":"pop","at":0.4,"volume":0.6}
{"op":"music","set":{"volume":0.2}}   or {"op":"music","off":true}
{"op":"voice","set":{"speed":1.05}}
{"op":"voice-line","n":2,"text":"..."}                     replace voice line n (1-based) as listed in the brief
Change only what was asked. If the request cannot be done with these operations, answer {"ops": [], "why": "..."}."""


class EditError(Exception):
    """An operation that cannot be applied, or a result that does not validate."""


# --- load / save ------------------------------------------------------------------------

def load_raw(path) -> dict:
    data = yaml.safe_load(Path(path).read_text())
    if not isinstance(data, dict):
        raise EditError(f"{path}: not a recipe (expected a mapping)")
    return data


def save(path, recipe: dict):
    """Write the recipe back in its own key order (comments are not kept: PyYAML)."""
    path = Path(path)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(yaml.safe_dump(recipe, allow_unicode=True, sort_keys=False, width=1000))
    os.replace(tmp, path)


def ensure_ids(recipe: dict) -> list[str]:
    """Give every scene a unique id (sK for the scene at position K when free). Returns the ids added."""
    scenes = recipe.get("scenes") or []
    taken = {str(s["id"]) for s in scenes if isinstance(s, dict) and s.get("id") is not None}
    added = []
    for k, sc in enumerate(scenes, 1):
        if not isinstance(sc, dict) or sc.get("id") is not None:
            continue
        sid = f"s{k}"
        if sid in taken:
            sid = _next_id(taken)
        sc_items = list(sc.items())
        sc.clear()
        sc["id"] = sid                    # id first: easy to spot in the YAML
        sc.update(sc_items)
        taken.add(sid)
        added.append(sid)
    return added


def _next_id(taken) -> str:
    n = max([int(m.group(1)) for t in taken if (m := re.fullmatch(r"s(\d+)", str(t)))] or [0]) + 1
    while f"s{n}" in taken:
        n += 1
    return f"s{n}"


# --- values and CLI parsing ----------------------------------------------------------------

def _value(v: str):
    """key=value text -> a YAML scalar only when it is clearly one (so "Sale: 50%" stays a string)."""
    s = v.strip()
    if re.fullmatch(r"-?\d+", s):
        return int(s)
    if re.fullmatch(r"-?\d*\.\d+", s):
        return float(s)
    if s.lower() in ("true", "false"):
        return s.lower() == "true"
    if s.lower() in ("null", "none", "~"):
        return None
    if s[:1] in "[{":
        try:
            return yaml.safe_load(s)
        except yaml.YAMLError:
            return v
    return v


def _pairs(args) -> dict:
    out = {}
    for a in args:
        if "=" not in a:
            raise EditError(f"expected key=value, got '{a}'")
        k, v = a.split("=", 1)
        out[k.strip()] = _value(v)
    return out


def _flag(args, name):
    if name in args:
        i = args.index(name)
        if i + 1 >= len(args):
            raise EditError(f"{name} needs a value")
        val = args[i + 1]
        return val, args[:i] + args[i + 2:]
    return None, args


def parse_cli(op: str, args: list[str]) -> dict:
    """`contentkit edit` positional form -> one op dict."""
    args = list(args)
    need = lambda n, usage: (_ for _ in ()).throw(EditError(f"usage: {usage}")) if len(args) < n else None
    if op == "ids":
        return {"op": "ids"}
    if op == "set":
        need(2, "set <id> key=value ...")
        return {"op": "set", "id": args[0], "set": _pairs(args[1:])}
    if op == "text":
        key, args = _flag(args, "--key")
        need(2, 'text <id> "new text" [--key title]')
        return {"op": "text", "id": args[0], "text": " ".join(args[1:]), **({"key": key} if key else {})}
    if op == "move":
        to, args = _flag(args, "--to")
        if to is None and len(args) >= 2:
            to, args = args[1], args[:1]
        need(1, "move <id> --to N")
        if to is None:
            raise EditError("usage: move <id> --to N")
        return {"op": "move", "id": args[0], "to": int(to)}
    if op == "swap-media":
        need(2, "swap-media <id> <path>")
        return {"op": "swap-media", "id": args[0], "path": args[1]}
    if op == "drop":
        need(1, "drop <id>")
        return {"op": "drop", "id": args[0]}
    if op == "insert":
        after, args = _flag(args, "--after")
        at, args = _flag(args, "--at")
        if after is None and at is None:
            raise EditError("usage: insert --after <id> key=value ...  (or --at N)")
        return {"op": "insert", **({"after": after} if after is not None else {"at": int(at)}),
                "scene": _pairs(args)}
    if op == "sfx":
        need(2, "sfx add|remove|clear <id> [name] [at=.. volume=..]")
        action, sid, rest = args[0], args[1], args[2:]
        if action == "clear":
            return {"op": "sfx", "action": "clear", "id": sid}
        if not rest:
            raise EditError(f"usage: sfx {action} <id> <name>")
        return {"op": "sfx", "action": action, "id": sid, "name": rest[0], **_pairs(rest[1:])}
    if op == "music":
        if args in (["off"], ["none"], ["remove"]):
            return {"op": "music", "off": True}
        need(1, "music key=value ... | music off")
        return {"op": "music", "set": _pairs(args)}
    if op == "voice":
        need(1, "voice key=value ...")
        return {"op": "voice", "set": _pairs(args)}
    if op == "voice-line":
        need(2, 'voice-line <n> "new line"')
        return {"op": "voice-line", "n": int(args[0]), "text": " ".join(args[1:])}
    raise EditError(f"unknown operation '{op}'. Use one of: {', '.join(OPS)}")


# --- applying -----------------------------------------------------------------------------

def _find(recipe, sid) -> int:
    for k, sc in enumerate(recipe.get("scenes") or []):
        if isinstance(sc, dict) and str(sc.get("id")) == str(sid):
            return k
    ids = [str(s.get("id")) for s in recipe.get("scenes") or [] if isinstance(s, dict)]
    raise EditError(f"no scene with id '{sid}' (ids: {', '.join(ids)})")


def _set_path(node: dict, key: str, value):
    parts = key.split(".")
    for p in parts[:-1]:
        nxt = node.get(p)
        if not isinstance(nxt, dict):
            if value is None:
                return
            nxt = {} if nxt is None else {"text": nxt} if isinstance(nxt, str) else None
            if nxt is None:
                raise EditError(f"cannot set '{key}': '{p}' is not a mapping")
            node[p] = nxt
        node = nxt
    if value is None:
        node.pop(parts[-1], None)
    else:
        node[parts[-1]] = value


def voice_lines(text: str) -> tuple[list[str], str]:
    """The voiceover as numbered lines: its own line breaks, else sentences. Returns (lines, joiner)."""
    text = (text or "").strip()
    if "\n" in text:
        return [ln.strip() for ln in text.splitlines() if ln.strip()], "\n"
    return [p.strip() for p in re.split(r"(?<=[.!?।])\s+", text) if p.strip()], " "


def _media_path(path: str, base: Path | None) -> str:
    p = Path(path)
    if p.is_absolute() or not base:
        return str(p)
    if (base / p).exists():
        return path                       # relative to the recipe: keep it portable
    if p.exists():
        return str(p.resolve())           # relative to where the command ran
    return path


def apply_op(recipe: dict, op: dict, base: Path | None = None) -> str:
    """Apply one op in place. Returns a one-line description."""
    if not isinstance(op, dict) or op.get("op") not in OPS:
        raise EditError(f"unknown operation {op!r}. Use one of: {', '.join(OPS)}")
    kind = op["op"]
    scenes = recipe.setdefault("scenes", [])
    if kind == "ids":
        added = ensure_ids(recipe)
        return f"ids: {', '.join(added) if added else 'all scenes had one'}"
    if kind in ("set", "text", "move", "swap-media", "drop", "sfx"):
        k = _find(recipe, op.get("id"))
        sc = scenes[k]
    if kind == "set":
        changes = op.get("set") or {}
        if not isinstance(changes, dict) or not changes:
            raise EditError("set: needs at least one key=value")
        if "id" in changes:
            raise EditError("set: the id cannot be changed")
        for key, val in changes.items():
            _set_path(sc, str(key), val)
        return f"set {sc['id']}: {', '.join(map(str, changes))}"
    if kind == "text":
        key = op.get("key") or next((t for t in TEXT_KEYS if sc.get(t)), "title")
        text = op.get("text")
        if not isinstance(text, str):
            raise EditError("text: needs the new text")
        sc[key] = text
        return f"text {sc['id']}.{key}"
    if kind == "move":
        to = int(op.get("to", 0))
        if not 1 <= to <= len(scenes):
            raise EditError(f"move: --to must be 1..{len(scenes)}")
        scenes.insert(to - 1, scenes.pop(k))
        return f"move {sc['id']} -> position {to}"
    if kind == "swap-media":
        path = op.get("path")
        if not path:
            raise EditError("swap-media: needs a path")
        new = "video" if Path(path).suffix.lower() in VIDEO_EXT else "image"
        old = "video" if sc.get("video") else "image" if sc.get("image") else None
        if new != old:
            for key in ("video", "image", "start", "end", "keep_audio", "speed", "reframe", "trim"):
                sc.pop(key, None)
        if sc.get("layout") and new == "video":
            raise EditError(f"swap-media: scene {sc['id']} is a '{sc['layout']}' layout; a video does not go in it")
        sc[new] = _media_path(str(path), base)
        return f"swap-media {sc['id']} -> {new} {Path(path).name}"
    if kind == "drop":
        if len(scenes) == 1:
            raise EditError("drop: a recipe needs at least one scene")
        scenes.pop(k)
        return f"drop {sc['id']}"
    if kind == "insert":
        new = dict(op.get("scene") or {})
        if not new:
            raise EditError("insert: needs the new scene's keys")
        ensure_ids(recipe)
        taken = {str(s.get("id")) for s in scenes if isinstance(s, dict)}
        if new.get("id") is None:
            new = {"id": _next_id(taken), **new}
        elif str(new["id"]) in taken:
            raise EditError(f"insert: id '{new['id']}' is taken")
        if op.get("after") is not None:
            pos = 0 if str(op["after"]) in ("0", "start") else _find(recipe, op["after"]) + 1
        else:
            pos = int(op.get("at", len(scenes) + 1)) - 1
            if not 0 <= pos <= len(scenes):
                raise EditError(f"insert: --at must be 1..{len(scenes) + 1}")
        scenes.insert(pos, new)
        return f"insert {new['id']} at position {pos + 1}"
    if kind == "sfx":
        action = op.get("action")
        cues = list(sc.get("sfx") or [])
        name_of = lambda c: c if isinstance(c, str) else (c or {}).get("name")
        if action == "clear":
            sc.pop("sfx", None)
            return f"sfx clear {sc['id']} ({len(cues)} removed)"
        name = op.get("name")
        if not name:
            raise EditError(f"sfx {action}: needs a sound name")
        if action == "add":
            cue = {"name": name, **{k2: op[k2] for k2 in ("at", "volume") if op.get(k2) is not None}}
            sc["sfx"] = cues + [cue if len(cue) > 1 else name]
            return f"sfx add {sc['id']} {name}"
        if action == "remove":
            left = [c for c in cues if name_of(c) != name]
            if len(left) == len(cues):
                raise EditError(f"sfx remove: scene {sc['id']} has no '{name}' cue")
            if left:
                sc["sfx"] = left
            else:
                sc.pop("sfx", None)
            return f"sfx remove {sc['id']} {name} ({len(cues) - len(left)})"
        raise EditError("sfx: action is add, remove or clear")
    if kind == "music":
        if op.get("off"):
            recipe.pop("music", None)
            return "music off"
        changes = op.get("set") or {}
        if not changes:
            raise EditError("music: needs key=value (file=, volume=, start=, duck= ...) or off")
        m = recipe.get("music")
        m = {"file": m} if isinstance(m, str) else dict(m or {})
        for key, val in changes.items():
            if key == "file" and val:
                val = _media_path(str(val), base)
            _set_path(m, str(key), val)
        recipe["music"] = m
        return f"music: {', '.join(map(str, changes))}"
    if kind == "voice":
        changes = op.get("set") or {}
        if not changes:
            raise EditError("voice: needs key=value")
        vo = dict(recipe.get("voiceover") or {})
        for key, val in changes.items():
            _set_path(vo, str(key), val)
        recipe["voiceover"] = vo
        return f"voice: {', '.join(map(str, changes))}"
    if kind == "voice-line":
        vo = recipe.get("voiceover")
        if not isinstance(vo, dict) or not vo.get("text"):
            raise EditError("voice-line: the recipe has no voiceover text")
        lines, joiner = voice_lines(vo["text"])
        n = int(op.get("n", 0))
        if not 1 <= n <= len(lines):
            raise EditError(f"voice-line: n must be 1..{len(lines)}")
        text = str(op.get("text") or "").strip()
        if not text:
            raise EditError("voice-line: needs the new line")
        lines[n - 1] = text
        vo["text"] = joiner.join(lines)
        note = ""
        if vo.get("file"):                # the recording no longer says this: synthesize the new script
            vo.pop("file")
            vo.pop("exact", None)
            note = " (voice file dropped: the render synthesizes the new script)"
        return f"voice-line {n}{note}"
    raise EditError(f"unknown operation '{kind}'")


# --- validation ---------------------------------------------------------------------------

def problems(recipe: dict, base: Path | None = None) -> list[str]:
    """What would stop this recipe rendering (cheap checks: no rendering, no network)."""
    from . import layouts, video
    out = []
    scenes = recipe.get("scenes")
    if not isinstance(scenes, list) or not scenes:
        return ["recipe has no scenes"]
    seen = Counter(str(s.get("id")) for s in scenes if isinstance(s, dict) and s.get("id") is not None)
    out += [f"duplicate scene id '{i}'" for i, n in seen.items() if n > 1]

    def exists(p):
        q = Path(p)
        return (q if q.is_absolute() or not base else base / q).exists()

    try:
        video._style(recipe)
    except SystemExit as e:
        out.append(str(e))
    for k, sc in enumerate(scenes, 1):
        if not isinstance(sc, dict):
            out.append(f"scene {k}: not a mapping")
            continue
        name = f"scene {sc.get('id', k)}"
        for key in ("duration", "beats"):
            if sc.get(key) is not None:
                try:
                    if float(sc[key]) <= 0:
                        out.append(f"{name}: {key} must be above 0")
                except (TypeError, ValueError):
                    out.append(f"{name}: {key} must be a number")
        for key in ("image", "video"):
            v = sc.get(key)
            if isinstance(v, str) and not exists(v):
                out.append(f"{name}: {key} file not found: {v}")
        if sc.get("layout") and sc["layout"] not in layouts.LAYOUTS:
            out.append(f"{name}: unknown layout '{sc['layout']}'")
        mv = sc.get("move")
        if mv is not None and mv not in video.MOVES:
            out.append(f"{name}: unknown move '{mv}'")
        if sc.get("transition") is not None:
            try:
                video._transition(recipe, sc)
            except (SystemExit, TypeError, KeyError) as e:
                out.append(f"{name}: {e}")
        for c in sc.get("sfx") or []:
            if not (isinstance(c, str) and c) and not (isinstance(c, dict) and c.get("name")):
                out.append(f"{name}: sfx cue needs a name: {c!r}")
    m = recipe.get("music")
    if m is not None:
        f = m if isinstance(m, str) else m.get("file") if isinstance(m, dict) else None
        if isinstance(m, dict) and not (m.get("file") or m.get("search")):
            out.append("music: needs file (or search)")
        elif isinstance(f, str) and not exists(f):
            out.append(f"music file not found: {f}")
        if isinstance(m, dict) and m.get("volume") is not None:
            try:
                float(m["volume"])
            except (TypeError, ValueError):
                out.append("music: volume must be a number")
    vo = recipe.get("voiceover")
    if vo is not None:
        if not isinstance(vo, dict):
            out.append("voiceover: must be a mapping")
        elif isinstance(vo.get("file"), str) and not exists(vo["file"]):
            out.append(f"voiceover file not found: {vo['file']}")
    out += [f"unfilled value {p}" for p in video.placeholders(recipe)]
    return out


def validate(before: dict, after: dict, base: Path | None = None):
    """Refuse a result with problems the edit introduced (problems that were already there do not block)."""
    ref = copy.deepcopy(before)
    ensure_ids(ref)                    # problems name scenes by id: compare like with like
    old = set(problems(ref, base))
    new = [p for p in problems(after, base) if p not in old]
    if new:
        raise EditError("the edit would break the recipe:\n  " + "\n  ".join(new))


def edit(path, ops: list[dict], dry_run: bool = False) -> list[str]:
    """Apply ops to the recipe file atomically: all of them, validated, or none. Returns what changed."""
    path = Path(path)
    if not isinstance(ops, list):
        raise EditError("ops must be a list")
    before = load_raw(path)
    after = copy.deepcopy(before)
    base = path.parent.resolve()
    done = []
    added = ensure_ids(after)
    if added:
        done.append(f"ids: {', '.join(added)}")
    for n, op in enumerate(ops, 1):
        try:
            msg = apply_op(after, op, base)
        except EditError as e:
            raise EditError(f"op {n} ({(op or {}).get('op') if isinstance(op, dict) else op}): {e}") from None
        if not (op.get("op") == "ids" and added):
            done.append(msg)
    validate(before, after, base)
    if not dry_run and after != before:
        save(path, after)
    return done


# --- brief --------------------------------------------------------------------------------

def _short(s, n=56) -> str:
    s = re.sub(r"\s+", " ", str(s or "")).strip()
    return s if len(s) <= n else s[:n - 1] + "…"


def _scene_text(sc: dict) -> str:
    parts = [str(sc[k]) for k in TEXT_KEYS if isinstance(sc.get(k), (str, int, float)) and str(sc.get(k)).strip()]
    lt = sc.get("lower_third")
    if isinstance(lt, dict) and lt.get("name"):
        parts.append(f"LT {lt['name']}")
    return " / ".join(parts)


def _media(sc: dict) -> str:
    for key in ("video", "image"):
        v = sc.get(key)
        if isinstance(v, str):
            return Path(v).name
        if isinstance(v, dict) and v.get("search"):
            return f"search:{_short(v['search'], 24)}"
    if sc.get("layout"):
        return f"layout:{sc['layout']}"
    if sc.get("kit"):
        return f"kit:{sc['kit'] if isinstance(sc['kit'], str) else sc['kit'].get('name')}"
    return "-"


def _voice_seconds(vo: dict, base: Path) -> tuple[float, bool]:
    """(seconds, exact): the voice file's length, else ~2.6 words a second."""
    f = vo.get("file")
    if isinstance(f, str):
        p = Path(f) if Path(f).is_absolute() else base / f
        if p.exists():
            try:
                from . import ff
                return ff.duration(p) + float(vo.get("delay", 0.3)), True
            except Exception:
                pass
    words = len(re.findall(r"\w+", str(vo.get("text") or "")))
    return (words / 2.6 / float(vo.get("speed", 1.0)) + float(vo.get("delay", 0.3)) if words else 0.0), False


def brief(path) -> str:
    """A compact summary of a video recipe for an LLM to read instead of the recipe."""
    from . import video
    path = Path(path)
    raw = load_raw(path)
    base = path.parent.resolve()
    r = copy.deepcopy(raw)
    missing = ensure_ids(r)
    scenes = r.get("scenes") or []
    vo = r.get("voiceover") if isinstance(r.get("voiceover"), dict) else {}
    voice_end, exact = _voice_seconds(vo, base) if vo else (0.0, True)
    fmt = r.get("format", "reel")
    fps = fmt.get("fps", 30) if isinstance(fmt, dict) else 30
    approx = not exact
    try:
        if any(isinstance(s, dict) and s.get("beats") and not s.get("duration") for s in scenes):
            raise SystemExit("beats")
        planned, trans, starts, total = video.plan(r, voice_end, fps, None)
    except (SystemExit, Exception):
        approx = True
        planned, trans, starts, t = [], [None], [], 0.0
        for k, s in enumerate(scenes):
            d = float(s.get("duration") or (s.get("beats") or 0) * 0.5 or r.get("scene_duration", 2.5))
            planned.append({**s, "duration": d})
            starts.append(t)
            t += d
            if k:
                tt = s.get("transition", r.get("transition", "cut"))
                trans.append({"type": tt if isinstance(tt, str) else (tt or {}).get("type", "cut")})
        total = t
    m = r.get("music")
    try:
        style = video._style(r)
    except SystemExit:
        style = None
    head = (f"recipe {path.name}: {len(scenes)} scenes, {'~' if approx else ''}{total:.1f}s, format "
            f"{fmt if isinstance(fmt, str) else str(fmt.get('w')) + 'x' + str(fmt.get('h'))}"
            f", look {r.get('look', 'brand')}, transition {style or r.get('transition', 'cut')}")
    lines = [head]
    if missing:
        lines.append(f"(ids {missing[0]}..{missing[-1]} are not in the file yet; `contentkit edit` writes them)")
    lines.append("scenes: id  start-end  kind  \"text\"  media  [transition in]  sfx")
    for k, sc in enumerate(planned):
        a, b = starts[k], starts[k] + float(sc["duration"])
        t = trans[k] if k < len(trans) else None
        tr = "" if not k or not t or (t.get("type") == "cut" and not t.get("edge")) \
            else f"[{t.get('edge') or t.get('type')}]"
        cues = [c if isinstance(c, str) else (c or {}).get("name") for c in sc.get("sfx") or []]
        extra = []
        if sc.get("elements"):
            extra.append(f"{len(sc['elements'])} elements")
        if sc.get("fx"):
            extra.append("fx " + ",".join(f if isinstance(f, str) else f.get("name", "?") for f in sc["fx"]))
        lines.append(f" {sc.get('id', k + 1):<4} {a:5.1f}-{b:<5.1f} {video._scene_kind(sc):<6} "
                     f"\"{_short(_scene_text(sc))}\"  {_media(sc)}"
                     + (f"  {tr}" if tr else "") + (f"  sfx:{','.join(map(str, cues))}" if cues else "")
                     + (f"  ({'; '.join(extra)})" if extra else ""))
    if vo:
        src = f"file {Path(vo['file']).name}" if vo.get("file") else f"tts {vo.get('engine', 'auto')}"
        vl, _ = voice_lines(vo.get("text") or "")
        lines.append(f"voice ({src}, {len(vl)} lines, ~{voice_end:.1f}s):")
        lines += [f" {n}. \"{_short(ln, 90)}\"" for n, ln in enumerate(vl, 1)]
    else:
        lines.append("voice: none")
    if m:
        m = {"file": m} if isinstance(m, str) else m
        name = Path(m["file"]).name if m.get("file") else f"search:{m.get('search')}"
        keys = ", ".join(f"{k} {m[k]}" for k in ("volume", "start", "duck", "sync", "pulse") if k in m)
        lines.append(f"music: {name}" + (f" ({keys})" if keys else ""))
    else:
        lines.append("music: none")
    counts = Counter()
    asked = None
    try:
        exp = [video.kits.expand(dict(s)) for s in planned]
        tr2 = [t if t else {"type": "cut"} for t in trans]
        quiet = lambda *a, **k: None          # the SFX policy logs what it trims; the brief only counts
        for name, _at, _v in video._cues(r, exp, tr2, starts, log=quiet):
            counts[name] += 1
        asked = len(video._cues(r, exp, tr2, starts, log=quiet, raw=True))
    except Exception:
        for sc in planned:
            for c in sc.get("sfx") or []:
                counts[c if isinstance(c, str) else c.get("name")] += 1
    played = sum(counts.values())
    trimmed = f", {asked - played} trimmed by the SFX policy" if asked is not None and asked > played else ""
    lines.append("sfx cues: " + (", ".join(f"{n} x{c}" for n, c in counts.most_common()) or "none")
                 + f"  (transition_sfx {r.get('transition_sfx', 'whoosh')}{trimmed})")
    cap = r.get("captions", True)
    lines.append(f"captions: {cap if isinstance(cap, bool) else cap.get('style', 'on')}"
                 + (f"; brand {Path(str(r['brand'])).name}" if r.get("brand") else ""))
    return "\n".join(lines)


def main_edit(recipe, op=None, args=(), ops_file=None, dry_run=False) -> int:
    args = ([op] if op else []) + list(args)       # options may come after the recipe and land in args
    if "--dry-run" in args:
        args.remove("--dry-run")
        dry_run = True
    if "--ops" in args:
        ops_file, args = _flag(args, "--ops")
    op, args = (args[0], args[1:]) if args else (None, [])
    try:
        if ops_file:
            data = json.loads(Path(ops_file).read_text() if ops_file != "-" else sys.stdin.read())
            ops = data.get("ops") if isinstance(data, dict) else data
        elif op:
            ops = [parse_cli(op, args)]
        else:
            raise EditError("give an operation or --ops ops.json")
        done = edit(recipe, ops, dry_run=dry_run)
    except (EditError, ValueError) as e:
        print(f"edit refused: {e}")
        return 1
    print(("dry run, not written: " if dry_run else "") + ("; ".join(done) or "no change"))
    return 0
