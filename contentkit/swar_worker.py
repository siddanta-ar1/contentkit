"""Nepali + English neural voices (Swar, an F5-TTS model trained for Nepali), with emotion and pitch control.

Runs in its own Python (the TTS env made by `contentkit tts --setup`: torch, f5-tts, pyworld, onnxruntime,
faster-whisper), never in contentkit's own env. contentkit/voice.py starts it as a subprocess:

    <tts python> swar_worker.py < jobs.json      # {"jobs": [{text, out, voice, style, pitch, speed, takes}, ...]}

and reads one JSON result per job from stdout (lines starting with "RESULT ").

How a line is made
  1. Text: Swar's own Nepali front end (number/abbreviation expansion, Nepal pronunciation respellings, held final
     schwa). A sentence with no Devanagari goes to the English checkpoint (swar_v6_ema.pt) in Latin letters, the
     rest to the Nepali one (podvoices_ema.pt); mixed Nepali-English stays on the Nepali model, which reads it.
  2. Voice: a preset speaker (maya = female, aarav = male: 5 studio pieces each). F5 copies the reference clip's
     timbre, pitch and melody, so emotion and pitch are set on the *reference*, not on the output:
       - the piece is chosen for the style (the liveliest piece for happy/excited, the steadiest for sad/serious);
       - its pitch contour is re-drawn with WORLD (mean shifted by N semitones, spread around the mean scaled) while
         its spectral envelope (the formants: who is speaking) is kept, then resynthesised;
       - pace goes through F5's `speed`.
     The output then *speaks* at that pitch and liveliness with the model's own clean vocoder, instead of a
     pitch-shifted copy of finished speech (which sounds processed and chipmunky).
  3. Takes: several seeds x guidance strengths; each Nepali take is read back by Kriti (Nepali CTC recogniser) and
     scored by character error against the text, English takes by Whisper word error. The most accurate take wins;
     ties go to the take whose pitch is closest to the style's target.
  4. Sentences are joined with natural pauses (0.3 s in a paragraph, 0.65 s between paragraphs).

Swar weights: CC BY-SA 4.0 (Naamche Labs, huggingface.co/Aarjan/swar). Only clone a voice with the person's consent.
"""
import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path

SWAR = Path(os.environ.get("CONTENTKIT_SWAR", Path.home() / ".contentkit" / "voices" / "swar"))
CACHE = Path(os.environ.get("CONTENTKIT_VOICE_CACHE", Path.home() / ".contentkit" / "voices" / "cache"))
SR = 24000

VOICES = {"maya": "female", "aarav": "male", "aarav-plain": "male"}
# A voice's own base delivery, applied before the style. aarav = a deep Nepali TV-ad announcer, measured from a
# reference ad (vocals separated with Demucs, pitch by WORLD): median 109 Hz (aarav's preset: 133 Hz, so -3.4 st),
# melody +-5.7 st (preset +-3.5), 8.5 letters/s (preset 12.1), bass-heavy dark tone, ~0.4 s phrase pauses.
# Only these measurements are used: the reference speaker's audio is never a prompt. aarav-plain = the preset as is.
PROFILES = {
    # tempo: the reference is time-stretched (pitch kept). F5 copies the prompt's articulation rate; its `speed`
    # alone only lengthened the pauses (speed 0.76 -> 11.6 letters/s, target 8.5).
    "aarav": {"pitch": -3.4, "range": 1.45, "tempo": 0.74, "tone": "deep", "pause": 1.15},
}
PRESET_OF = {"aarav-plain": "aarav"}
# voices enrolled from real recordings (enroll()): <CUSTOM>/<name>/voice.json + pieces/, used like the presets
CUSTOM = Path(os.environ.get("CONTENTKIT_CUSTOM_VOICES", Path.home() / ".contentkit" / "voices" / "custom"))


def all_voices():
    out = dict(VOICES)
    for j in sorted(CUSTOM.glob("*/voice.json")) if CUSTOM.exists() else []:
        out[j.parent.name] = json.loads(j.read_text()).get("gender", "voice")
    return out
ALIASES = {"female": "maya", "woman": "maya", "f": "maya", "male": "aarav", "man": "aarav", "m": "aarav"}

# pitch: semitones on the reference; range: spread of the melody around its mean (1 = as recorded);
# speed: F5 pace (>1 faster); pick: which preset piece to start from; cfg: how hard the model follows the text.
STYLES = {
    "neutral":   {"pitch": 0.0,  "range": 1.00, "speed": 1.00, "pick": "typical", "cfg": 2.0},
    "warm":      {"pitch": -0.5, "range": 1.10, "speed": 0.95, "pick": "typical", "cfg": 2.0},
    "happy":     {"pitch": 1.5,  "range": 1.30, "speed": 1.06, "pick": "lively",  "cfg": 2.0},
    "excited":   {"pitch": 3.0,  "range": 1.55, "speed": 1.14, "pick": "lively",  "cfg": 2.0},
    "sad":       {"pitch": -2.0, "range": 0.65, "speed": 0.86, "pick": "calm",    "cfg": 2.0},
    "calm":      {"pitch": -1.0, "range": 0.80, "speed": 0.92, "pick": "calm",    "cfg": 2.0},
    "serious":   {"pitch": -1.5, "range": 0.85, "speed": 0.97, "pick": "calm",    "cfg": 2.5},
    "story":     {"pitch": -0.5, "range": 1.35, "speed": 0.93, "pick": "lively",  "cfg": 2.0},
    "urgent":    {"pitch": 1.0,  "range": 1.20, "speed": 1.18, "pick": "lively",  "cfg": 2.5},
}
PITCH_WORDS = {"very-low": -5.0, "low": -2.5, "mid": 0.0, "normal": 0.0, "high": 2.5, "very-high": 5.0}
NFE, TRIM, SWAY, SHAPER = 32, True, -1.0, "world"   # tuned in research/NEPALI_TTS_RESEARCH.md
MAX_SHIFT = 7.0
MIN_RANGE, MAX_RANGE = 0.55, 1.7     # beyond this the formants no longer match the pitch and the voice stops sounding human


def log(*a):
    print(*a, file=sys.stderr, flush=True)


# --- text ------------------------------------------------------------------------------------------------------

def _swar_path():
    for p in (SWAR / "app", SWAR / "app" / "pipeline"):
        if str(p) not in sys.path:
            sys.path.insert(0, str(p))


def is_english(text):
    return not re.search(r"[ऀ-ॿ]", text)


def sentences(text):
    """[(paragraph index, sentence)]; 1-3 word fragments are joined to the next sentence (alone they come out
    rushed and off-voice)."""
    out = []
    for pi, para in enumerate(p for p in text.split("\n") if p.strip()):
        parts = [s.strip() for s in re.findall(r"[^।?!.]+[।?!.]*", para) if s.strip(" ।?!.")]
        i = 0
        while i < len(parts) - 1:
            if len(re.sub(r"\W", "", parts[i])) < 12:
                parts[i:i + 2] = [parts[i] + " " + parts[i + 1]]
            else:
                i += 1
        out += [(pi, s) for s in parts]
    return out


# --- models (loaded once per process) ---------------------------------------------------------------------------

_M = {}


def device():
    import torch
    return "mps" if torch.backends.mps.is_available() else "cuda" if torch.cuda.is_available() else "cpu"


def f5(english=False):
    """One F5 model in memory. The Nepali and English checkpoints share the architecture and vocabulary, so switching
    language swaps the weights from disk (about a second) instead of holding both (2.7 GB on a 16 GB Mac)."""
    want = "swar_v6_ema.pt" if english else "podvoices_ema.pt"
    m = _M.get("f5")
    if m is not None and _M.get("f5_ckpt") == want:
        return m
    t = time.time()
    if m is None:
        _swar_path()
        from clone import patch_f5_chunker
        from f5_tts.api import F5TTS
        patch_f5_chunker()
        m = F5TTS(model="F5TTS_Base", ckpt_file=str(SWAR / want), vocab_file=str(SWAR / "vocab.txt"), device=device())
    else:
        import torch
        from f5_tts.infer.utils_infer import load_checkpoint
        load_checkpoint(m.ema_model, str(SWAR / want), device(), dtype=torch.float32)
        if device() == "mps":
            torch.mps.empty_cache()
    m.ema_model.float()          # IndicF5-derived weights overflow to NaN in fp16
    _M["f5"], _M["f5_ckpt"] = m, want
    log(f"loaded {want} on {device()} in {time.time() - t:.0f}s")
    return m


def kriti():
    if "kriti" not in _M:
        _swar_path()
        from kriti_onnx import KritiONNX
        _M["kriti"] = KritiONNX(str(SWAR / "kriti_onnx"), providers=["CPUExecutionProvider"])
    return _M["kriti"]


def whisper():
    if "whisper" not in _M:
        from faster_whisper import WhisperModel
        _M["whisper"] = WhisperModel(os.environ.get("CONTENTKIT_EN_CHECK", "small"), device="cpu", compute_type="int8")
    return _M["whisper"]


# --- scoring ---------------------------------------------------------------------------------------------------

def _edit(a, b):
    prev = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        cur = [i]
        for j, y in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (x != y)))
        prev = cur
    return prev[-1]


def _fold(t):
    """Spellings speech cannot tell apart (short/long i and u, ś/ṣ/s, ba/va, nasal marks, virama, punctuation)."""
    t = re.sub(r"[^\w\sऀ-ॿ]|[।॥]", "", t.lower())
    for a, b in (("ी", "ि"), ("ू", "ु"), ("श", "स"), ("ष", "स"), ("व", "ब"), ("ँ", "ं"), ("्", ""), ("ई", "इ"),
                 ("ऊ", "उ"), ("ण", "न"), ("ङ", "ं"), ("ञ", "ं")):
        t = t.replace(a, b)
    return re.sub(r"\s+", " ", t).strip()


def char_err(ref, hyp):
    r, h = _fold(ref).replace(" ", ""), _fold(hyp).replace(" ", "")
    return _edit(r, h) / max(1, len(r))


def word_err(ref, hyp):
    r, h = _fold(ref).split(), _fold(hyp).split()
    return _edit(r, h) / max(1, len(r))


def heard(path, english):
    if english:
        segs, _ = whisper().transcribe(str(path), language="en", beam_size=1)
        return " ".join(s.text for s in segs).strip()
    return kriti().read([str(path)])[0]


def f0_stats(path):
    """(median pitch Hz, spread in semitones) of the voiced frames."""
    import librosa
    import numpy as np
    w, sr = librosa.load(str(path), sr=16000)
    f0, voiced, _ = librosa.pyin(w, fmin=60, fmax=600, sr=sr, frame_length=1024)
    f0 = f0[voiced & ~np.isnan(f0)]
    if len(f0) < 10:
        return 0.0, 0.0
    st = 12 * np.log2(f0 / np.median(f0))
    return float(np.median(f0)), float(np.std(st))


# --- voices and reference prompts --------------------------------------------------------------------------------

def voice_name(v):
    v = (v or "maya").lower()
    v = ALIASES.get(v, v)
    if v not in all_voices():
        raise SystemExit(f"unknown Nepali voice {v!r}: use {', '.join(all_voices())} (or female / male)")
    return v


def preset(v):
    """The preset's pieces with their transcripts, pace and measured liveliness (cached in pieces.json)."""
    d = CUSTOM / v if (CUSTOM / v / "voice.json").exists() else SWAR / "presets" / PRESET_OF.get(v, v)
    meta = CACHE / v / "pieces.json"
    if meta.exists() and meta.stat().st_mtime >= (d / "voice.json").stat().st_mtime:
        return json.loads(meta.read_text())
    data = json.loads((d / "voice.json").read_text())
    out = []
    for p in data["prompts"]:
        wav = d / "pieces" / Path(p["wav"]).name
        hz, spread = f0_stats(wav)
        out.append({"wav": str(wav), "text": p["text"], "speed": float(p.get("speed", 1.0)), "hz": hz,
                    "spread": spread})
    meta.parent.mkdir(parents=True, exist_ok=True)
    meta.write_text(json.dumps(out, ensure_ascii=False, indent=1))
    return out


def pick_pieces(pieces, how, n=2):
    """Two pieces for the style: liveliest (widest melody), calmest (narrowest) or most typical (median)."""
    if how == "lively":
        order = sorted(pieces, key=lambda p: -p["spread"])
    elif how == "calm":
        order = sorted(pieces, key=lambda p: p["spread"])
    else:
        med = sorted(p["spread"] for p in pieces)[len(pieces) // 2]
        order = sorted(pieces, key=lambda p: abs(p["spread"] - med))
    return order[:n]


TONES = {   # EQ on the reference: F5 copies the prompt's spectrum, so the model speaks with this tone natively
    "deep": "bass=g=4.5:f=140:w=0.7,equalizer=f=320:t=q:w=1.2:g=-1.5,treble=g=-3.5:f=4500:w=0.6",
    "bright": "bass=g=-2:f=150,treble=g=2.5:f=5000",
}


def shape_prompt(piece, voice, shift, spread, shaper="world", tone=None, tempo=1.0):
    """The reference piece with its melody re-drawn: mean moved `shift` semitones, spread around the (log) mean
    multiplied by `spread`, timbre (spectral envelope) kept.
      world      - WORLD analysis/resynthesis does both at once.
      rubberband - spread (if any) with WORLD, then the mean shift with Rubber Band's formant-preserving shifter.
    Cached per (piece, shift, spread, shaper)."""
    if abs(shift) < 0.05 and abs(spread - 1) < 0.02 and not tone and abs(tempo - 1) < 0.01:
        return piece["wav"]
    out = CACHE / voice / (f"{Path(piece['wav']).stem}_{shaper}_p{shift:+.1f}_r{spread:.2f}{'_' + tone if tone else ''}"
                           f"{f'_t{tempo:.2f}' if abs(tempo - 1) >= 0.01 else ''}.wav")
    if out.exists():
        return str(out)
    import librosa
    import numpy as np
    import soundfile as sf
    out.parent.mkdir(parents=True, exist_ok=True)
    x, _ = librosa.load(piece["wav"], sr=SR)
    world_shift = shift if shaper == "world" else 0.0
    if abs(spread - 1) >= 0.02 or abs(world_shift) >= 0.05:
        x = _world(x, world_shift, spread)
    if shaper == "rubberband" and abs(shift) >= 0.05:
        import subprocess
        tmp = out.with_suffix(".in.wav")
        sf.write(str(tmp), x.astype(np.float32), SR)
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(tmp), "-af",
                        f"rubberband=pitch={2 ** (shift / 12):.5f}:formant=preserved:pitchq=quality", str(out)], check=True)
        tmp.unlink()
    else:
        sf.write(str(out), x.astype(np.float32), SR)
    post = ([f"rubberband=tempo={tempo:.4f}:formant=preserved:pitchq=quality"] if abs(tempo - 1) >= 0.01 else []) + \
        ([TONES[tone], "alimiter=limit=0.95"] if tone else [])
    if post:
        import subprocess
        tmp = out.with_suffix(".post.wav")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(out), "-af", ",".join(post), str(tmp)], check=True)
        tmp.replace(out)
    return str(out)


def _world(x, shift, spread):
    import numpy as np
    import pyworld as pw
    x = x.astype(np.float64)
    f0, t = pw.harvest(x, SR, f0_floor=60, f0_ceil=700, frame_period=5.0)
    sp = pw.cheaptrick(x, f0, t, SR)
    ap = pw.d4c(x, f0, t, SR)
    v = f0 > 0
    lf = np.log(f0[v])
    centre = np.median(lf)
    f0n = f0.copy()
    f0n[v] = np.exp(centre + (lf - centre) * spread + shift * np.log(2) / 12)
    y = pw.synthesize(f0n, sp, ap, SR, 5.0)
    return y / max(1e-6, np.abs(y).max()) * min(0.95, np.abs(x).max() * 1.05)


def room_tone(wav, seconds):
    """`seconds` of the reference's own background (its quietest 20 ms frames, shuffled and cross-faded), so pauses
    sound like the same room instead of digital silence, which is one of the clearest tells of generated speech."""
    import numpy as np
    import soundfile as sf
    x, sr = sf.read(wav, dtype="float32")
    x = x.mean(1) if x.ndim > 1 else x
    n = int(0.02 * sr)
    frames = x[: len(x) // n * n].reshape(-1, n)
    quiet = frames[np.argsort((frames ** 2).mean(1))[: max(4, len(frames) // 10)]]
    rng = np.random.default_rng(len(x))
    need = int(seconds * sr)
    out = np.concatenate([quiet[i] for i in rng.integers(0, len(quiet), need // n + 2)])[:need]
    return np.clip(out, -0.003, 0.003).astype(np.float32)


# --- synthesis --------------------------------------------------------------------------------------------------

def settings(job):
    style = (job.get("style") or "neutral").lower()
    if style not in STYLES:
        raise SystemExit(f"unknown style {style!r}: use {', '.join(STYLES)}")
    s = dict(STYLES[style])
    prof = PROFILES.get(ALIASES.get(str(job.get("voice") or "maya").lower(), str(job.get("voice") or "maya").lower()), {})
    s["pitch"] += prof.get("pitch", 0.0)
    s["range"] *= prof.get("range", 1.0)
    s["speed"] *= prof.get("speed", 1.0)
    s["tone"] = prof.get("tone")
    s["tempo"] = prof.get("tempo", 1.0)
    s["pause"] = prof.get("pause", 1.0)
    pitch = job.get("pitch", 0)
    pitch = PITCH_WORDS[pitch] if isinstance(pitch, str) and pitch in PITCH_WORDS else float(pitch or 0)
    s["pitch"] = max(-MAX_SHIFT, min(MAX_SHIFT, s["pitch"] + pitch))
    # a voice profile and a style both widen the melody, and they multiply (aarav 1.45 x excited 1.55 = 2.25 lifted
    # the median to 175 Hz and strains the voice): the product is capped
    s["range"] = max(MIN_RANGE, min(MAX_RANGE, s["range"]))
    if job.get("range") is not None:
        s["range"] = float(job["range"])
    if job.get("tempo") is not None:
        s["tempo"] = float(job["tempo"])
    s["speed"] *= float(job.get("speed") or 1.0)
    s["style"] = style
    s["nfe"] = int(job.get("nfe") or os.environ.get("CONTENTKIT_NFE") or NFE)
    s["trim"] = bool(job.get("trim", TRIM))
    s["sway"] = float(job.get("sway", SWAY))
    s["shaper"] = job.get("shaper") or SHAPER
    return s


def say_sentence(text, voice, s, takes, work, seed0=0, piece=None):
    """Best of `takes` candidates for one sentence -> (wav path, info). `piece`: the one reference piece used for the
    whole script, so voice, room and pace never change between sentences."""
    _swar_path()
    import soundfile as sf
    from clone import cross_script_speed, set_pace, speed_for, to_model_text
    from frontend import normalize
    english = is_english(text)
    pieces = [piece] if piece else pick_pieces(preset(voice), s["pick"])
    cfgs = (s["cfg"], s["cfg"] + 0.5)
    plan = [(pc, cfg, seed) for seed in range(seed0, seed0 + 8) for pc in pieces for cfg in cfgs][:max(1, takes)]
    model = f5(english)
    cands = []
    for i, (pc, cfg, seed) in enumerate(plan):
        ref = shape_prompt(pc, voice, s["pitch"], s["range"], s["shaper"], s.get("tone"), s.get("tempo", 1.0))
        rt = normalize(pc["text"])
        if english:
            from frontend.english_fix import fix_english
            os.environ["ENGLISH_LATIN"] = "1"
            gen = fix_english(text)
        else:
            os.environ["ENGLISH_LATIN"] = "0"
            gen = to_model_text(text, "chars")
        set_pace(rt, ref)
        base = pc["speed"] * s["speed"]
        sp = cross_script_speed(gen, rt, base) if english else speed_for(gen, base)
        ref_sec = sf.info(ref).duration      # keep reference + new speech inside F5's window
        per_byte = ref_sec / max(1, len(rt.encode())) / sp
        cap = (80.0 - ref_sec) / max(1, min(len(gen.encode()), 135 * 3))
        if per_byte > cap:
            sp *= per_byte / cap
        p = work / f"take_{i:02d}.wav"
        model.infer(ref_file=ref, ref_text=rt, gen_text=gen, file_wave=str(p), nfe_step=s["nfe"],
                    seed=seed, cfg_strength=cfg, speed=sp, remove_silence=s["trim"], sway_sampling_coef=s["sway"],
                    show_info=lambda *a: None)
        if sf.info(str(p)).duration < 0.3:
            continue
        h = heard(p, english)
        err = word_err(text, h) if english else char_err(normalize(text), h)
        cands.append({"file": str(p), "err": err, "heard": h, "piece": Path(pc["wav"]).stem, "cfg": cfg, "seed": seed,
                      "ref": ref})
        if err == 0 and i >= 1:
            break
    if not cands:
        raise RuntimeError(f"every take came out silent: {text!r}")
    floor = min(c["err"] for c in cands)
    good = [c for c in cands if c["err"] <= floor + 0.03]
    if len(good) > 1:   # among equally accurate takes, the one whose melody spread is closest to the style's
        spreads = sorted(p["spread"] for p in preset(voice))
        target = spreads[len(spreads) // 2] * s["range"]
        for c in good:
            c["spread"] = f0_stats(c["file"])[1]
        good.sort(key=lambda c: abs(c["spread"] - target))
    return good[0], len(cands)


PAUSE = {"?": 0.42, "!": 0.40, "।": 0.36, ".": 0.36, ",": 0.22}


def pause_after(sentence, new_para, rng):
    """Pause after a sentence: longer between paragraphs, after questions and exclamations; jittered +-15% so
    the rhythm is not mechanical."""
    base = 0.7 if new_para else PAUSE.get(sentence.rstrip()[-1:], 0.3)
    return base * rng.uniform(0.85, 1.15)


def fade(w, sr, ms=12):
    import numpy as np
    n = min(len(w) // 2, int(sr * ms / 1000))
    if n:
        ramp = np.linspace(0, 1, n, dtype=np.float32)
        w = w.copy()
        w[:n] *= ramp
        w[-n:] *= ramp[::-1]
    return w


def run(job):
    import numpy as np
    import soundfile as sf
    t0 = time.time()
    voice = voice_name(job.get("voice"))
    s = settings(job)
    takes = int(job.get("takes") or 4)
    out = Path(job["out"])
    out.parent.mkdir(parents=True, exist_ok=True)
    parts = sentences(job["text"])
    if not parts:
        raise SystemExit("nothing to say")
    pieces = preset(voice)
    piece = next((p for p in pieces if Path(p["wav"]).stem == job.get("piece")), None) or pick_pieces(pieces, s["pick"], 1)[0]
    rng = np.random.default_rng(int(job.get("seed", 0)) + len(job["text"]))
    audio, rows, ref = [], [], piece["wav"]
    with tempfile.TemporaryDirectory(dir=str(CACHE)) as tmp:
        made = {}
        # Nepali sentences first, then English: the model swaps weights at most once per script
        for k in sorted(range(len(parts)), key=lambda i: is_english(parts[i][1])):
            work = Path(tmp) / f"s{k:03d}"
            work.mkdir()
            made[k] = say_sentence(parts[k][1], voice, s, takes, work, seed0=int(job.get("seed", 0)), piece=piece)
        for k, (pi, sent) in enumerate(parts):
            best, n = made[k]
            ref = best["ref"]
            w, sr = sf.read(best["file"], dtype="float32")
            if w.ndim > 1:
                w = w.mean(1)
            audio.append(fade(w, sr))
            if k < len(parts) - 1:
                audio.append(room_tone(ref, s.get("pause", 1.0) * pause_after(sent, parts[k + 1][0] != pi, rng)))
            rows.append({"text": sent, "heard": best["heard"], "err": round(best["err"], 3), "takes": n,
                         "piece": best["piece"]})
            log(f"  [{k + 1}/{len(parts)}] err {100 * best['err']:.0f}% of {n} takes: {sent[:60]}")
    lead = room_tone(ref, 0.12)
    y = np.concatenate([lead, *audio, room_tone(ref, 0.25)])
    sf.write(str(out), y, sr)
    hz, spread = f0_stats(out)
    return {"file": str(out), "voice": voice, "gender": all_voices()[voice], **{k: s[k] for k in ("style", "pitch", "range")},
            "speed": round(s["speed"], 3), "seconds": round(len(y) / sr, 2), "pitch_hz": round(hz, 1),
            "melody_st": round(spread, 2), "error": round(float(np.mean([r["err"] for r in rows])), 3),
            "piece": Path(piece["wav"]).stem, "sentences": rows, "took": round(time.time() - t0, 1)}



# --- enrolling a real voice --------------------------------------------------------------------------------------

def enroll(name, files, gender, texts=None):
    """A new voice from real recordings of one consenting speaker (20-60 s in all is plenty): cut at pauses into
    5-10 s pieces, transcribe each (Kriti, or `texts` when the exact words are known: F5 copies whatever the
    transcript says, so an exact transcript is better), measure pace, keep the 3 cleanest-read pieces as prompts.
    A calm, clearly read recording in a quiet room makes the best voice; its own room and mic come along."""
    name = re.sub(r"[^a-z0-9_-]", "", name.lower())
    if not name or name in VOICES or name in ALIASES:
        raise SystemExit(f"pick another voice name than {name!r}")
    import librosa
    import soundfile as sf
    d = CUSTOM / name
    (d / "pieces").mkdir(parents=True, exist_ok=True)
    pieces = []
    for fi, f in enumerate(files):
        w, _ = librosa.load(str(f), sr=SR, mono=True)
        spans, cur = [], None
        for a, b in librosa.effects.split(w, top_db=35, frame_length=2048, hop_length=256):
            if cur and (b - cur[0]) / SR <= 10.0:
                cur[1] = b
            else:
                if cur:
                    spans.append(cur)
                cur = [a, b]
        if cur:
            spans.append(cur)
        for a, b in spans:
            a, b = max(0, a - int(0.12 * SR)), min(len(w), b + int(0.12 * SR))
            if (b - a) / SR < 3.0:
                continue
            p = d / "pieces" / f"r{fi:02d}_{len(pieces):02d}.wav"
            sf.write(str(p), w[a:b], SR)
            pieces.append({"wav": str(p), "dur": (b - a) / SR})
    if not pieces:
        raise SystemExit("no speech found: give 20-60 s of one person talking")
    if texts and len(texts) == len(pieces):
        heard_all = [(t, 1.0) for t in texts]
    else:
        heard_all = kriti().read_conf([p["wav"] for p in pieces])
    for p, (t, conf) in zip(pieces, heard_all):
        p["text"], p["confidence"] = t, conf
        p["rate"] = len(re.sub(r"\s", "", t)) / p["dur"]
    rates = sorted(p["rate"] for p in pieces if p["text"])
    median = rates[len(rates) // 2] if rates else 10.0
    good = [p for p in pieces if len(p["text"]) >= 12 and 5.0 <= p["dur"] <= 11.0] or pieces
    prompts = sorted(good, key=lambda p: -p["confidence"])[:3]
    for p in prompts:
        p["speed"] = float(min(1.3, max(0.8, median / max(1.0, p["rate"]))))
    (d / "voice.json").write_text(json.dumps({"gender": gender, "source": "enrolled recording", "rate": median,
                                              "prompts": prompts, "pieces": pieces}, ensure_ascii=False, indent=1))
    return {"voice": name, "gender": gender, "pieces": len(pieces), "speech": round(sum(p["dur"] for p in pieces), 1),
            "prompts": [{"text": p["text"], "confidence": round(p["confidence"], 2)} for p in prompts],
            "note": "check the prompt transcripts; fix any wrong word in voice.json (F5 copies the transcript)"}


def main():
    CACHE.mkdir(parents=True, exist_ok=True)
    jobs = json.load(sys.stdin)["jobs"]
    for job in jobs:
        try:
            res = enroll(job["enroll"], job["files"], job.get("gender", "voice"), job.get("texts")) if job.get("enroll") \
                else run(job)
        except SystemExit as e:
            res = {"error_message": str(e), "file": None}
        print("RESULT " + json.dumps(res, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
