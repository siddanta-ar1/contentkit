"""Text-to-speech, offline.

Engines, best first:
  nepali    - Swar (F5-TTS trained for Nepali): natural Nepali, English and mixed Nepali-English in a female
              (maya) or male (aarav) voice, with emotion styles and pitch control. Runs in its own Python env;
              set it up once with `contentkit tts --setup` (about 3.5 GB). See contentkit/swar_worker.py.
  piper     - natural neural voices, runs on CPU. `pip install piper-tts`, then download a
              voice: `python3 -m piper.download_voices en_US-lessac-medium` and point
              CONTENTKIT_PIPER_MODEL (or `voice:` in the recipe) at the .onnx file.
  espeak-ng - robotic but always available (`sudo apt install espeak-ng`). Good for drafts.

`auto` picks nepali for Devanagari text or a Nepali voice name (maya, aarav, female, male) when it is set up,
else piper, else espeak-ng.
"""
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

HOME = Path.home() / ".contentkit"
TTS_ENV = Path(os.environ.get("CONTENTKIT_TTS_ENV", HOME / "tts-venv"))
SWAR_DIR = Path(os.environ.get("CONTENTKIT_SWAR", HOME / "voices" / "swar"))
WORKER = Path(__file__).with_name("swar_worker.py")
NEPALI_VOICES = {"maya", "aarav", "aarav-plain", "female", "male", "woman", "man", "f", "m"}
STYLES = ("neutral", "warm", "happy", "excited", "sad", "calm", "serious", "story", "urgent", "surprised", "angry",
          "worried", "inspiring")
EMOTION_WORKER = Path(__file__).with_name("swar_emotion.py")
SWAR_REPO = "https://huggingface.co/Aarjan/swar/resolve/main/"
SWAR_FILES = ("podvoices_ema.pt", "swar_v6_ema.pt", "vocab.txt", "kriti_onnx/kriti_ctc.onnx",
              "kriti_onnx/kriti_melfb.npy", "kriti_onnx/kriti_ne_vocab.json")
TTS_PACKAGES = ("f5-tts", "soundfile", "pyworld", "setuptools<81", "onnxruntime", "faster-whisper", "funasr")


def _piper_cmd():
    if shutil.which("piper"):
        return ["piper"]
    try:
        import piper  # noqa: F401
        return [sys.executable, "-m", "piper"]
    except ImportError:
        return None


def _piper_model(voice):
    for candidate in (voice, os.environ.get("CONTENTKIT_PIPER_MODEL")):
        if candidate and str(candidate).endswith(".onnx") and Path(candidate).exists():
            return candidate
    for folder in (Path.cwd(), Path.home() / ".contentkit" / "voices"):
        found = sorted(folder.glob("*.onnx")) if folder.exists() else []
        if found:
            return str(found[0])
    return None


# --- Nepali / English neural voices (Swar) -----------------------------------------------------------------------

def _tts_python():
    p = TTS_ENV / "bin" / "python"
    return p if p.exists() else None


def nepali_ready():
    return bool(_tts_python()) and all((SWAR_DIR / f).exists() for f in SWAR_FILES) and \
        (SWAR_DIR / "presets" / "maya" / "voice.json").exists()


CUSTOM_DIR = Path(os.environ.get("CONTENTKIT_CUSTOM_VOICES", HOME / "voices" / "custom"))


def custom_voices():
    """Voices enrolled from real recordings (contentkit tts --enroll)."""
    return sorted(j.parent.name for j in CUSTOM_DIR.glob("*/voice.json")) if CUSTOM_DIR.exists() else []


def wants_nepali(text, voice):
    v = str(voice or "").lower()
    return bool(re.search(r"[ऀ-ॿ]", text or "")) or v in NEPALI_VOICES or (bool(v) and v in custom_voices())


def synthesize_nepali(jobs, log=print):
    """Run the Swar worker on [{text, out, voice, style, pitch, range, speed, takes}] and return its results.
    One process for all jobs, so the models load once."""
    py = _tts_python()
    if not nepali_ready():
        raise SystemExit("Nepali voices are not set up: run `contentkit tts --setup` once (about 3.5 GB).")
    p = subprocess.Popen([str(py), str(WORKER)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, text=True, env={**os.environ, "CONTENTKIT_SWAR": str(SWAR_DIR),
                                                                  "PYTHONWARNINGS": "ignore", "TOKENIZERS_PARALLELISM": "false"})
    out, err = p.communicate(json.dumps({"jobs": jobs}, ensure_ascii=False))
    results = [json.loads(line[7:]) for line in out.splitlines() if line.startswith("RESULT ")]
    for line in err.splitlines():
        if line.startswith(("  [", "loaded ")):
            log(line.strip())
    if p.returncode or len(results) != len(jobs):
        tail = "\n".join(err.strip().splitlines()[-12:])
        raise SystemExit(f"Nepali voice failed (exit {p.returncode}):\n{tail}")
    for r in results:
        if r.get("error_message"):
            raise SystemExit(r["error_message"])
    return results


def enroll_voice(name, files, gender="voice", texts=None, log=print):
    """Make a Nepali/English voice from real recordings of one consenting speaker (20-60 s). The most realistic
    voices come from here: the presets maya/aarav are themselves model-made."""
    r = synthesize_nepali([{"enroll": name, "files": [str(Path(f).resolve()) for f in files], "gender": gender,
                            **({"texts": texts} if texts else {})}], log=log)[0]
    log(f"voice {r['voice']} ({r['gender']}): {r['pieces']} pieces, {r['speech']} s of speech")
    for pr in r["prompts"]:
        log(f"  prompt ({pr['confidence']:.2f}): {pr['text']}")
    log(r["note"] + f": {CUSTOM_DIR / r['voice'] / 'voice.json'}")
    return r


def build_banks(voices, only=None, force=False, log=print):
    """Build the emotion reference banks (swar_emotion.py) for `voices`: each emotion's reference is chosen by an
    emotion judge from many takes, so lines are spoken from a reference that already sounds like that feeling.
    About an hour per voice on an M1 Pro; resumable (finished emotions are kept unless force)."""
    py = _tts_python()
    if not nepali_ready():
        raise SystemExit("Nepali voices are not set up: run `contentkit tts --setup` once (about 3.5 GB).")
    args = [str(py), str(EMOTION_WORKER), *voices] + ([f"--only={','.join(only)}"] if only else []) + \
        (["--force"] if force else [])
    p = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                         env={**os.environ, "CONTENTKIT_SWAR": str(SWAR_DIR), "PYTHONWARNINGS": "ignore",
                              "TOKENIZERS_PARALLELISM": "false"})
    for line in p.stderr:
        if "/" in line.split(":")[0] and line.split("/")[0] in voices:
            log(line.rstrip())
    out = p.stdout.read()
    if p.wait():
        raise SystemExit(f"bank build failed (exit {p.returncode}); it resumes where it stopped when re-run")
    return [json.loads(line[7:]) for line in out.splitlines() if line.startswith("RESULT ")]


def check_script(text, style="neutral"):
    """Direction warnings for a voice script (contentkit/script_direction.py), plus each segment as it will be said."""
    from .script_direction import check, parse
    return parse(text, style), check(text, style)


def setup_nepali(log=print):
    """Make the TTS env (torch + f5-tts + pyworld + onnxruntime + faster-whisper) and download Swar's weights,
    voices, text front end and Nepali read-back recogniser. Safe to re-run: finished files are kept."""
    import urllib.request
    if not _tts_python():
        uv = shutil.which("uv")
        log(f"creating {TTS_ENV}")
        if uv:
            subprocess.run([uv, "venv", "-q", "--python", "3.11", str(TTS_ENV)], check=True)
            subprocess.run([uv, "pip", "install", "-q", *TTS_PACKAGES], check=True,
                           env={**os.environ, "VIRTUAL_ENV": str(TTS_ENV)})
        else:
            subprocess.run([sys.executable, "-m", "venv", str(TTS_ENV)], check=True)
            subprocess.run([str(TTS_ENV / "bin" / "pip"), "install", "-q", *TTS_PACKAGES], check=True)
    tree = json.load(urllib.request.urlopen("https://huggingface.co/api/models/Aarjan/swar/tree/main?recursive=1"))
    want = [f for f in tree if f.get("type") == "file" and not f["path"].endswith((".md", ".gitattributes"))
            and not f["path"].startswith("app/tools/") and f["path"] != "app/app.py"]
    for f in want:
        dest = SWAR_DIR / f["path"]
        if dest.exists() and dest.stat().st_size == f.get("size"):
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        log(f"downloading {f['path']} ({f.get('size', 0) / 1e6:.0f} MB)")
        subprocess.run(["curl", "-sSL", "--fail", "-o", str(dest), SWAR_REPO + f["path"]], check=True)
    log(f"Nepali voices ready: {SWAR_DIR}")


DEMO_LINES = {
    "ne": "नमस्ते! आज हाम्रो पसलमा नयाँ सामान आएको छ, एक पटक आएर हेर्नुहोस् है।",
    "en": "Welcome to our shop. Fresh stock just arrived, so come and have a look today.",
    "mix": "आज हाम्रो cafe मा special offer छ, सबै coffee मा twenty percent discount!",
}
DEMO_STYLE_LINES = {
    "happy": "वाह! आज त साँच्चै रमाइलो दिन भयो, धन्यवाद सबैलाई!",
    "excited": "अब पर्खनु पर्दैन, हाम्रो नयाँ शाखा भोलिदेखि खुल्दैछ!",
    "sad": "उहाँ अब हाम्रो बीचमा हुनुहुन्न, हामी उहाँलाई सधैँ सम्झिरहनेछौँ।",
    "calm": "बिस्तारै सास फेर्नुहोस्, सबै कुरा ठिक हुनेछ।",
    "serious": "सबै ग्राहकलाई जानकारी गराइन्छ कि भोलि पसल बन्द रहनेछ।",
    "story": "धेरै पहिले, हिमालको काखमा एउटा सानो गाउँ थियो।",
    "urgent": "छिटो गर्नुहोस्, यो अफर आज राति बाह्र बजेसम्म मात्र छ!",
    "warm": "तपाईंहरूको माया र साथका लागि हार्दिक धन्यवाद।",
    "surprised": "के? साँच्चै? यति सस्तोमा? मैले त पत्याउनै सकिनँ!",
    "angry": "कति पटक भन्नु पर्छ? यस्तो लापरबाही अब सहिँदैन!",
    "worried": "उसले अझै फोन उठाएको छैन, केही भयो कि जस्तो लाग्दैछ।",
    "inspiring": "सानो सुरुवात नै ठूलो सफलताको पहिलो पाइला हो, आज नै सुरु गरौँ।",
    "neutral": DEMO_LINES["ne"],
}
# one directed script that moves through feelings: the test that a voice can follow an emotional arc
DEMO_ARC = """[story] धेरै पहिले, पोखराको एउटा सानो गल्लीमा, रमेश दाइको चिया पसल थियो।
[worried] तर एक वर्ष, ग्राहक घट्दै गए... पसल बन्द हुने डर थियो।
[sad 0.8 slow] उनी हरेक साँझ खाली कुर्सी हेरेर बस्थे।
[surprised] अनि एक दिन? एउटा सानो भिडियोले सबै कुरा *बदलिदियो*!
[excited] आज उनको पसलमा लाइन लाग्छ, बिहानदेखि बेलुकासम्म!
[inspiring] तपाईंको कथा पनि यस्तै हुन सक्छ। आजै सुरु गर्नुहोस्।"""


def demo_jobs(out_dir, takes=2):
    """An audition set: each voice x every style (a line written for that mood), a pitch ladder, English and mixed."""
    out = Path(out_dir)
    jobs = []
    for v in ("maya", "aarav"):
        for st in STYLES:
            jobs.append({"text": DEMO_STYLE_LINES[st], "out": str(out / f"{v}_style_{st}.wav"), "voice": v,
                         "style": st, "takes": takes})
        for pitch in (-6, -3, 0, 3, 6):
            jobs.append({"text": DEMO_LINES["ne"], "out": str(out / f"{v}_pitch_{pitch:+d}.wav"), "voice": v,
                         "pitch": pitch, "takes": takes})
        for lang in ("en", "mix"):
            jobs.append({"text": DEMO_LINES[lang], "out": str(out / f"{v}_{lang}.wav"), "voice": v, "takes": takes})
        jobs.append({"text": DEMO_ARC, "out": str(out / f"{v}_arc.wav"), "voice": v, "takes": takes})
    return jobs


def demo(out_dir, takes=2, log=print):
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    res = synthesize_nepali(demo_jobs(out, takes), log=log)
    rows = ["file\tvoice\tstyle\tpitch_st\tpitch_hz\tmelody_st\tseconds\terror\ttext"]
    for r in res:
        rows.append("\t".join(str(x) for x in (Path(r["file"]).name, r["voice"], r["style"], r["pitch"], r["pitch_hz"],
                                               r["melody_st"], r["seconds"], r["error"],
                                               " ".join(s["text"] for s in r["sentences"]))))
    (out / "index.tsv").write_text("\n".join(rows) + "\n")
    log(f"{len(res)} clips in {out} (index.tsv: measured pitch, melody spread and read-back error per clip)")
    return res


# --- entry point --------------------------------------------------------------------------------------------------

def synthesize(text, out, engine="auto", voice=None, speed=1.0, style=None, pitch=0, takes=None, log=print):
    out = Path(out)
    if engine == "nepali" or (engine == "auto" and wants_nepali(text, voice) and nepali_ready()):
        r = synthesize_nepali([{"text": text, "out": str(out), "voice": voice or "maya", "style": style or "neutral",
                                "pitch": pitch or 0, "speed": speed, "takes": takes or 4}], log=log)[0]
        return out, f"nepali ({r['voice']}, {r['style']}, pitch {r['pitch']:+.1f} st, error {100 * r['error']:.0f}%)"
    if engine == "auto" and wants_nepali(text, voice):
        log("note: Nepali voices not set up (contentkit tts --setup); falling back")
    piper, model = _piper_cmd(), _piper_model(voice)
    if engine in ("auto", "piper") and piper and model:
        cmd = [*piper, "--model", model, "--output_file", str(out), "--length_scale", str(1 / speed)]
        subprocess.run(cmd, input=text, text=True, check=True, capture_output=True)
        return out, "piper"
    if engine == "piper":
        raise SystemExit("piper requested but not available: pip install piper-tts and download a .onnx voice.")
    if not shutil.which("espeak-ng"):
        raise SystemExit("No TTS engine found. Install piper-tts (recommended) or espeak-ng.")
    ev = voice if voice and str(voice).lower() not in NEPALI_VOICES else ("ne" if wants_nepali(text, None) else "en-us+m3")
    cmd = ["espeak-ng", "-v", ev, "-s", str(round(165 * speed)), "-w", str(out), text]
    subprocess.run(cmd, check=True, capture_output=True)
    return out, "espeak-ng"
