"""contentkit command line. `contentkit <command> -h` for options.

Design      poster, post, print, looks, layouts, brand, safezone
Plan        shotlist, hooks, reference, reverse, places
Video       video, recipe, edit, template, cut, textcut, captions, proof, analyze
Audio       beats, clean, master, tts, sfx, voice
Finish      enhance, qa
Clipping    clip, drive
Learning    study
Assets      fetch, canva, formats, sources, find, icon, meme, font, ui, palette
Setup       skill, private, config, rea
"""
import argparse
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

import yaml

from . import ff, sfx
from .formats import FORMATS

PATH_KEYS = ("image", "images", "video", "file", "logo", "brand", "look", "voice", "lut", "music", "avatar")


def _load(path):
    path = Path(path)
    data = yaml.safe_load(path.read_text())
    base = path.parent.resolve()

    # Resolve relative asset paths against the recipe's folder so recipes are portable.
    def resolve(v):
        return str((base / v).resolve()) if isinstance(v, str) and not Path(v).is_absolute() \
            and (base / v).is_file() else v

    def fix(node):
        if isinstance(node, dict):
            out = {}
            for k, v in node.items():
                if k in PATH_KEYS and isinstance(v, str):
                    out[k] = resolve(v)
                elif k in PATH_KEYS and isinstance(v, list):  # images: [a.jpg, b.jpg]
                    out[k] = [resolve(x) for x in v]
                else:
                    out[k] = fix(v)
            return out
        if isinstance(node, list):
            return [fix(v) for v in node]
        return node
    return fix(data)


def cmd_sfx(a):
    if a.action == "init":
        names = sfx.build_sfx_pack(force=a.force)
        print(f"{len(names)} sounds in {sfx.LIBRARY}:\n  " + ", ".join(names))
    elif a.action == "list":
        for name, meta in sorted(sfx.list_sfx().items()):
            print(f"{name:<16} {meta['license']:<28} {meta.get('source', '')}")
    elif a.action == "add":
        print(sfx.add_sfx(a.target, a.name, a.source or "", a.license or ""))
    elif a.action == "import":
        sfx.import_pack(a.target, a.name or Path(a.target).stem, a.license or "UNKNOWN - check before publishing", a.source or "")
    elif a.action == "get":
        if not a.target:
            print("known CC0 packs: " + ", ".join(sfx.KNOWN_PACKS))
        else:
            sfx.get_pack(a.target)
    elif a.action == "freesound":
        sfx.get_freesound(a.target, a.name)
    elif a.action == "openverse":
        if a.target:
            sfx.get_openverse(a.target, a.name)
        else:
            sfx.fill_roles()
    elif a.action == "roles":
        man = sfx.list_sfx()
        for role in sfx.ROLES:
            takes = [k for k, v in man.items() if v.get("role") == role]
            print(f"{role:<8} {len(takes):>3} recordings" + (f"  e.g. {takes[0]}" if takes else "  (synth fallback)"))
    elif a.action == "lint":
        from . import sfx_policy
        if not a.target:
            raise SystemExit("usage: contentkit sfx lint <recipe.yaml>")
        res = sfx_policy.lint(_load(a.target))
        print(sfx_policy.lint_report(res))
        if res["violations"]:
            raise SystemExit(1)
    elif a.action == "play":
        player = shutil.which("ffplay")
        subprocess.run([player, "-autoexit", "-nodisp", "-loglevel", "error", str(sfx.sfx_path(a.target))])


def _poster(spec, output, recipe_path):
    from .layouts import render_carousel, render_poster
    if spec.get("slides"):
        for p in render_carousel(spec, output or Path(recipe_path).stem):
            print(p)
    else:
        print(render_poster(spec, output or Path(recipe_path).with_suffix(".jpg").name))


def cmd_post(a):
    spec = _load(a.recipe)
    if spec.get("layout") or any(s.get("layout") for s in spec.get("slides", [])):
        return _poster(spec, a.output, a.recipe)
    from .post import render_carousel, render_post  # classic single-card engine
    if spec.get("slides"):
        for p in render_carousel(spec, a.output or Path(a.recipe).stem):
            print(p)
    else:
        print(render_post(spec, a.output or Path(a.recipe).with_suffix(".png").name))


def cmd_poster(a):
    spec = _load(a.recipe)
    if a.format:
        spec["format"] = a.format
    if a.layout:
        spec["layout"] = a.layout
    _poster(spec, a.output, a.recipe)


def cmd_print(a):
    from .printing import export_print
    spec = _load(a.recipe)
    base = a.output or Path(a.recipe).stem + f"-{a.size}"
    for f in export_print(spec, base, a.size, a.dpi, a.orientation, not a.no_marks, a.icc):
        print(f)


def cmd_video(a):
    from .video import render_video
    recipe = _load(a.recipe)
    if a.only:
        recipe["deliver"] = a.only.split(",")
    if a.no_cache:
        recipe["cache"] = False
    render_video(recipe, a.output or Path(a.recipe).stem, workdir=a.keep)


def cmd_recipe(a):
    from .recipe_edit import OP_SCHEMA, EditError, brief
    try:
        print(brief(a.recipe))
        if a.schema:
            print("\n" + OP_SCHEMA)
    except EditError as e:
        raise SystemExit(str(e))


def cmd_edit(a):
    from .recipe_edit import main_edit
    raise SystemExit(main_edit(a.recipe, a.op, a.args, ops_file=a.ops, dry_run=a.dry_run))


def cmd_cut(a):
    from .audio import silence_cut
    out = a.output or str(Path(a.input).with_name(Path(a.input).stem + "_cut" + Path(a.input).suffix))
    silence_cut(a.input, out, a.threshold, a.min_silence, a.pad, a.punch)
    print(out)


def cmd_textcut(a):
    from .textcut import run
    run(a.input, apply=a.apply, fillers=a.fillers, output=a.output, model=a.model, language=a.language,
        pad=a.pad, max_gap=a.max_gap, punch=a.punch, srt=a.srt)


def cmd_clean(a):
    from .audio import clean_voice, master
    out = Path(a.output or Path(a.input).with_name(Path(a.input).stem + "_clean.wav"))
    clean_voice(a.input, out, a.strength)
    if a.master:
        print(master(out, out.with_name(out.stem + "_mastered.wav")))
    print(out)


def cmd_voice(a):
    if a.action == "polish":
        from .audio import polish_voice
        print(polish_voice(a.input, a.output or Path(a.input).with_name(Path(a.input).stem + "_polished.wav")))
    else:
        from .script_direction import V3_TAGS, to_v3
        if a.tags:
            for tag, use in V3_TAGS.items():
                print(f"[{tag}]".ljust(14) + use)
        if a.input:
            text = to_v3(Path(a.input).read_text())
            if a.output:
                Path(a.output).write_text(text + "\n")
            else:
                print(text)


def cmd_enhance(a):
    from .enhance import enhance
    out = a.output or str(Path(a.input).with_name(Path(a.input).stem + "_enhanced" + Path(a.input).suffix))
    enhance(a.input, out, a.fmt, a.upscale, a.max_usd, a.start, a.duration, tuple(a.focus), a.sharpen)


def cmd_qa(a):
    from .qa import qa
    if not qa(a.video, a.output, a.reference, a.fix_sar)["ok"]:
        raise SystemExit(1)


def cmd_master(a):
    from .audio import master
    from . import ff
    if any(s["codec_type"] == "video" and not s.get("disposition", {}).get("attached_pic")
           for s in ff.probe(a.input)["streams"]):
        # a video: normalise the audio, copy the picture untouched (writing .wav here dropped the video)
        out = a.output or str(Path(a.input).with_name(Path(a.input).stem + "_master.mp4"))
        ff.run(["-i", a.input, "-map", "0:v:0", "-map", "0:a:0", "-c:v", "copy",
                "-af", f"loudnorm=I={a.lufs}:TP={a.tp}:LRA=11", "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
                "-movflags", "+faststart", out])
        print(out)
        return
    out = a.output or str(Path(a.input).with_name(Path(a.input).stem + "_master.wav"))
    print(json.dumps(master(a.input, out, {"I": a.lufs, "TP": a.tp, "LRA": 11}), indent=2))
    print(out)


def cmd_proof(a):
    from .proof import image_board, video_sheet
    paths = [Path(p) for p in a.inputs]
    if len(paths) == 1 and paths[0].suffix.lower() in (".mp4", ".mov", ".mkv", ".webm"):
        print(video_sheet(paths[0], a.output or paths[0].with_name(paths[0].stem + "-proof.jpg"), a.frames,
                          brand=a.brand))
    else:
        files = [f for p in paths for f in (sorted(p.glob("*.[jp][pn]g")) if p.is_dir() else [p])]
        print(image_board(files, a.output or "board.jpg", a.cols, brand=a.brand, title=a.title))


def cmd_safezone(a):
    from PIL import Image, ImageDraw
    from .formats import SAFE_ZONES, safe_zone
    src = Path(a.input)
    if src.suffix.lower() in (".mp4", ".mov", ".mkv", ".webm"):
        from .proof import _frame
        img = _frame(src, a.at, ff.probe(src)["streams"][0].get("width") or 1080)
    else:
        img = Image.open(src).convert("RGB")
    w, h = img.size
    platforms = list(SAFE_ZONES) if a.platform == "all" else [a.platform]
    over = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(over)
    colors = [(230, 30, 60), (0, 160, 255), (255, 170, 0), (60, 200, 120), (180, 80, 255)]
    for i, name in enumerate(platforms):
        z = safe_zone(w, h, name)
        c = colors[i % len(colors)]
        if len(platforms) == 1:
            for box in ((0, 0, w, z["top"]), (0, h - z["bottom"], w, h), (0, 0, z["left"], h), (w - z["right"], 0, w, h)):
                d.rectangle(box, fill=c + (90,))
        d.rectangle((z["left"], z["top"], w - z["right"], h - z["bottom"]), outline=c + (255,), width=max(2, w // 360))
        from .typo import Style, draw as tdraw, layout as tlayout
        st = Style("IBM Plex Mono:medium", max(14, w // 50), tracking=40, upper=True, color="#%02x%02x%02x" % c)
        y = w // 40 + i * st.size * 1.6
        d.rectangle((w // 40 - 6, y - 6, w // 40 + st.size * 9, y + st.size * 1.1), fill=(0, 0, 0, 150))
        tdraw(d, tlayout(name, st, w), w // 40, y)
    img = Image.alpha_composite(img.convert("RGBA"), over).convert("RGB")
    out = a.output or str(src.with_name(src.stem + "-safezone.jpg"))
    img.save(out, quality=90)
    print(out, " ".join(platforms))


def cmd_looks(a):
    from . import imagefx as fx
    if a.preview:
        from PIL import Image
        src = Image.open(a.preview)
        src.thumbnail((640, 640))
        names = list(fx.LOOKS)
        cols = 5
        sheet = Image.new("RGB", (src.width * cols, src.height * ((len(names) + cols - 1) // cols)), "white")
        for i, n in enumerate(names):
            sheet.paste(fx.grade(src, n), ((i % cols) * src.width, (i // cols) * src.height))
        out = a.output or "looks.jpg"
        sheet.save(out, quality=90)
        print(out, "  order:", ", ".join(names))
    elif a.export:
        print(fx.write_cube(a.export, a.output or f"{a.export}.cube"))
    else:
        print("\n".join(fx.LOOKS))


def cmd_layouts(a):
    from .layouts import LAYOUTS, REQUIRED
    for name, fn in LAYOUTS.items():
        print(f"{name:<10} needs {', '.join(REQUIRED[name]):<14} {fn.__doc__.strip().splitlines()[0]}")


def cmd_brand(a):
    from .brand import PRESETS, load_brand
    if a.action == "init":
        out = Path(a.output or "brand.yaml")
        if out.exists():
            raise SystemExit(f"{out} exists; not overwriting")
        b = load_brand(a.preset)
        data = {"name": a.name or "Your Brand", "handle": "@yourbrand", "url": "yourbrand.com",
                "colors": b.colors, "type": b.type, "look": b.look, "grain": b.grain,
                "captions": {"style": "clean"}}
        out.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True))
        print(out)
    else:
        print("presets:", ", ".join(PRESETS))


def cmd_tts(a):
    from .voice import build_banks, check_script, demo, enroll_voice, setup_nepali, synthesize
    if a.bank:
        build_banks(a.bank, a.only.split(",") if a.only else None, a.force)
        return
    if a.check:
        text = Path(a.check[1:]).read_text() if a.check.startswith("@") else a.check
        segs, warns = check_script(text, a.style)
        for s in segs:
            mark = f"{s['emotion']}" + (f" {s['intensity']:g}" if s["intensity"] != 1 else "") + \
                (f" x{s['pace']:g}" if s["pace"] != 1 else "")
            print(f"[{mark:<14}] {s['text']}" + (f"   *{', '.join(s['emphasis'])}*" if s["emphasis"] else "") +
                  (f"   (pause {s['pause']:g})" if s["pause"] is not None else ""))
        for w in warns:
            print("warning:", w)
        return
    if a.enroll:
        if not a.recording:
            raise SystemExit("give the recordings: --enroll NAME --recording a.wav [--recording b.m4a] --gender male")
        enroll_voice(a.enroll, a.recording, a.gender)
        return
    if a.setup:
        setup_nepali()
        if not (a.text or a.demo):
            return
    if a.demo:
        demo(a.demo, a.takes or 2)
        return
    if not a.text:
        raise SystemExit("give the text to say (or --setup)")
    text = Path(a.text[1:]).read_text() if a.text.startswith("@") else a.text
    pitch = a.pitch if a.pitch in ("very-low", "low", "mid", "high", "very-high") else float(a.pitch)
    path, engine = synthesize(text, a.output, a.engine, a.voice, a.speed, a.style, pitch, a.takes)
    print(f"{path} ({engine}, {ff.duration(path):.1f}s)")


def cmd_captions(a):
    from .captions import align_script, transcribe, write_ass, write_srt
    from .fonts import FONT_DIR
    src = Path(a.input).resolve()
    words = transcribe(src, a.model) if not a.text else None
    if not words:
        if not a.text:
            raise SystemExit("Install faster-whisper (pip install faster-whisper) or pass --text with the script.")
        words = align_script(a.text, ff.duration(src))
    if a.srt:
        print(write_srt(words, src.with_suffix(".srt")))
    v = next(s for s in ff.probe(src)["streams"] if s["codec_type"] == "video")
    out = Path(a.output or src.with_name(src.stem + "_captioned.mp4")).resolve()
    with tempfile.TemporaryDirectory(prefix="contentkit-cap-") as tmp:
        work = Path(tmp)
        write_ass(words, work / "captions.ass", v["width"], v["height"], accent=a.accent,
                  words_per_line=a.words, style=a.style)
        ff.run(["-i", src, "-vf", f"ass=captions.ass:fontsdir='{FONT_DIR}'", "-c:v", "libx264", "-crf", 18,
                "-pix_fmt", "yuv420p", "-c:a", "copy", out], cwd=work)
    print(out)


def cmd_fetch(a):
    from .fetch import download, library
    if a.doctor or a.update:
        from . import ytdlp
        if a.update and not ytdlp.update(nightly=True):
            raise SystemExit("update failed")
        print(ytdlp.status())
        return
    if a.list is not None:
        for e in library(a.list or None):
            size = f"{e['duration_s']}s" if e.get("duration_s") else f"{e.get('width')}x{e.get('height')} 360°"
            print(f"{e['file']}\n    {e.get('title')}  ·  {e.get('uploader')}  ·  {size}")
        return
    start = end = None
    if a.section:
        start, end = a.section.split("-")
    path, meta = download(a.url, a.audio, a.out, a.license or "", start, end, search=a.search,
                          browser=a.browser, cookies=a.cookies, pano_width=a.pano_width, pano_faces=a.faces)
    print(f"{path}\n{json.dumps(meta, indent=2, ensure_ascii=False)}")


def cmd_places(a):
    from . import places
    if a.action in ("doctor", "update"):
        if a.action == "update" and not places.update(force=True):
            raise SystemExit("update failed")
        print(places.status())
        return
    if a.action == "list":
        places.summary(a.cities[0] if a.cities else None, a.out, a.find, a.top)
        return
    keys = list(places.CITIES) if not a.cities or a.cities == ["all"] else a.cities
    keys = list(dict.fromkeys(places.city(k) for k in keys))
    what = [w for w in a.what.split(",")] if a.what else None
    for k in keys:
        print(places.scrape(k, what, a.out, a.depth, a.email, a.lang, a.concurrency, a.fresh, a.keep_all))


def cmd_campaigns(a):
    from . import campaigns
    if a.sources:
        for x in campaigns.SOURCES:
            print(f"{x['mode']:6}  {x['name']:26} {x['url']}\n        {x['note']}")
        return
    campaigns.run(a.topic, a.min_rate, a.out, a.details, a.max_details, a.drive)


def cmd_whop(a):
    import json
    from . import whop
    if a.action == "list":
        rows = whop.list_bounties(goal=None if a.any_goal else "clipping", status=None if a.all else "open")
        print(json.dumps(rows, indent=1)) if a.json else whop.print_list(rows)
        return
    if a.file:
        bounty = json.loads(open(a.file).read())
    elif a.bounty:
        bounty = whop.get_bounty(a.bounty)
    else:
        raise SystemExit("give a bounty id (see: contentkit whop list) or --file bounty.json")
    if a.action == "show":
        whop.show(bounty)
        d, _ = whop.prepare(bounty, a.out)
        print(f"saved: {d}/RULES.md, brief.yaml, bounty.json")
        return
    whop.make(bounty, videos=a.video, n=a.n, out_root=a.out, use_unclear=not a.source_only, section=a.section,
              model=a.model, llm=a.llm, layout=a.layout, style=a.style, browser=a.browser,
              drive=not a.no_drive, brief_path=a.brief)


def cmd_analyze(a):
    from .analyze import analyze, render_text, save
    r = analyze(a.video, a.kind)
    print(render_text(r))
    if a.json:
        save(r, a.json)


def cmd_reference(a):
    from . import reference
    if a.action == "analyze":
        reference.analyze(a.target, a.output or f"refs/{Path(a.target).stem[:40] or 'reference'}", a.transcribe)
    else:
        if not a.media:
            raise SystemExit("--media FOLDER is required for `reference recipe`")
        print(reference.recipe(a.target, a.media, Path(a.output or "recipe.yaml"), a.use_audio, a.format))


def cmd_shotlist(a):
    from .playbook import shotlist_md
    text = shotlist_md(a.kind)
    if a.output:
        Path(a.output).write_text(text)
        print(a.output)
    else:
        print(text)


def cmd_hooks(a):
    from . import playbook
    if a.args and a.args[0] == "collect":
        playbook.collect(a.args[1:], a.seconds, a.browser)
        print(f"saved in {playbook.HOOK_LIBRARY}")
    else:
        print(playbook.hooks_md(a.args[0] if a.args else None))


def cmd_beats(a):
    from .beats import analyze
    info = analyze(a.song, 0, 240, a.bpm, hook_window=a.window)
    bar = 4 * info["beat"]
    print(f"bpm         {info['bpm']:.1f}\nbeat        {info['beat']:.3f}s   bar {bar:.3f}s\n"
          f"first beat  {info['first_beat']:.3f}s\nhook        {info['hook']:.2f}s  "
          f"(most energetic {a.window:g}s, on a downbeat; use music.start: hook)")


def cmd_config(a):
    from . import config
    if a.key and a.value is not None:
        config.set_value(a.key, a.value)
    print(yaml.safe_dump(config.load(), sort_keys=True) or "{}")


def cmd_private(a):
    from . import config
    if a.state != "status":
        config.set_value("private", a.state == "on")
    on = config.private()
    print(f"private mode {'ON' if on else 'off'}: downloads are labelled "
          + ("'private use (local only)'" if on else "'UNKNOWN' until you record a license"))


def _install_social_post(src, dest):
    """Copy the vendored social-post skill. Files upstream manages (its .social-post-managed.json)
    are refreshed; everything else (voice_quick.md, current_brief.md, data/...) is only created
    when missing, so the user's private voice, brief and outcome data survive a reinstall."""
    import json
    managed = set(json.loads((src / ".social-post-managed.json").read_text())["managed_paths"])
    managed |= {".social-post-managed.json", "LICENSE", "UPSTREAM.md"}
    new = kept = 0
    for f in sorted(src.rglob("*")):
        if not f.is_file() or "__pycache__" in f.parts:
            continue
        rel = f.relative_to(src).as_posix()
        out = dest / rel
        if out.exists() and rel not in managed:
            kept += 1
            continue
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(f, out)
        new += 1
    return new, kept


def cmd_skill(a):
    skill_dir = Path(__file__).parent / "skill"
    src = skill_dir / "SKILL.md"
    if a.action == "show":
        print((skill_dir / "social-post" / "SKILL.md" if a.only == "social-post" else src).read_text())
        return
    base = Path.home() / ".claude" if a.target == "global" else Path(a.target).expanduser() / ".claude"
    if a.only in ("all", "contentkit"):
        dest = base / "skills" / "contentkit" / "SKILL.md"
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)
        print(f"installed {dest}\nAsk Claude Code for a video, reel or poster there and it will use contentkit.")
    if a.only in ("all", "social-post"):
        dest = base / "skills" / "social-post"
        new, kept = _install_social_post(skill_dir / "social-post", dest)
        print(f"installed {dest} ({new} files written, {kept} of your own files kept)\n"
              "Ask for post copy, outcome logging or pattern analysis there and it will use social-post.")


def cmd_template(a):
    tdir = Path(__file__).parent / "templates"
    if a.action == "list":
        for t in sorted(tdir.glob("*.yaml")):
            first = t.read_text().splitlines()[0].lstrip("# ")
            print(f"{t.stem:<16} {first}")
        return
    src = tdir / f"{a.name}.yaml"
    if not src.exists():
        raise SystemExit(f"No template '{a.name}'. contentkit template list")
    dest = Path(a.dest or a.name)
    dest.mkdir(parents=True, exist_ok=True)
    (dest / "media").mkdir(exist_ok=True)
    recipe = dest / "recipe.yaml"
    if recipe.exists():
        raise SystemExit(f"{recipe} exists; not overwriting")
    shutil.copy2(src, recipe)
    print(f"{recipe}\n{dest / 'media'}/   <- put photos and clips here, then fill the <...> values")


def cmd_study(a):
    from . import study
    res = study.build(a.sources, out=a.output, language=a.lang, depth=a.depth, only=a.only,
                      with_frames=not a.no_frames, force_whisper=a.whisper, whisper_model=a.whisper_model,
                      llm=a.llm, model=a.model, workers=a.workers, browser=a.browser, part_minutes=a.part_minutes,
                      keep_video=a.keep_video, questions=a.questions, title=a.title, render_only=a.render_only,
                      pdf=not a.no_pdf)
    for k, v in res.items():
        print(f"{k}: {v}")


def cmd_clip(a):
    from . import clip, live
    brief = clip.load_brief(a.brief, min_seconds=a.min, max_seconds=a.max, credit=a.credit,
                            disclosure=True if a.ad else None, min_score=a.min_score)
    common = dict(brief=brief, out_root=a.out, language=a.lang, script=a.script, model=a.model, llm=a.llm,
                  llm_model=a.llm_model, layout=a.layout, style=a.style, browser=a.browser,
                  drive=not a.no_drive, title_seconds=a.title_seconds)
    if a.latest:
        from . import drive as gdrive, trending
        trending.loop(a.latest, gdrive.root(), every_minutes=a.every, limit=a.n, min_views=a.min_views,
                      min_per_hour=a.min_per_hour)
        return
    if a.discover and a.spikes:
        from . import spikes
        spikes.watch(a.discover, top=a.top, urls=a.extra or [], brief=clip.load_brief(
                         a.brief, min_seconds=a.min or 12, max_seconds=a.max or 59,
                         min_score=a.min_score if a.min_score is not None else 55, credit=a.credit,
                         disclosure=True if a.ad else None),
                     out_root=a.out, seg_seconds=a.segment if a.segment != 180 else 30, quality=a.quality,
                     buffer_minutes=a.buffer, caption_model=a.model if a.model != "auto" else "small",
                     judge_model=a.llm_model, script=a.script, layout=a.layout, style=a.style,
                     drive=not a.no_drive, max_hours=a.max_hours, browser=a.browser)
        return
    if a.discover:
        live.watch_topic(a.discover, top=a.top, every_minutes=a.every, platform_urls=a.extra or [],
                         max_streams=a.max_streams, language=a.lang, model=a.model, seg_seconds=a.segment,
                         llm=a.llm, min_score=a.min_score, per_segment=a.per_segment, max_hours=a.max_hours,
                         out_root=a.out, brief_path=a.brief, detect_model=a.detect_model, min_seconds=a.min,
                         max_seconds=a.max, drive=not a.no_drive)
        return
    if a.live or a.from_segments:
        live.watch_live(a.source, seg_seconds=a.segment, per_segment=a.per_segment, detect_model=a.detect_model,
                        min_score=a.min_score if a.min_score is not None else 55, max_hours=a.max_hours,
                        from_dir=a.from_segments, **common)
    elif a.watch:
        live.watch_channel(a.source, every_minutes=a.every, backfill=a.backfill, n=a.n, workers=a.workers,
                           chat=not a.no_chat, **common)
    else:
        if not a.source:
            raise SystemExit("give a URL or video file")
        clip.run(a.source, n=a.n, workers=a.workers, section=a.section, chat=not a.no_chat,
                 plan_only=a.plan, job=a.job, **common)


def cmd_drive(a):
    from . import drive
    if a.action == "init":
        print(f"ready: {drive.init()}")
    elif a.action == "status":
        print(drive.status())
    elif a.action == "posted":
        drive.mark_posted(a.name)
    elif a.action == "push":
        import json as _json
        from . import clip as C
        job = Path(a.name)
        made, held = [], []
        for d in sorted((job / "clips").glob("*/")):
            if (d / "clip.json").exists() and (d / "clip.mp4").exists():
                rec = _json.loads((d / "clip.json").read_text())
                (held if rec.get("problems") else made).append((d, rec))
        meta = {**(made or held)[0][1]["source"]} if (made or held) else {}
        drive.publish(job, meta, made, held)


def cmd_canva(a):
    from . import canva
    if a.login:
        return canva.login()
    if not a.urls:
        raise SystemExit("give a file of Canva links, or --login")
    failed = canva.run(a.urls, a.output, a.format, a.templates, a.headless, a.timeout, sync=a.sync)
    if failed:
        raise SystemExit(1)


def cmd_reverse(a):
    from . import rea
    try:
        rea.reverse(a.target, a.output, a.observe_ms, a.headless, a.transcribe)
    except rea.ReaError as e:
        raise SystemExit(f"reverse failed: {e}")


def cmd_rea(a):
    import json as _json
    from . import rea
    try:
        if a.action == "setup":
            rea.setup(force=a.force)
        elif a.action == "doctor":
            raise SystemExit(rea.doctor())
        elif a.action == "mcp-config":
            print(_json.dumps({"mcpServers": {"rea": rea.mcp_config()}}, indent=2))
        else:
            raise SystemExit(rea.passthrough(a.args))
    except rea.ReaError as e:
        raise SystemExit(f"rea: {e}")


def cmd_sources(a):
    from .sources import catalog, key, license_mode
    if a.action == "table":
        print(catalog.table())
        return
    print(f"licence mode: {license_mode()} (CONTENTKIT_LICENSE_MODE=testing|strict; testing records licences "
          f"but refuses nothing)")
    for c in catalog.C:
        if a.action == "status" and c["status"] not in ("built", "key"):
            continue
        ready = "ready" if c["status"] == "built" or (c["status"] == "key" and key(c["env"])) else \
            f"needs {c['env']}" if c["status"] == "key" else c["status"]
        print(f"{c['id']:<22} {c['kind']:<14} {ready:<28} client: {c['client']:<7} {c['license'][:40]}")


def cmd_find(a):
    from . import sources
    try:
        hits = sources.find(a.kind, a.query, n=a.n, use=a.use, source=a.source)
    except sources.SourceError as e:
        raise SystemExit(str(e))
    if not hits:
        raise SystemExit(f"no {a.kind} results for '{a.query}' that --use {a.use} allows")
    for k, h in enumerate(hits):
        if h.trademark:
            print(f"{k:>2}  {h.source:<10} trademark  {h.title[:50]}  ({h.extra['license_text']})\n    {h.url}")
            continue
        print(f"{k:>2}  {h.source:<10} {h.license:<10} {h.width}x{h.height} {h.duration:>5.1f}s  {h.title[:50]}"
              f"\n    {h.page or h.url}")
    for k in a.get or []:
        try:
            p = sources.get(hits[k], a.output, nominative=a.nominative)
        except sources.SourceError as e:
            raise SystemExit(str(e))
        print(f"saved {p}" + (f"\n  credit: {hits[k].credit()}" if hits[k].needs_credit else ""))


def cmd_icon(a):
    from .sources import icons
    if a.name == "search" or a.source == "pureadmin":
        query = a.query if a.name == "search" else a.name
        if not query:
            raise SystemExit("contentkit icon search <words> [--source iconify|pureadmin]")
        if a.source == "pureadmin":
            return _icon_pureadmin(a, query)
        for name, lic in icons.search(query, a.n):
            print(f"{name:<40} {lic}")
        return
    if ":" not in a.name:
        for name, lic in icons.search(a.name, a.n):
            print(f"{name:<40} {lic}")
        return
    out = a.output or f"{a.name.replace(':', '-')}.png"
    icons.png(a.name, a.size, a.color).save(out)
    print(out)


def cmd_meme(a):
    from .sources import providers, get
    if a.action == "templates":
        for t in providers.memegen_templates(a.args[0] if a.args else "", 60):
            print(f"{t.extra['id']:<18} {t.extra['lines']} lines  {t.title}")
        return
    if len(a.args) < 2:
        raise SystemExit('contentkit meme make <template> "top line" ["bottom line" ...] -o meme.png')
    path = get(providers.memegen_render(a.args[0], a.args[1:]), a.output and str(Path(a.output).parent))
    if a.output:
        Path(path).replace(a.output)
        path = a.output
    print(f"{path}\n(meme template: for our own posts and commentary only, not client ads)")


def cmd_palette(a):
    from . import designkit as D
    base = a.color
    if Path(base).is_file():
        cols = D.from_image(base, a.n)
        print("from image: " + "  ".join(cols))
        base = cols[0]
    print(f"{a.harmony}: " + "  ".join(D.harmony(base, a.harmony)))
    print("scale: " + "  ".join(f"{k}:{v}" for k, v in D.scale(base).items()))
    print(f"text on {base}: {D.best_text(base)}  (APCA Lc {D.apca(D.best_text(base), base):.0f})")


def _icon_pureadmin(a, query):
    from .sources import pureadmin
    from .sources.base import fetch
    hits = pureadmin.search(query, a.n)
    for k, h in enumerate(hits):
        att = f"  [{h.extra['attribution']}]" if h.extra.get("attribution") else ""
        print(f"{k:>2}  {h.extra['icon_set']:<12} {h.extra['style'] or '':<10} {h.license:<10} {h.extra['name']}{att}")
    for k in a.get or []:
        h = hits[k]
        if a.output and a.output.endswith(".png"):
            pureadmin.png(h, a.size, a.color).save(a.output)
            print(a.output)
        else:
            print(f"saved {fetch(h, a.output)}")


def cmd_font(a):
    from .sources import fonts
    if a.family == "search":
        try:
            rows = fonts.search(" ".join(a.query), a.subset, a.variable, a.category, a.weight, a.n)
        except fonts.SourceError as e:
            raise SystemExit(str(e))
        if a.json:
            print(json.dumps(rows, indent=2))
            return
        for r in rows:
            print(f"{r['family']:<28} {r['id']:<26} {'variable' if r['variable'] else 'static':<9} "
                  f"{r['license']:<8} w {','.join(map(str, r['weights']))}  [{', '.join(r['subsets'])}]")
        return
    if a.family == "pairings":
        for p in fonts.pairings():
            print(f"{p['devanagari']:<24} + {p['latin']:<16} {p['role']}")
        return
    print(fonts.get(a.family, a.weight or 400, "italic" if a.italic else "normal", a.subset))


def cmd_ui(a):
    from .sources import zenora
    try:
        if a.action == "list":
            for c in zenora.components(a.category):
                print(f"{c['slug']:<26} {c['category']:<12} {c['name']}  -  {c['description'][:70]}")
            return
        if not a.slug:
            raise SystemExit("contentkit ui get <slug> -o <dir>")
        folder = zenora.get(a.slug, a.output or "zenora-ui")
    except zenora.SourceError as e:
        raise SystemExit(str(e))
    print(f"{folder}\n({zenora.NOTICE})")
def cmd_remake(a):
    from . import viggle
    prompt = Path(a.prompt_file).read_text().strip() if a.prompt_file else a.prompt
    out = a.output or str(Path("out") / f"{Path(a.video).stem}-remake.mp4")
    if a.estimate:
        secs, credits = viggle.estimate(a.video, a.mode)
        print(f"{secs:.2f} s in {a.mode} mode: ~{credits} credits (${credits / 100:.2f})")
        return
    try:
        viggle.remake(a.video, a.character, out, prompt, a.mode, a.watermark, a.resume)
    except viggle.ViggleError as e:
        raise SystemExit(f"remake failed: {e}")


def main(argv=None):
    p = argparse.ArgumentParser(prog="contentkit", description="Open-source content studio: posters, print, video, audio")
    sub = p.add_subparsers(dest="cmd", required=True)

    def cmd(name, fn, help):
        s = sub.add_parser(name, help=help, description=help)
        s.set_defaults(fn=fn)
        return s

    s = cmd("poster", cmd_poster, "render a poster/carousel from a layout recipe")
    s.add_argument("recipe")
    s.add_argument("-o", "--output")
    s.add_argument("--format", help="override: square, portrait, reel, landscape, thumbnail, og")
    s.add_argument("--layout", help="override the recipe's layout")

    s = cmd("post", cmd_post, "render a post (layout recipes, or the classic single-card engine)")
    s.add_argument("recipe")
    s.add_argument("-o", "--output")

    s = cmd("print", cmd_print, "print-ready PDF + CMYK TIFF + proof with bleed and crop marks")
    s.add_argument("recipe")
    s.add_argument("-o", "--output", help="base name (no extension)")
    s.add_argument("--size", default="a3", help="a5 a4 a3 a2 a1 letter tabloid 18x24 24x36")
    s.add_argument("--dpi", type=int, default=300)
    s.add_argument("--orientation", default="portrait", choices=["portrait", "landscape"])
    s.add_argument("--icc", default="fogra39", help="fogra39 | fogra47 | gracol | swop | path to .icc")
    s.add_argument("--no-marks", action="store_true")

    s = cmd("video", cmd_video, "render a video (or every format in `deliver:`)")
    s.add_argument("recipe")
    s.add_argument("-o", "--output")
    s.add_argument("--only", help="comma-separated formats to render from `deliver:`")
    s.add_argument("--keep", metavar="DIR", help="keep intermediates in DIR")
    s.add_argument("--no-cache", action="store_true", help="render every scene again (default: reuse unchanged "
                   "scenes from ~/.contentkit/cache/scenes; recipe `cache: false` does the same)")

    s = cmd("recipe", cmd_recipe, "a video recipe in 20-40 lines (scene ids, times, text, media, voice, music, cues): "
            "read this instead of the recipe")
    s.add_argument("recipe")
    s.add_argument("--brief", action="store_true", help="the compact summary (the default and only view for now)")
    s.add_argument("--schema", action="store_true", help="also print the edit-op schema (for an LLM prompt)")

    s = cmd("edit", cmd_edit, "small validated edits to a video recipe by scene id (never rewrite a recipe): "
            "ids | set <id> k=v.. | text <id> \"..\" | move <id> --to N | swap-media <id> <path> | drop <id> | "
            "insert --after <id> k=v.. | sfx add|remove|clear <id> [name] | music k=v..|off | voice k=v.. | "
            "voice-line <n> \"..\"")
    s.add_argument("recipe")
    s.add_argument("--ops", metavar="OPS.json", help='a list of ops (or {"ops": [...]}), applied atomically; - for stdin')
    s.add_argument("--dry-run", action="store_true", help="check and report, do not write")
    s.add_argument("op", nargs="?", help="the operation (see contentkit/recipe_edit.py)")
    s.add_argument("args", nargs=argparse.REMAINDER)

    s = cmd("cut", cmd_cut, "jump-cut a talking-head recording: remove pauses, optional punch-in")
    s.add_argument("input")
    s.add_argument("-o", "--output")
    s.add_argument("--threshold", type=float, default=-32, help="silence level in dB (default -32)")
    s.add_argument("--min-silence", type=float, default=0.45, help="shortest pause to remove (s)")
    s.add_argument("--pad", type=float, default=0.12, help="audio kept either side of each cut (s)")
    s.add_argument("--punch", type=float, default=1.0, help="zoom on alternate cuts, e.g. 1.1")

    s = cmd("textcut", cmd_textcut, "edit a video by editing its transcript; --fillers drops um/uh")
    s.add_argument("input")
    s.add_argument("--apply", action="store_true", help="cut the video to the words left in <name>.transcript.txt")
    s.add_argument("--fillers", action="store_true", help="also drop um / uh / erm ... (works without editing)")
    s.add_argument("-o", "--output")
    s.add_argument("--model", default="small", help="whisper model (default small)")
    s.add_argument("--language", help="e.g. en, hi (default: detect)")
    s.add_argument("--pad", type=float, default=0.08, help="audio kept either side of each cut (s)")
    s.add_argument("--max-gap", type=float, default=0.6, help="close up pauses longer than this between kept words (s)")
    s.add_argument("--punch", type=float, default=1.0, help="zoom on alternate cuts, e.g. 1.1")
    s.add_argument("--srt", action="store_true", help="also write the cut's subtitles")

    s = cmd("clean", cmd_clean, "voice cleanup: rumble, noise, mud, presence, de-ess, compression")
    s.add_argument("input")
    s.add_argument("-o", "--output")
    s.add_argument("--strength", default="normal", choices=["normal", "light"])
    s.add_argument("--master", action="store_true", help="also write a -14 LUFS master")

    s = cmd("master", cmd_master, "two-pass loudness master (default -14 LUFS / -1 dBTP)")
    s.add_argument("input")
    s.add_argument("-o", "--output")
    s.add_argument("--lufs", type=float, default=-14)
    s.add_argument("--tp", type=float, default=-1.0)

    s = cmd("voice", cmd_voice, "voice takes: `polish` (EQ, gentle compression, -16 LUFS) or `direction` (a directed "
            "script as ElevenLabs v3 text with [excited]/[shouting]/[whispers]/[sighs] tags)")
    s.add_argument("action", choices=["polish", "direction"])
    s.add_argument("input", nargs="?", help="polish: audio file; direction: script .txt")
    s.add_argument("-o", "--output")
    s.add_argument("--tags", action="store_true", help="direction: print the v3 tag cheat sheet")

    s = cmd("enhance", cmd_enhance, "upscale a shot before cropping it to 9:16 (or any format), then sharpen")
    s.add_argument("input", help="video or image")
    s.add_argument("-o", "--output")
    s.add_argument("--for", dest="fmt", default="9:16", help="9:16 | 1:1 | 4:5 | 16:9 or a format name (default 9:16)")
    s.add_argument("--upscale", default="local", choices=["local", "fal", "off"],
                   help="local: realesrgan if installed, else lanczos (default); fal: paid AI upscale; off")
    s.add_argument("--max-usd", type=float, default=1.0, help="fal: refuse above this estimate (default 1)")
    s.add_argument("--start", type=float, default=0.0, help="video: first second to use")
    s.add_argument("--duration", type=float, help="video: seconds to use (default: to the end)")
    s.add_argument("--focus", type=float, nargs=2, default=[0.5, 0.5], metavar=("X", "Y"), help="crop centre 0-1")
    s.add_argument("--sharpen", type=float, default=0.25, help="CAS strength 0-1 (default 0.25)")

    s = cmd("qa", cmd_qa, "delivery QA: 1080x1920, SAR 1:1, -14 LUFS / -1 dBTP, black frames, contact sheet; "
            "--reference adds a side-by-side sheet and cut timing")
    s.add_argument("video")
    s.add_argument("-o", "--output", help="folder for qa.json and sheets (default <video>_qa)")
    s.add_argument("--reference", help="`reference analyze` folder, its analysis.json, or a video")
    s.add_argument("--fix-sar", action="store_true", help="write <video>_sar1.mp4 with square pixels if needed")

    s = cmd("proof", cmd_proof, "client review sheet: timecoded frames of a video, or a board of images")
    s.add_argument("inputs", nargs="+")
    s.add_argument("-o", "--output")
    s.add_argument("--frames", type=int, default=12)
    s.add_argument("--cols", type=int, default=4)
    s.add_argument("--brand")
    s.add_argument("--title", default="Board")

    s = cmd("safezone", cmd_safezone, "overlay platform UI safe zones on an image or video frame")
    s.add_argument("input")
    s.add_argument("-o", "--output")
    s.add_argument("--platform", default="all", help="all | universal | reels | tiktok | shorts | stories")
    s.add_argument("--at", type=float, default=1.0, help="video timestamp (s)")

    s = cmd("looks", cmd_looks, "list colour looks, preview them on a photo, or export one as .cube")
    s.add_argument("--preview", metavar="IMAGE")
    s.add_argument("--export", metavar="LOOK")
    s.add_argument("-o", "--output")

    s = cmd("layouts", cmd_layouts, "list poster layouts")

    s = cmd("brand", cmd_brand, "create a brand kit (brand.yaml) from a preset")
    s.add_argument("action", choices=["init", "presets"])
    s.add_argument("--preset", default="editorial")
    s.add_argument("--name")
    s.add_argument("-o", "--output")

    s = cmd("sfx", cmd_sfx, "sound effects library")
    s.add_argument("action", choices=["init", "list", "add", "play", "import", "get", "freesound", "openverse", "roles",
                                       "lint"],
                   help="get <pack>: a known CC0 pack · import <zip|folder> --name PACK · freesound <query> --name ROLE"
                        " · openverse [<query> --name ROLE]: CC0 sounds without a key (no query: fill every role)"
                        " · lint <recipe>: SFX rule breaks (budget, spacing, repeats, harsh) and the trimmed plan")
    s.add_argument("target", nargs="?")
    s.add_argument("--name")
    s.add_argument("--source")
    s.add_argument("--license")
    s.add_argument("--force", action="store_true")

    s = cmd("tts", cmd_tts, "text to speech (Nepali + English neural voices: --voice maya / aarav)")
    s.add_argument("text", nargs="?", help="text to say, or @file.txt")
    s.add_argument("-o", "--output", default="voice.wav")
    s.add_argument("--engine", default="auto", choices=["auto", "nepali", "piper", "espeak"])
    s.add_argument("--voice", help="maya (female) / aarav (male) for Nepali + English, or a piper .onnx")
    s.add_argument("--style", default="neutral", help="the script's default emotion: neutral warm happy excited sad "
                   "calm serious story urgent surprised angry worried inspiring; lines can change it with [emotion] tags")
    s.add_argument("--pitch", default="0", help="semitones (-7..7) or very-low / low / mid / high / very-high")
    s.add_argument("--takes", type=int, help="candidates per sentence; the most accurately read wins (default 4)")
    s.add_argument("--speed", type=float, default=1.0)
    s.add_argument("--setup", action="store_true", help="install the Nepali voices (one time, about 3.5 GB)")
    s.add_argument("--demo", metavar="DIR", help="render an audition set of both voices, all styles and pitches")
    s.add_argument("--enroll", metavar="NAME", help="make a voice from real recordings of one consenting speaker")
    s.add_argument("--recording", action="append", help="with --enroll: a recording (repeat for more), 20-60 s in all")
    s.add_argument("--gender", default="voice", help="with --enroll: female / male")
    s.add_argument("--bank", nargs="+", metavar="VOICE", help="build the emotion reference banks (maya aarav)")
    s.add_argument("--only", help="with --bank: only these emotions (comma-separated)")
    s.add_argument("--force", action="store_true", help="with --bank: rebuild finished emotions too")
    s.add_argument("--check", metavar="TEXT", help="show how a directed script will be spoken (or @file.txt), "
                   "with warnings")

    s = cmd("captions", cmd_captions, "burn styled word-by-word captions onto a video (+ optional SRT)")
    s.add_argument("input")
    s.add_argument("-o", "--output")
    s.add_argument("--text", help="script (skips transcription)")
    s.add_argument("--style", default="pop", choices=["pop", "clean", "boxed", "serif"])
    s.add_argument("--model", default="small")
    s.add_argument("--accent", default="#ffd400")
    s.add_argument("--words", type=int)
    s.add_argument("--srt", action="store_true", help="also write an .srt next to the input")

    s = cmd("study", cmd_study, "YouTube tutorial / playlist / course videos -> study-guide PDF that teaches like the tutor")
    s.add_argument("sources", nargs="+", help="video URL, playlist URL, video file or folder of course videos (in order)")
    s.add_argument("-o", "--output", help="folder (default out/study/<course>)")
    s.add_argument("--lang", help="language of the notes, e.g. English, Nepali, Hindi, Hinglish (default: the tutor's)")
    s.add_argument("--depth", default="full", choices=["full", "concise"],
                   help="full: complete written lessons (default); concise: revision notes")
    s.add_argument("--only", help="lessons to do, 1-based: 3 | 2-6 | 1,4,9-12")
    s.add_argument("--title", help="course title for the cover (default: playlist / video title)")
    s.add_argument("--no-frames", action="store_true", help="transcript only: skip screenshots (no video download)")
    s.add_argument("--whisper", action="store_true", help="transcribe with whisper even when the video has captions")
    s.add_argument("--whisper-model", default="small", help="faster-whisper model (default small)")
    s.add_argument("--questions", type=int, default=8, help="practice questions per lesson (default 8)")
    s.add_argument("--part-minutes", type=int, default=12, help="minutes of video per notes call (default 12)")
    s.add_argument("--llm", default="auto", choices=["auto", "api", "claude"])
    s.add_argument("--model", help="Claude model (claude CLI default: sonnet, haiku on usage limits)")
    s.add_argument("--workers", type=int, default=3, help="Claude calls in parallel (default 3)")
    s.add_argument("--browser", help="use this browser's YouTube login (chrome, brave, firefox) if YouTube asks")
    s.add_argument("--keep-video", action="store_true", help="keep the downloaded 720p videos")
    s.add_argument("--render-only", action="store_true", help="rebuild the HTML/PDF from cached notes, no Claude calls")
    s.add_argument("--no-pdf", action="store_true", help="write course.html and course.md only")

    s = cmd("clip", cmd_clip, "long video / VOD / live stream -> ranked 9:16 clips with captions, pushed to Google Drive")
    s.add_argument("source", nargs="?", help="URL (YouTube, Twitch, Kick, FB, ...) or a video file; a channel URL with --watch")
    s.add_argument("-n", type=int, default=8, help="clips to make (default 8)")
    s.add_argument("--min", type=float, help="shortest clip in seconds (default 20)")
    s.add_argument("--max", type=float, help="longest clip in seconds (default 59)")
    s.add_argument("--brief", help="campaign brief YAML: length, credit, hashtags, #ad, banned words (see docs)")
    s.add_argument("--credit", help="credit line burned on screen and put in captions, e.g. @streamer")
    s.add_argument("--ad", action="store_true", help="paid campaign: #ad first in captions + on-screen Ad label")
    s.add_argument("--min-score", type=float, help="drop clips scoring below this (0-100)")
    s.add_argument("--lang", default="auto", help="auto | hi | en | any whisper language code")
    s.add_argument("--script", default="auto", choices=["auto", "roman", "native"],
                   help="Hindi captions: roman = Hinglish (default for hi), native = Devanagari")
    s.add_argument("--model", default="auto", help="whisper model: auto (small for English, large-v3-turbo for Hindi), small, medium, large-v3-turbo")
    s.add_argument("--llm", default="auto", choices=["auto", "claude", "api", "none"],
                   help="who ranks moments: claude CLI, Anthropic API, or signals only")
    s.add_argument("--llm-model", help="model for the ranking calls (e.g. sonnet, opus, claude-opus-5-5)")
    s.add_argument("--workers", type=int, default=3, help="parallel Claude ranking calls (default 3)")
    s.add_argument("--layout", default=None, choices=["auto", "track", "stack", "fit", "zoom", "center"],
                   help="9:16 framing: auto picks per clip from the faces")
    s.add_argument("--style", default=None, choices=["pop", "clean", "boxed", "serif", "punch"],
                   help="caption look (default: the brief's caption_style, else pop)")
    s.add_argument("--title-seconds", type=float, help="show the hook title only for the first N seconds (default: whole clip)")
    s.add_argument("--section", help="only this part of a long VOD, seconds, e.g. 3600-5400")
    s.add_argument("--browser", help="use this browser's login for members-only / age-gated videos")
    s.add_argument("--no-chat", action="store_true", help="don't download chat replay")
    s.add_argument("--no-drive", action="store_true", help="keep clips local, don't upload")
    s.add_argument("--plan", action="store_true", help="rank and list the moments, don't render")
    s.add_argument("--job", help="job folder name (default from the video id)")
    s.add_argument("--out", default="content/clips", help="where jobs go (default content/clips)")
    s.add_argument("--live", action="store_true", help="the URL is live: record and clip in real time until it ends")
    s.add_argument("--segment", type=int, default=180, help="live: seconds per processing segment (default 180)")
    s.add_argument("--per-segment", type=int, default=2, help="live: most clips per segment (default 2)")
    s.add_argument("--max-hours", type=float, default=12, help="live: stop recording after this long")
    s.add_argument("--from-segments", metavar="DIR", help="live: re-process an existing segments folder")
    s.add_argument("--detect-model", default="base", help="live: fast whisper model used only to find moments (default base)")
    s.add_argument("--discover", metavar="TOPIC", help='clip the most-watched live streams about TOPIC at once, e.g. "gta 6"')
    s.add_argument("--top", type=int, default=3, help="discover: streams to clip at the same time (default 3)")
    s.add_argument("--extra", nargs="*", help="discover: more live URLs to include first (e.g. TikTok lives)")
    s.add_argument("--latest", metavar="TOPIC", help='collect the newest uploaded clips about TOPIC into Drive (reference), every --every min')
    s.add_argument("--min-views", type=int, default=1000, help="latest: save uploads past this many views (default 1000)")
    s.add_argument("--min-per-hour", type=int, default=100, help="latest: ...or rising this many views per hour (default 100)")
    s.add_argument("--spikes", action="store_true",
                   help="discover: fast mode for many streams: clip only what chat/audio react to, judged by Claude")
    s.add_argument("--quality", default="720p", choices=["720p", "1080p"], help="spikes: recording quality (720p saves disk)")
    s.add_argument("--buffer", type=float, default=8, help="spikes: minutes of each stream kept on disk (default 8)")
    s.add_argument("--max-streams", type=int, help="discover: stop after this many streams in total")
    s.add_argument("--watch", action="store_true", help="the URL is a channel: clip each new VOD, and live streams")
    s.add_argument("--every", type=float, default=15, help="watch: minutes between checks (default 15)")
    s.add_argument("--backfill", type=int, default=1, help="watch: how many existing videos to clip on first run")

    s = cmd("drive", cmd_drive, "the Google Drive clip library: init, status, posted <clip>, push <job dir>")
    s.add_argument("action", choices=["init", "status", "posted", "push"])
    s.add_argument("name", nargs="?", help="posted: clip name/title words; push: job folder")

    s = cmd("fetch", cmd_fetch, "download a song, clip or 360cities panorama by URL or search (+ source record and index)")
    s.add_argument("url", nargs="?")
    s.add_argument("--search", metavar="QUERY", help="take the top YouTube result for QUERY")
    s.add_argument("--list", nargs="?", const="", metavar="FILTER", help="list downloads (optionally filtered)")
    s.add_argument("--audio", action="store_true", help="audio only, mp3")
    s.add_argument("--browser", help="use this browser's login (chrome, brave, firefox, edge) for IG/FB")
    s.add_argument("--cookies", help="cookies.txt exported from a logged-in browser")
    s.add_argument("--section", help="seconds, e.g. 12-20")
    s.add_argument("--doctor", action="store_true", help="show which yt-dlp is used and how fresh it is")
    s.add_argument("--update", action="store_true", help="update the private yt-dlp to the nightly build now")
    s.add_argument("--pano-width", type=int, metavar="PX", help="360cities: cap the equirectangular width (default: full detail)")
    s.add_argument("--faces", action="store_true", help="360cities: also save the six cube faces")
    s.add_argument("--license")
    s.add_argument("--out")

    s = cmd("places", cmd_places, "Google Maps places (hotels, restaurants, cafes, sights) per city as CSV")
    s.add_argument("action", choices=["scrape", "list", "doctor", "update"])
    s.add_argument("cities", nargs="*", help="kathmandu/ktm lalitpur bhaktapur chitwan pokhara, or all")
    s.add_argument("--what", help='comma-separated searches (default "hotels,restaurants,cafes,tourist attractions,bars")')
    s.add_argument("--depth", type=int, default=10, help="how far to scroll each search (default 10, ~100+ places)")
    s.add_argument("--email", action="store_true", help="also visit websites for email addresses (slower)")
    s.add_argument("--lang", default="en")
    s.add_argument("-c", "--concurrency", type=int)
    s.add_argument("--fresh", action="store_true", help="start over instead of adding to earlier results")
    s.add_argument("--keep-all", action="store_true", help="keep places outside the city radius")
    s.add_argument("--find", metavar="WORD", help="list: only places matching WORD")
    s.add_argument("--top", type=int, default=10, help="list: how many per city")
    s.add_argument("--out", help="folder (default ~/.contentkit/places)")

    s = cmd("campaigns", cmd_campaigns, "latest paid clipping campaigns (rates, budgets, platforms) as CSV + brief")
    s.add_argument("--topic", help='only campaigns matching these words, e.g. "gta 6", kai, streamer')
    s.add_argument("--min-rate", type=float, help="only $X+/1K campaigns (pools always kept)")
    s.add_argument("--details", action="store_true", help="also read each campaign page: per-platform rates, caps, status")
    s.add_argument("--max-details", type=int, default=60, help="details: at most this many pages (default 60)")
    s.add_argument("--drive", action="store_true", help="copy LATEST.md + campaigns.csv to Drive/Clipping Campaigns")
    s.add_argument("--sources", action="store_true", help="list the sources and why each is or isn't read automatically")
    s.add_argument("--out", help="folder (default content/campaigns)")

    s = cmd("whop", cmd_whop, "Whop clipping bounties via the developer API: rules -> clips -> upload folder")
    s.add_argument("action", choices=["list", "show", "make"])
    s.add_argument("bounty", nargs="?", help="bounty id (from `contentkit whop list`)")
    s.add_argument("--file", help="read the bounty from a saved API JSON instead of the API")
    s.add_argument("--video", action="append", help="source video URL or file (repeatable); default: links in the brief")
    s.add_argument("--source-only", action="store_true", help="only use brief links clearly marked as source footage")
    s.add_argument("-n", type=int, default=3, help="clips per source video (default 3)")
    s.add_argument("--section", help="only this part of a long source, seconds, e.g. 600-1800")
    s.add_argument("--model", default="auto", help="whisper model (see contentkit clip)")
    s.add_argument("--llm", default="auto", choices=["auto", "claude", "api", "none"])
    s.add_argument("--layout", default=None, choices=["auto", "track", "stack", "fit", "zoom", "center"],
                   help="default: the brief's layout, else auto")
    s.add_argument("--style", default=None, choices=["pop", "clean", "boxed", "serif", "punch"],
                   help="caption look (default: the brief's caption_style, else pop)")
    s.add_argument("--browser", help="browser login for members-only source videos")
    s.add_argument("--no-drive", action="store_true", help="make: don't copy upload/ to the shared Drive folder")
    s.add_argument("--brief", help="make: hand-tuned clip brief YAML instead of the one read from the bounty text")
    s.add_argument("--all", action="store_true", help="list: include closed/scheduled bounties")
    s.add_argument("--any-goal", action="store_true", help="list: not only clipping bounties")
    s.add_argument("--json", action="store_true", help="list: raw JSON")
    s.add_argument("--out", default="content/whop", help="campaign folders (default content/whop)")

    s = cmd("analyze", cmd_analyze, "critique an edit: hook, pacing, dead air, loudness, defects, score")
    s.add_argument("video")
    s.add_argument("--kind", default="meme", choices=["meme", "remix", "commentary", "brand"])
    s.add_argument("--json", metavar="FILE", help="also write the report as JSON")

    s = cmd("reference", cmd_reference, "copy an edit's structure: analyze a reference video, then build a recipe")
    s.add_argument("action", choices=["analyze", "recipe"])
    s.add_argument("target", help="URL or file (analyze) / analysis.json (recipe)")
    s.add_argument("-o", "--output")
    s.add_argument("--media", help="recipe: folder with your photos/clips")
    s.add_argument("--use-audio", action="store_true", help="recipe: keep the reference's audio track")
    s.add_argument("--format", default="reel")
    s.add_argument("--transcribe", action="store_true", help="analyze: transcribe speech (faster-whisper)")

    s = cmd("shotlist", cmd_shotlist, "shot list + shoot checklist for a job type")
    s.add_argument("kind", help="hotel birthday food product real-estate wedding event talking-head")
    s.add_argument("-o", "--output", help="write markdown to a file")

    s = cmd("hooks", cmd_hooks, "hook formulas, or `hooks collect URL ...` to save video openings")
    s.add_argument("args", nargs="*", help="category, or: collect URL [URL ...]")
    s.add_argument("--seconds", type=float, default=3.0)
    s.add_argument("--browser")

    s = cmd("beats", cmd_beats, "tempo, first beat and hook (most energetic part) of a song")
    s.add_argument("song")
    s.add_argument("--bpm", type=float, help="skip tempo detection")
    s.add_argument("--window", type=float, default=20, help="hook length in seconds")

    s = cmd("config", cmd_config, "show or set a setting, e.g. `config ocr_langs eng+nep`")
    s.add_argument("key", nargs="?")
    s.add_argument("value", nargs="?")

    s = cmd("private", cmd_private, "private mode: content stays on this machine")
    s.add_argument("state", choices=["on", "off", "status"])

    s = cmd("skill", cmd_skill, "install the Claude Code skills (contentkit + social-post) into a project or globally")
    s.add_argument("action", choices=["install", "show"])
    s.add_argument("target", nargs="?", default="global", help="project folder, or 'global' (~/.claude)")
    s.add_argument("--only", choices=["all", "contentkit", "social-post"], default="all",
                   help="install just one skill (show: which SKILL.md to print)")

    from .learn import cli as learn_cli
    s = cmd("learn", lambda a: learn_cli.main(a), "learn from a reference library: ingest, measure, train, score, brief")
    learn_cli.add_args(s)

    s = cmd("template", cmd_template, "start a job from a template (birthday-remix, hotel-remix)")
    s.add_argument("action", choices=["list", "new"])
    s.add_argument("name", nargs="?")
    s.add_argument("dest", nargs="?")

    s = cmd("sources", cmd_sources, "free media/asset sources: what is ready, what needs a key, licences")
    s.add_argument("action", nargs="?", default="list", choices=["list", "status", "table"])

    s = cmd("find", cmd_find, "search free images, video, audio, art, memes, GIFs (licence-checked)")
    s.add_argument("kind", choices=["image", "video", "audio", "sfx", "art", "space", "meme", "gif", "logo", "icon"])
    s.add_argument("query")
    s.add_argument("-n", type=int, default=10)
    s.add_argument("--use", default="client", choices=["client", "meme", "personal"])
    s.add_argument("--source", help="one provider, e.g. openverse, wikimedia, pexels")
    s.add_argument("--get", type=int, nargs="*", help="download these result numbers")
    s.add_argument("-o", "--output", help="folder for --get (default ~/.contentkit/sources)")
    s.add_argument("--nominative", action="store_true",
                   help="logos: the piece genuinely refers to that company (needed in strict licence mode; recorded)")

    s = cmd("icon", cmd_icon, "search icons (Iconify, or --source pureadmin), or render one ('mdi:truck-fast') to PNG")
    s.add_argument("name", help="an icon name like mdi:truck-fast, search words, or 'search'")
    s.add_argument("query", nargs="?", help="with 'search': the words to look for")
    s.add_argument("--source", default="iconify", choices=["iconify", "pureadmin"])
    s.add_argument("--get", type=int, nargs="*", help="pureadmin: download these result numbers (SVG, or PNG with -o x.png)")
    s.add_argument("-o", "--output")
    s.add_argument("--size", type=int, default=512)
    s.add_argument("--color", default="#ffffff")
    s.add_argument("-n", type=int, default=20)

    s = cmd("meme", cmd_meme, "meme templates (memegen.link) and finished meme pictures")
    s.add_argument("action", choices=["templates", "make"])
    s.add_argument("args", nargs="*")
    s.add_argument("-o", "--output")

    s = cmd("palette", cmd_palette, "OKLCH palette, tint scale and readable text colour from a colour or a photo")
    s.add_argument("color", help="#hex or an image file")
    s.add_argument("--harmony", default="analogous", choices=["complementary", "analogous", "triadic", "split",
                                                               "tetradic", "monochrome"])
    s.add_argument("-n", type=int, default=5)

    s = cmd("font", cmd_font, "download any open font by name, or `font search` / `font pairings` (Fontsource)")
    s.add_argument("family", help="a family name, 'search' or 'pairings'")
    s.add_argument("query", nargs="*", help="with 'search': words in the family name (optional)")
    s.add_argument("--weight", type=int, help="download: weight (default 400); search: families that have it")
    s.add_argument("--italic", action="store_true")
    s.add_argument("--subset", help="latin (default), latin-ext, devanagari ...")
    s.add_argument("--variable", action="store_true", help="search: variable fonts only")
    s.add_argument("--category", choices=["sans-serif", "serif", "display", "handwriting", "monospace"])
    s.add_argument("-n", type=int, default=20)
    s.add_argument("--json", action="store_true")

    s = cmd("ui", cmd_ui, "Zenora UI React components: list, or save one's code (licence unknown: recorded)")
    s.add_argument("action", choices=["list", "get"])
    s.add_argument("slug", nargs="?")
    s.add_argument("--category")
    s.add_argument("-o", "--output", help="folder for get (default ./zenora-ui)")

    s = cmd("remake", cmd_remake, "Viggle Remake: replace the people in a video with character images")
    s.add_argument("video", help="driving video (5-16 s, or up to 60 s with --mode agent)")
    s.add_argument("-c", "--character", action="append", required=True,
                   help="character image; repeat for several (order matches <Character1>, <Character2>...)")
    s.add_argument("-p", "--prompt", help="which person each image replaces, e.g. '<Character1> the man in the tan suit'")
    s.add_argument("--prompt-file", help="read the prompt from a file")
    s.add_argument("--mode", default="planner", choices=["normal", "planner", "agent"],
                   help="normal 1, planner 5, agent 10 credits per second (default planner)")
    s.add_argument("--watermark", action="store_true")
    s.add_argument("--resume", metavar="ANIM_ID", help="pick up a job already submitted")
    s.add_argument("--estimate", action="store_true", help="print the cost and exit")
    s.add_argument("-o", "--output")

    s = cmd("canva", cmd_canva, "bulk-download Canva designs from a file of links (one per line)")
    s.add_argument("urls", nargs="?", help="text file of Canva links")
    s.add_argument("--login", action="store_true", help="open Chrome to log in to Canva once")
    s.add_argument("-o", "--output", default="out/canva", help="download folder (default out/canva)")
    s.add_argument("--format", default="auto", choices=["auto", "png", "jpg", "pdf", "mp4", "gif"],
                   help="auto: MP4 when Canva suggests video, else PNG")
    s.add_argument("--templates", action="store_true",
                   help="for template links, add a copy to your account and download it")
    s.add_argument("--headless", action="store_true", help="no window (Canva may block this)")
    s.add_argument("--timeout", type=int, default=600, help="seconds to wait for one export (default 600)")
    s.add_argument("--sync", metavar="HOST:DIR", help="also copy downloads there after each design (rsync over ssh)")

    s = cmd("reverse", cmd_reverse,
            "reverse-engineer a video, web page, app, capture or file (REA + contentkit analysers)")
    s.add_argument("target", help="video/web link, .har/.saz, Playwright trace.zip, app folder/.asar, or any file")
    s.add_argument("-o", "--output", help="folder (default research/reverse/<name>)")
    s.add_argument("--observe-ms", type=int, default=4000, help="how long REA watches a web page (default 4000)")
    s.add_argument("--headless", action="store_true", help="web pages: no browser window")
    s.add_argument("--transcribe", action="store_true", help="videos: also transcribe speech")

    s = cmd("rea", cmd_rea, "REA (Reverse Engineer Anything): setup, doctor, mcp-config, or `rea run -- <rea args>`")
    s.add_argument("action", choices=["setup", "doctor", "mcp-config", "run"])
    s.add_argument("args", nargs="*", help="for run: the rea command and its flags (put -- before flags)")
    s.add_argument("--force", action="store_true", help="setup: reinstall Node and REA")

    cmd("formats", lambda a: [print(f"{k:<10} {v['w']}x{v['h']}") for k, v in FORMATS.items()],
        "list output sizes")

    a = p.parse_args(argv)
    a.fn(a)


if __name__ == "__main__":
    main()
