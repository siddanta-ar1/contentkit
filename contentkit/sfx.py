"""Sound effects library.

`build_sfx_pack()` synthesizes a starter pack with ffmpeg: no downloads, no licenses to
track, safe for monetized content. Your own sounds go in the same folder and are
registered in `library.json` with their source and license (see `add_sfx`).

Real recordings sit on top of the synth pack, in roles:
  contentkit sfx get kenney-impact          where to download a known CC0 pack (Kenney) and how to import it
  contentkit sfx import pack.zip --pack my-pack --license CC0 --source URL
  contentkit sfx freesound "whoosh" --role whoosh -n 8   (CC0 only; needs FREESOUND_API_KEY)
Every imported file is peak-normalised to -1 dBFS and filed under a role (whoosh, whip, pop, click,
impact, ding, error, coin, glitch, riser, camera, tick, boom) from its file name. A recipe that asks for
`pop` then gets one of the real pops, a different take on every cue, and falls back to the synth pop
when no recording is installed. `CONTENTKIT_SFX=synth` forces the synth pack.
"""
import json
import os
import re
import shutil
import tempfile
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

from . import ff

LIBRARY = Path.home() / ".contentkit" / "sfx"

# name -> (duration seconds, aevalsrc expression, post-filter chain)
# random(0) gives white noise; filters shape it into whooshes, impacts, etc.
RECIPES = {
    "whoosh": (0.7, "(random(0)*2-1)*sin(PI*t/0.7)^2",
               "bandpass=f=900:w=1400,highpass=f=200,volume=6"),
    "swoosh-up": (0.6, "(random(0)*2-1)*(t/0.6)^2",
                  "highpass=f=600,lowpass=f=6000,volume=5,afade=t=out:st=0.5:d=0.1"),
    "pop": (0.12, "sin(2*PI*(900-5000*t)*t)*exp(-t*40)", "volume=1.2"),
    "click": (0.03, "sin(2*PI*2400*t)*exp(-t*300)", ""),
    "ding": (1.4, "(0.6*sin(2*PI*1318.5*t)+0.3*sin(2*PI*2637*t)+0.1*sin(2*PI*3955*t))*exp(-t*3.5)", ""),
    "notify": (0.5, "0.6*sin(2*PI*if(lt(t,0.15),880,1320)*t)*exp(-mod(t,0.15)*12)",
               "afade=t=out:st=0.35:d=0.15"),
    "boom": (1.6, "(sin(2*PI*(55+80*exp(-t*12))*t)+0.4*(random(0)*2-1)*exp(-t*20))*exp(-t*2.5)",
             "lowpass=f=400,volume=2"),
    "bass-drop": (2.0, "sin(2*PI*(160*exp(-t*1.5)+35)*t)*min(1,t*20)*exp(-t*0.8)",
                  "lowpass=f=300,volume=2"),
    "riser": (2.5, "(0.6*sin(2*PI*(150*t+160*t*t))+0.4*(random(0)*2-1))*(t/2.5)^2",
              "highpass=f=120,volume=1.5"),
    "glitch": (0.5, "(random(0)*2-1)*gt(sin(2*PI*23*t),0)*sgn(sin(2*PI*180*t))",
               "bandpass=f=2000:w=3000,volume=0.8"),
    "buzzer": (0.7, "0.35*sgn(sin(2*PI*110*t))+0.2*sgn(sin(2*PI*116*t))",
               "lowpass=f=1800,afade=t=out:st=0.6:d=0.1"),
    "shutter": (0.25, "(random(0)*2-1)*(exp(-t*60)+0.7*exp(-(t-0.12)*60)*gt(t,0.12))",
                "highpass=f=1500"),
    "tick": (0.05, "sin(2*PI*1600*t)*exp(-t*150)", ""),
    "sparkle": (1.2, "0.4*sin(2*PI*(2000+1500*sin(2*PI*9*t))*t)*exp(-t*2.5)",
                "aecho=0.8:0.6:60|120:0.4|0.25"),
    "heartbeat": (1.0, "sin(2*PI*55*t)*(exp(-t*25)+0.8*exp(-(t-0.28)*25)*gt(t,0.28))",
                  "lowpass=f=200,volume=3"),
    # --- meme / comedy timing ---
    # deep sub hit with a pitch drop and long tail: the "dramatic reveal" boom
    "vine-boom": (1.8, "(sin(2*PI*(38+140*exp(-t*9))*t)+0.5*sin(2*PI*(76+280*exp(-t*9))*t))*exp(-t*1.9)"
                       "+0.25*(random(0)*2-1)*exp(-t*30)", "lowpass=f=900,volume=2.5"),
    # vinyl scratch: noise swept forward then back
    "record-scratch": (0.55, "(random(0)*2-1)*(0.6+0.4*sin(2*PI*14*t))*sin(PI*t/0.55)",
                       "bandpass=f=1800:w=2200,vibrato=f=11:d=1,volume=4"),
    # three-hit brass-ish airhorn
    "airhorn": (1.2, "(0.6*sgn(sin(2*PI*466*t))+0.4*sgn(sin(2*PI*470*t)))*(lt(mod(t,0.4),0.3))*min(1,t*40)",
                "lowpass=f=2600,highpass=f=300,volume=0.5"),
    # dun dun dunnn: three descending stabs, last one held
    "dramatic": (2.2, "(0.6*sin(2*PI*if(lt(t,0.35),196,if(lt(t,0.7),185,147))*t)"
                      "+0.4*sgn(sin(2*PI*if(lt(t,0.35),98,if(lt(t,0.7),92.5,73.5))*t)))"
                      "*if(lt(t,0.7),exp(-mod(t,0.35)*5),exp(-(t-0.7)*1.2))", "lowpass=f=1500,volume=0.8"),
    # cartoon spring
    "boing": (0.7, "sin(2*PI*(220+120*sin(2*PI*18*t)*exp(-t*4))*t)*exp(-t*4)", "volume=1.2"),
    # slide whistle up
    "slide-up": (0.8, "sin(2*PI*(400*t+900*t*t))*min(1,t*20)*min(1,(0.8-t)*10)", "lowpass=f=4000"),
    # slide whistle down (the fail)
    "slide-down": (0.9, "sin(2*PI*(1400*t-700*t*t))*min(1,t*20)*min(1,(0.9-t)*10)", "lowpass=f=4000"),
    # sad trombone wah-wah, four falling notes
    "sad-trombone": (2.4, "(0.6*sgn(sin(2*PI*if(lt(t,0.45),233,if(lt(t,0.9),220,if(lt(t,1.35),207,196)))*t))"
                          "+0.4*sin(2*PI*if(lt(t,0.45),233,if(lt(t,0.9),220,if(lt(t,1.35),207,196)))*t))"
                          "*(1-0.5*gt(t,1.35)*sin(2*PI*6*t))*exp(-max(t-1.35,0)*1.1)",
                     "lowpass=f=1300,volume=0.7"),
    # --- transitions and elements ---
    # short, bright whip-pan swish with a tight attack
    "whip": (0.32, "(random(0)*2-1)*sin(PI*min(t/0.32,1))^3*(1+0.5*sin(2*PI*30*t))",
             "bandpass=f=2400:w=3000,highpass=f=500,volume=7,afade=t=out:st=0.24:d=0.08"),
    # soft airy swish (blur, light leaks, arrows)
    "swish": (0.45, "(random(0)*2-1)*sin(PI*t/0.45)^2", "bandpass=f=3500:w=4000,highpass=f=900,volume=4"),
    # rising whoosh into the cut (zoom punch)
    "zoom-in": (0.4, "(random(0)*2-1)*(t/0.4)^3", "highpass=f=400,lowpass=f=9000,volume=7,afade=t=out:st=0.37:d=0.03"),
    # reverse cymbal-ish swell that stops dead on the cut
    "reverse-whoosh": (0.8, "(random(0)*2-1)*(t/0.8)^4", "highpass=f=1500,volume=8,afade=t=out:st=0.78:d=0.02"),
    # camera flash: click + bright shimmer
    "flash": (0.5, "(random(0)*2-1)*exp(-t*70)+0.35*sin(2*PI*(3000+2000*t)*t)*exp(-t*7)", "highpass=f=1200,volume=1.2"),
    "glitch-short": (0.22, "(random(0)*2-1)*gt(sin(2*PI*41*t),0)*sgn(sin(2*PI*320*t))",
                     "bandpass=f=2600:w=3500,volume=0.9"),
    # punchy hit: sub thump + noise transient (cuts, shakes, text slams)
    "impact": (0.8, "0.9*sin(2*PI*(48+120*exp(-t*28))*t)*exp(-t*6)+0.6*(random(0)*2-1)*exp(-t*45)",
               "lowpass=f=3500,volume=1.6"),
    # projector crackle swelling and fading (film burn, light leak)
    "film-burn": (0.9, "(random(0)*2-1)*gt(random(1),0.985)*0.9+0.15*(random(0)*2-1)*sin(PI*t/0.9)",
                  "highpass=f=700,lowpass=f=7000,volume=2"),
    # party popper: a crack and falling sparkles
    "confetti": (1.3, "(random(0)*2-1)*exp(-t*50)+0.3*sin(2*PI*(4200-1800*t)*t)*gt(sin(2*PI*14*t),0.6)*exp(-t*2)",
                 "highpass=f=600,volume=1.3"),
    "coin": (0.6, "0.5*sin(2*PI*988*t)*lt(t,0.08)+0.5*sin(2*PI*1319*t)*gt(t,0.08)*exp(-(t-0.08)*6)", ""),
    "error": (0.5, "0.5*sgn(sin(2*PI*if(lt(t,0.22),330,247)*t))*lt(mod(t,0.25),0.2)", "lowpass=f=2500,volume=0.6"),
    "bubble": (0.15, "sin(2*PI*(400+3000*t)*t)*exp(-t*30)", "volume=1.3"),
    "typewriter": (0.06, "(random(0)*2-1)*exp(-t*120)+0.4*sin(2*PI*3200*t)*exp(-t*90)", "highpass=f=1500"),
    # tape stop: pitch slides to nothing (freeze frames, "wait what")
    "tape-stop": (0.9, "0.6*sgn(sin(2*PI*(220*t-110*t*t/0.9)))*(1-t/0.9)", "lowpass=f=1800,volume=0.8"),
    # cash register / "cha-ching"
    "cha-ching": (0.9, "0.5*sin(2*PI*2093*t)*exp(-t*6)+0.4*sin(2*PI*2637*t)*exp(-max(t-0.12,0)*6)*gt(t,0.12)"
                       "+0.3*(random(0)*2-1)*exp(-t*40)", "highpass=f=400"),
}


def _manifest():
    path = LIBRARY / "library.json"
    return json.loads(path.read_text()) if path.exists() else {}


def _save_manifest(data):
    (LIBRARY / "library.json").write_text(json.dumps(data, indent=2, sort_keys=True))


def build_sfx_pack(force=False):
    LIBRARY.mkdir(parents=True, exist_ok=True)
    manifest = _manifest()
    for name, (dur, expr, post) in RECIPES.items():
        out = LIBRARY / f"{name}.wav"
        if out.exists() and not force:
            continue
        source = f"aevalsrc='{expr}':s=44100:d={dur}"
        chain = ",".join(f for f in (post, "aformat=sample_rates=44100:channel_layouts=stereo") if f)
        raw = LIBRARY / f".{name}.raw.wav"
        ff.run(["-f", "lavfi", "-i", source, "-af", chain, raw])
        # Peak-normalize to -1 dBFS so every sound starts at a predictable level.
        gain = -1.0 - ff.peak_db(raw)
        ff.run(["-i", raw, "-af", f"volume={gain:.2f}dB", out])
        raw.unlink()
        manifest[name] = {"file": out.name, "source": "contentkit synth", "license": "CC0 (generated)"}
    _save_manifest(manifest)
    return sorted(manifest)


def add_sfx(path, name=None, source="", license=""):
    """Copy your own sound into the library and record where it came from."""
    LIBRARY.mkdir(parents=True, exist_ok=True)
    src = Path(path)
    name = name or src.stem
    dest = LIBRARY / f"{name}{src.suffix}"
    shutil.copy2(src, dest)
    manifest = _manifest()
    manifest[name] = {"file": dest.name, "source": source, "license": license or "UNKNOWN - check before publishing"}
    _save_manifest(manifest)
    return dest


ROLES = {
    "whoosh": ["whoosh", "woosh", "swoosh", "swish", "swing"], "whip": ["whip", "swipe"],
    "pop": ["pop", "plop", "bubble"], "click": ["click", "tap", "switch", "select", "toggle", "button"],
    "impact": ["impact", "hit", "punch", "thud", "slam", "knock"], "ding": ["ding", "bell", "chime", "confirm", "success"],
    "error": ["error", "fail", "wrong", "denied", "negative"], "coin": ["coin", "cash", "money", "chip"],
    "glitch": ["glitch", "digital", "static", "zap"], "riser": ["riser", "rise", "sweep"],
    "camera": ["camera", "shutter", "snap", "photo"], "tick": ["tick", "clock"], "boom": ["boom", "explosion", "sub"],
}
# a role sound can stand in for these names when the recipe asks for them
ALIASES = {"swish": "whoosh", "swoosh-up": "whoosh", "shutter": "camera", "flash": "camera", "glitch-short": "glitch",
           "cha-ching": "coin", "buzzer": "error"}
AUDIO = {".wav", ".ogg", ".mp3", ".flac", ".aiff", ".aif", ".m4a"}


def _role(stem):
    s = stem.lower()
    for role, words in ROLES.items():
        if any(w in s for w in words):
            return role
    return None


def sfx_path(name, variant=None):
    """Resolve a library name ('whoosh') or a file path. A name with real recordings in its role
    returns one of them (take `variant`), so repeated cues don't sound copy-pasted."""
    if Path(name).exists():
        return Path(name)
    man = _manifest()
    if os.environ.get("CONTENTKIT_SFX", "auto") != "synth":
        role = name if name in ROLES else ALIASES.get(name)
        takes = sorted(k for k, v in man.items() if v.get("role") == role and (LIBRARY / v["file"]).exists())
        if role and takes:
            return LIBRARY / man[takes[(variant or 0) % len(takes)]]["file"]
    entry = man.get(name)
    if entry is None and name in RECIPES:
        build_sfx_pack()
        entry = _manifest().get(name)
    if entry is None:
        raise SystemExit(f"Unknown sound '{name}'. Run `contentkit sfx list` to see the library.")
    return LIBRARY / entry["file"]


def list_sfx():
    return _manifest()


def import_pack(source, pack, license, source_url="", log=print):
    """Import every audio file from a folder or .zip as <pack>/<name>, normalised and filed by role."""
    src = Path(source)
    tmp = None
    if src.suffix.lower() == ".zip":
        tmp = tempfile.TemporaryDirectory()
        with zipfile.ZipFile(src) as z:
            z.extractall(tmp.name)
        src = Path(tmp.name)
    dest = LIBRARY / "packs" / pack
    dest.mkdir(parents=True, exist_ok=True)
    man = _manifest()
    n = 0
    for f in sorted(src.rglob("*")):
        if f.suffix.lower() not in AUDIO or f.name.startswith("."):
            continue
        name = f"{pack}/{re.sub(r'[^a-zA-Z0-9_-]+', '-', f.stem).strip('-').lower()}"
        out = dest / f"{name.split('/', 1)[1]}.wav"
        raw = dest / f".{out.stem}.raw.wav"
        ff.run(["-i", f, "-af", "aformat=sample_rates=44100:channel_layouts=stereo", raw])
        gain = -1.0 - ff.peak_db(raw)
        ff.run(["-i", raw, "-af", f"volume={gain:.2f}dB", out])
        raw.unlink()
        man[name] = {"file": str(out.relative_to(LIBRARY)), "source": source_url or str(source), "license": license,
                     "pack": pack, "role": _role(f.stem)}
        n += 1
    _save_manifest(man)
    if tmp:
        tmp.cleanup()
    roles = {}
    for v in man.values():
        if v.get("pack") == pack and v.get("role"):
            roles[v["role"]] = roles.get(v["role"], 0) + 1
    log(f"{pack}: {n} sounds imported ({license}); roles: " + ", ".join(f"{k} {c}" for k, c in sorted(roles.items())))
    return n


# Known packs that are CC0 (public domain): checked again inside the download before import.
KNOWN_PACKS = {
    "kenney-interface": "https://kenney.nl/assets/interface-sounds",
    "kenney-impact": "https://kenney.nl/assets/impact-sounds",
    "kenney-ui": "https://kenney.nl/assets/ui-audio",
    "kenney-digital": "https://kenney.nl/assets/digital-audio",
    "kenney-casino": "https://kenney.nl/assets/casino-audio",
}
UA = {"User-Agent": "contentkit-sfx/1.0"}


def get_pack(name, log=print):
    """Known CC0 packs are downloaded by hand (the sites hand out signed links from an interactive page),
    then imported: this prints where to get the pack and the import line."""
    if name not in KNOWN_PACKS:
        raise SystemExit(f"unknown pack '{name}'. Known CC0 packs: {', '.join(KNOWN_PACKS)}")
    page = KNOWN_PACKS[name]
    log(f"1. open {page} and download the zip (CC0: free, no credit needed)\n"
        f"2. contentkit sfx import ~/Downloads/<the zip> --name {name} --license 'CC0 1.0' --source {page}")
    return 0


ROLE_QUERIES = {"whoosh": "whoosh", "whip": "whip swish", "pop": "pop", "click": "click", "impact": "impact hit",
                "ding": "ding bell", "error": "error buzzer", "coin": "coins", "glitch": "glitch",
                "riser": "riser", "camera": "camera shutter", "tick": "clock tick", "boom": "boom bass"}


ROLE_WORDS = {"whoosh": ("whoosh", "swoosh", "swish", "woosh", "swipe"), "whip": ("whip", "swish", "swoosh", "swipe", "whoosh"),
              "pop": ("pop", "bubble", "pluck"), "click": ("click", "tap", "button"),
              "impact": ("impact", "thud", "slam", "hit"), "ding": ("ding", "bell", "chime", "correct"),
              "error": ("error", "buzzer", "wrong", "fail"), "coin": ("coin", "cash", "ching"),
              "glitch": ("glitch", "vhs", "static", "digital"), "riser": ("riser", "rise", "sweep", "build"),
              "camera": ("shutter", "camera"), "tick": ("tick", "clock"), "boom": ("boom", "sub", "bass", "explosion")}
ROLE_NOT = ("door", "knock", "notification", "punch", "voice", "speech", "music", "song", "loop")


def _fits_role(title, role):
    t = title.lower()
    if re.match(r"^(ll-|lingualibre|[a-z]{2,3}-)?q\d+-|lingua", t.replace(" ", "-")) or "hit me" in t:
        return False   # Lingua Libre pronunciations ("LL-Q1860 (eng)-...-early riser") and song titles
    return any(w in t for w in ROLE_WORDS.get(role, (role,))) and not any(w in t for w in ROLE_NOT)


def get_openverse(query, role=None, n=4, max_seconds=4.0, log=print):
    """CC0 sound effects without any key: Openverse's audio index (Freesound, Jamendo, Wikimedia ...),
    filtered to CC0 and short clips, normalised and filed under a role like the other packs."""
    from .sources import find, get
    role = role or _role(query)
    hits = [a for a in find("sfx", query, n=20, use="client", license="cc0", max_seconds=max_seconds)
            if _fits_role(a.title, role)]   # the title must name the sound: search relevance alone lets odd takes in
    pack = f"openverse-{re.sub(r'[^a-z0-9]+', '-', query.lower()).strip('-')}"
    dest = LIBRARY / "packs" / pack
    dest.mkdir(parents=True, exist_ok=True)
    man = _manifest()
    got = 0
    for a in hits:
        if got >= n:
            break
        try:
            raw = get(a)
        except Exception as e:
            log(f"  skip {a.title}: {e}")
            continue
        out = dest / f"{re.sub(r'[^a-z0-9]+', '-', a.title.lower()).strip('-')[:40] or 'sound'}-{got}.wav"
        tmp = out.with_suffix(".tmp.wav")
        ff.run(["-i", raw, "-t", max_seconds, "-af", "aformat=sample_rates=44100:channel_layouts=stereo", tmp])
        gain = -1.0 - ff.peak_db(tmp)
        ff.run(["-i", tmp, "-af", f"volume={gain:.2f}dB", out])
        tmp.unlink()
        man[f"{pack}/{out.stem}"] = {"file": str(out.relative_to(LIBRARY)), "source": a.page or a.url,
                                     "license": "CC0 1.0", "author": a.author, "pack": pack, "role": role}
        got += 1
    _save_manifest(man)
    log(f"{pack}: {got} CC0 sounds (role {role})")
    return got


def fill_roles(per_role=3, log=print):
    """Real CC0 recordings for every role that only has the synth sound, from Openverse."""
    man = _manifest()
    total = 0
    for role, query in ROLE_QUERIES.items():
        if sum(1 for v in man.values() if v.get("role") == role) >= per_role:
            continue
        try:
            total += get_openverse(query, role, per_role, log=log)
        except Exception as e:
            log(f"  {role}: {e}")
    return total


def get_freesound(query, role=None, n=8, max_seconds=3.0, log=print):
    """Top-rated CC0 sounds for a query from Freesound (HQ previews). Needs FREESOUND_API_KEY."""
    key = os.environ.get("FREESOUND_API_KEY")
    if not key:
        raise SystemExit("set FREESOUND_API_KEY (freesound.org/apiv2/apply) in ~/.contentkit/secrets.env")
    q = urllib.parse.urlencode({"query": query, "filter": f'license:"Creative Commons 0" duration:[0.05 TO {max_seconds}]',
                                "sort": "rating_desc", "page_size": n,
                                "fields": "id,name,username,url,license,previews"})
    req = urllib.request.Request(f"https://freesound.org/apiv2/search/text/?{q}", headers={**UA, "Authorization": f"Token {key}"})
    res = json.loads(urllib.request.urlopen(req, timeout=30).read())
    pack = f"freesound-{re.sub(r'[^a-z0-9]+', '-', query.lower()).strip('-')}"
    dest = LIBRARY / "packs" / pack
    dest.mkdir(parents=True, exist_ok=True)
    man = _manifest()
    got = 0
    for r in res.get("results", []):
        if "publicdomain/zero" not in r.get("license", ""):
            continue
        raw = dest / f".{r['id']}.mp3"
        raw.write_bytes(urllib.request.urlopen(urllib.request.Request(r["previews"]["preview-hq-mp3"], headers=UA),
                                               timeout=60).read())
        out = dest / f"{r['id']}.wav"
        ff.run(["-i", raw, "-af", "aformat=sample_rates=44100:channel_layouts=stereo", out.with_suffix(".tmp.wav")])
        gain = -1.0 - ff.peak_db(out.with_suffix(".tmp.wav"))
        ff.run(["-i", out.with_suffix(".tmp.wav"), "-af", f"volume={gain:.2f}dB", out])
        out.with_suffix(".tmp.wav").unlink()
        raw.unlink()
        man[f"{pack}/{r['id']}"] = {"file": str(out.relative_to(LIBRARY)), "source": r["url"],
                                    "license": "CC0 1.0", "author": r["username"], "pack": pack,
                                    "role": role or _role(r["name"]) or _role(query)}
        got += 1
    _save_manifest(man)
    log(f"{pack}: {got} CC0 sounds")
    return got
