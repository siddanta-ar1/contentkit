"""REVERSE.md: what `contentkit reverse` found, with the evidence behind it and how to rebuild it.

Every claim points at a file in the same folder (REA Evidence JSON, design.json, the
reference analysis) so a person or an agent can check it. Inferences are labelled as such.
"""
import json
import re
from collections import Counter
from pathlib import Path

# library -> how contentkit rebuilds that kind of effect (our own implementation, never their code)
LIB_REBUILD = {
    "gsap": "timeline tweens: scene `elements` with `anim` + `at`/`until`, motionfx transitions on cuts",
    "ScrollTrigger": "scroll-driven reveals: one scene per section, cut on the beat (`contentkit beats`)",
    "anime": "keyframed tweens: `elements` anim pop / slide / bounce",
    "lottie": "vector animation: export the scene as video or rebuild with `elements` + stickers",
    "lottie-player": "vector animation: export the scene as video or rebuild with `elements` + stickers",
    "rive": "interactive vector animation: record it (scroll.mp4) and rebuild the loop with `elements`",
    "three": "3D/WebGL scene: record it and use the footage as a `video:` scene; contentkit is 2D",
    "pixi": "2D WebGL effects: record and reuse as footage, or approximate with motionfx fx",
    "lenis": "smooth scrolling: rebuild with slow `slide` motion and `dip`/`blur` transitions",
    "locomotive": "smooth/parallax scrolling: layered `elements` with `float`, slow push-ins",
    "swiper": "carousel: `contentkit poster` carousel recipe (one slide per card)",
    "splide": "carousel: `contentkit poster` carousel recipe (one slide per card)",
    "splitting": "per-letter text reveals: caption styles with word-by-word timing",
    "aos": "fade/slide-in on scroll: `elements` anim fade / slide, staggered `at`",
    "barba": "page transitions: motionfx `dip`, `whip-*` or `zoom-punch` between scenes",
}


def _load(path):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return None


def _nr(ev):
    """normalized_result of an Evidence record, or of a summary wrapper."""
    if not ev:
        return {}
    if "normalized_result" in ev:
        return ev["normalized_result"] or {}
    return (ev.get("summary") or {}).get("normalized_result") or {}


def _ms(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _overshoot(easing):
    m = re.match(r"cubic-bezier\(([^)]+)\)", easing or "")
    if not m:
        return False
    try:
        x1, y1, x2, y2 = (float(x) for x in m.group(1).split(","))
    except ValueError:
        return False
    return y1 > 1 or y2 > 1 or y1 < 0 or y2 < 0


def _motion_advice(anims):
    durs = [d for d in (_ms(a.get("duration")) for a in anims) if d and d > 0]
    loops = sum(1 for a in anims if a.get("iterations") in (None, "Infinity") or str(a.get("iterations")) == "inf"
                or (isinstance(a.get("iterations"), (int, float)) and a["iterations"] > 50))
    over = sum(1 for a in anims if _overshoot(a.get("easing")))
    tips = []
    if durs:
        med = sorted(durs)[len(durs) // 2]
        feel = "snappy" if med < 250 else "standard" if med <= 600 else "slow / cinematic"
        tips.append(f"Median animation {med:.0f} ms ({feel}).")
        if med < 250:
            tips.append("Snappy timing: use `whip-*` / `zoom-punch` transitions and `anim: pop` elements.")
        elif med > 600:
            tips.append("Slow timing: use `dip`, `blur` or `light-leak` transitions and `anim: fade` / `float`.")
        else:
            tips.append("Standard timing: `anim: slide` / `fade` elements, `flash` or `dip` on section changes.")
    if over:
        tips.append(f"{over} animation(s) overshoot (spring easing): `anim: bounce` or `pop` matches that feel.")
    if loops:
        tips.append(f"{loops} looping animation(s) (marquees, pulses, spinners): `anim: float` or a looping sticker.")
    return tips


def _ease_advice(tweens):
    eases = Counter(t["ease"].split("(")[0].split(".")[0].lower() for t in tweens)
    durs = sorted(t["duration"] for t in tweens if t["duration"])
    tips = []
    if durs:
        tips.append(f"Median tween {durs[len(durs) // 2]:.2f} s.")
    if eases.get("back") or eases.get("elastic") or eases.get("bounce"):
        tips.append("Overshoot eases (back / elastic / bounce): `anim: bounce` or `pop` elements give the same spring.")
    if any(eases.get(k) for k in ("expo", "power3", "power4", "circ")):
        tips.append("Hard ease-outs (expo / power3-4): fast start, long settle: `anim: slide` with `zoom-punch` "
                    "or `whip-*` transitions.")
    if any(eases.get(k) for k in ("sine", "none", "linear")):
        tips.append("Linear / sine eases (marquees, floats, scrubs): `anim: float`, or a steady push-in on footage.")
    if any(t["stagger"] for t in tweens):
        tips.append("Staggered tweens (lists and letters revealing one after another): give each element its own "
                    "`at`, about 0.05-0.1 s apart, or word-by-word captions.")
    return tips


def _web_section(out, lines):
    d = _load(out / "design.json") or {}
    page = _nr(_load(out / "web-page.json"))
    bundle = _nr(_load(out / "web-bundle.json"))

    shots = [f for f in ("page.png", "scroll.mp4") if (out / f).exists()]
    if shots:
        lines += ["## Look", "", " · ".join(f"[{f}]({f})" for f in shots) +
                  " (full-page screenshot; a scroll-through you can cut into a reel or use as a reference)", ""]

    libs = d.get("libraries") or {}
    if libs:
        lines += ["## Libraries in use (detected live in the page)", "", "| Library | Version | Rebuild in contentkit |",
                  "|---|---|---|"]
        for k, v in libs.items():
            lines.append(f"| {k} | {v} | {LIB_REBUILD.get(k, '—')} |")
        lines.append("")

    if d.get("palette"):
        p = d["palette"]
        lines += ["## Palette", "", "| Role | Colour |", "|---|---|"] + \
                 [f"| {k} | `{v}` |" for k, v in p.items()] + \
                 ["", f"Other swatches: {' '.join('`'+s+'`' for s in d.get('swatches', [])[:10])}",
                  "Ready to use: `brand.draft.yaml` (pass it as `brand:` in a recipe, or `contentkit brand`).", ""]

    typo = d.get("typo") or {}
    if typo:
        lines += ["## Type", "", "| Element | Family | Size | Weight | Line height | Tracking | Case |",
                  "|---|---|---|---|---|---|---|"]
        for el, t in typo.items():
            fam = (t.get("family") or "").split(",")[0].strip("\"' ")
            lines.append(f"| {el} | {fam} | {t.get('size')} | {t.get('weight')} | {t.get('line_height')} | "
                         f"{t.get('letter_spacing')} | {t.get('transform')} |")
        if d.get("loaded_fonts"):
            lines.append(f"\nWeb fonts loaded: {', '.join(sorted(set(f.split('|')[0] for f in d['loaded_fonts'])))}")
        lines.append("")

    anims = d.get("animations") or []
    if anims or d.get("keyframes") or d.get("transitions"):
        lines += ["## Motion", "",
                  f"{len(anims)} animation(s) running at load, {d.get('animations_after_scroll', '?')} after scrolling "
                  "(the difference is scroll-triggered).", ""]
        if anims:
            groups = Counter((a.get("type"), a.get("name") or "-", round(_ms(a.get("duration")) or 0),
                              a.get("easing"), str(a.get("iterations"))) for a in anims)
            lines += ["| Kind | Name | Duration ms | Easing | Repeats | Count |", "|---|---|---|---|---|---|"]
            for (t, n, dur, e, it), c in groups.most_common(15):
                lines.append(f"| {t} | {n} | {dur} | `{e}` | {it} | {c} |")
            lines.append("")
        if d.get("keyframes"):
            lines.append("CSS @keyframes: " + ", ".join(f"`{k['name']}`" for k in d["keyframes"][:25]) +
                         " (full rules in design.json)")
        tr = Counter(d.get("transitions") or {})
        if tr:
            lines += ["", "Most used CSS transitions:"] + [f"- `{k}` ×{v}" for k, v in tr.most_common(6)]
        lines += [""] + [f"- {t}" for t in _motion_advice(anims)] + [""]

    m = d.get("motion") or {}
    if m.get("tweens") or m.get("scroll_triggers") or m.get("anime"):
        lines += ["## Motion timelines (read from the animation library itself)", ""]
        tw = m.get("tweens") or []
        if tw:
            lines += [f"GSAP: {len(tw)} tween(s) alive at capture, {sum(1 for t in tw if t['scroll'])} driven by scroll.", "",
                      "| Ease | Duration s | Properties | Stagger | Repeat | Target | Count |", "|---|---|---|---|---|---|---|"]
            groups = Counter((t["ease"], t["duration"], ",".join(t["props"]), t["stagger"] or "", t["repeat"], t["target"] or "")
                             for t in tw)
            for (e, du, pr, st, rp, tg), c in groups.most_common(15):
                lines.append(f"| `{e}` | {du} | {pr} | {st} | {rp} | {tg} | {c} |")
            lines += [""] + [f"- {t}" for t in _ease_advice(tw)] + [""]
        sts = m.get("scroll_triggers") or []
        if sts:
            lines += [f"ScrollTrigger: {len(sts)} trigger(s); {sum(1 for x in sts if x['pin'])} pinned, "
                      f"{sum(1 for x in sts if x['scrub'])} scrubbed (motion tied to scroll position).", "",
                      "| Trigger | Start | End | Scrub | Pin |", "|---|---|---|---|---|"] + \
                     [f"| {x['trigger']} | {x['start']} | {x['end']} | {x['scrub']} | {x['pin']} |" for x in sts[:12]] + \
                     ["", "- In a reel, each pinned or scrubbed section becomes one scene; the scroll distance becomes "
                      "the scene length (cut it to the beat with `contentkit beats`).", ""]
        an = m.get("anime") or []
        if an:
            lines += [f"anime.js: {len(an)} running animation(s): " +
                      ", ".join(f"{a.get('easing')} {a.get('duration')} ms" for a in an[:8]), ""]
        lines.append("A tween that finished before the capture is gone from GSAP's timeline, so intro animations can "
                     "be missing; scroll.mp4 shows them.")
        lines.append("")

    res = d.get("resources") or []
    if res or d.get("videos"):
        kinds = Counter()
        for r in res:
            u = r["url"].split("?")[0].lower()
            kind = ("font" if re.search(r"\.(woff2?|ttf|otf)$", u) else "video" if re.search(r"\.(mp4|webm|m3u8|mov)$", u)
                    else "lottie/json" if u.endswith((".json", ".lottie")) else "rive" if u.endswith(".riv")
                    else "image" if re.search(r"\.(png|jpe?g|webp|avif|gif|svg)$", u) else "script" if u.endswith(".js")
                    else "css" if u.endswith(".css") else r.get("type") or "other")
            kinds[kind] += 1
        lines += ["## Media and assets", "", ", ".join(f"{k}: {v}" for k, v in kinds.most_common()), ""]
        anim_files = [r["url"] for r in res if r["url"].split("?")[0].lower().endswith((".json", ".lottie", ".riv"))]
        if anim_files:
            lines += ["Animation files (Lottie / Rive candidates):"] + [f"- {u}" for u in anim_files[:10]] + [""]
        if d.get("videos"):
            lines += ["Videos on the page (break one down with `contentkit reverse <url>`):"] + \
                     [f"- {u}" for u in d["videos"][:10]] + [""]

    scripts = (page.get("scripts") or {}).get("items") or []
    obs = bundle.get("observations") or {}
    if scripts or obs:
        lines += ["## Code evidence (REA)", ""]
        if scripts:
            lines += ["| Script | KB |", "|---|---|"] + \
                     [f"| {s.get('url') or '(inline)'} | {round((s.get('length') or 0) / 1024)} |"
                      for s in sorted(scripts, key=lambda s: -(s.get("length") or 0))[:12]] + [""]
        eps = obs.get("endpoints") or []
        if eps:
            lines += ["Endpoints seen in the code: " + ", ".join(f"`{e.get('value')}` ({e.get('mechanism')})" for e in eps[:12]), ""]
        routes = obs.get("routes") or []
        if routes:
            lines += ["Routes: " + ", ".join(f"`{r.get('value') or r.get('path') or r}`" for r in routes[:15]), ""]
        comp = bundle.get("completeness") or {}
        if comp:
            lines.append(f"Bundle analysis: {comp.get('parsed_scripts')} scripts parsed, status {comp.get('status')}; "
                         f"{len(bundle.get('inferences') or [])} low-confidence endpoint candidates, "
                         f"{len(bundle.get('unknowns') or [])} open unknowns (see web-bundle.json).")
        dom = page.get("dom") or {}
        if dom:
            lines.append(f"DOM: {dom.get('total_nodes')} nodes; accessibility tree: "
                         f"{(page.get('accessibility') or {}).get('total_nodes')} nodes (web-page.json).")
        lines.append("")


def _generic_section(out, lines):
    for name in ("app.json", "capture.json", "trace.json", "artifact.json"):
        ev = _load(out / name)
        if not ev:
            continue
        nr = _nr(ev)
        lines += [f"## REA evidence: {name}", "",
                  f"Operation `{ev.get('operation') or (ev.get('summary') or {}).get('operation')}`, "
                  f"confidence `{ev.get('confidence')}`.", ""]
        if isinstance(nr, dict):
            lines += ["| Section | Size |", "|---|---|"]
            for k, v in nr.items():
                size = len(v) if isinstance(v, (list, dict, str)) else v
                lines.append(f"| {k} | {size} |")
            lines.append("")
            for k in ("summary", "statistics", "coverage"):
                v = nr.get(k)
                if isinstance(v, dict):
                    flat = {a: b for a, b in v.items() if isinstance(b, (int, float, str, bool)) and len(str(b)) < 80}
                    if flat:
                        lines += [f"{k.capitalize()}: " + ", ".join(f"{a} {b}" for a, b in list(flat.items())[:14]), ""]
        lims = ev.get("limitations") or nr.get("limitations") or []
        if lims:
            lines += ["Limitations REA states:"] + [f"- {l if isinstance(l, str) else json.dumps(l)[:200]}" for l in lims[:6]] + [""]


def write_report(out, meta):
    out = Path(out)
    kind = meta["kind"]
    lines = [f"# Reverse: {meta.get('title') or meta['target']}", "",
             f"- Target: {meta['target']}", f"- Kind: {kind}", f"- When: {meta['at']}"]
    if meta.get("rea"):
        lines.append(f"- REA: rea-agents {meta['rea']} (evidence JSON files in this folder)")
    lines.append("")
    if kind == "video":
        lines += ["The shot-by-shot breakdown is in [ANALYSIS.md](ANALYSIS.md) (analysis.json, shots.jpg).", "",
                  "Rebuild the edit on your own footage:", "",
                  f"    contentkit reference recipe {out}/analysis.json --media <your media folder> -o recipe.yaml", ""]
    elif kind == "web":
        _web_section(out, lines)
    else:
        _generic_section(out, lines)
    lines += ["## Go deeper", "",
              "Open Claude Code in this project: REA's tools are registered (`claude mcp add rea --scope local`; `contentkit rea mcp-config` prints the entry), so you can ask, e.g.",
              f"\"Using the evidence in {out}, explain how <feature> works and rebuild it as a contentkit recipe.\"", "",
              "Use what you learn to build your own version. Don't copy proprietary code, fonts or assets "
              "without a licence (REA's DISCLAIMER and most sites' terms say the same).", ""]
    path = out / "REVERSE.md"
    path.write_text("\n".join(lines))
    return path
