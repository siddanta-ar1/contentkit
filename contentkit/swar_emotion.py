"""Emotion for the Swar voices: emotion reference banks, an emotion judge, and per-emotion delivery.

Runs in the TTS env next to swar_worker.py (imported by it). Why it exists:
F5-TTS (which Swar is) speaks with the delivery of its reference clip. The maya/aarav presets are five flat,
read-aloud textbook sentences each, so every line came out with the same news-reader feeling however its pitch
was reshaped: emotion2vec+ heard "neutral" in 14 of 18 style demos (sad -> neutral for both voices, aarav's
warm -> "disgusted"). Reshaping the melody of a flat clip cannot add the feeling it never had.

The fix is a bank of references that already *sound* like each emotion, in the same voice:
  round 1  every emotion's own lines (written to carry that feeling) are spoken from the preset pieces with the
           style's reshaping at two strengths, several seeds; each take is judged by
             - emotion2vec+ (speech emotion recogniser, FunASR model licence: attribution) -> P(target emotion)
             - arousal from pitch/energy/pace against the voice's neutral read
             - Kriti / Whisper read-back: a take that misreads the text is never kept
  round 2  the round-1 winner becomes the reference (no reshaping: the model's own clean rendering) and the
           emotion's other lines are spoken from it; the feeling compounds while the artefacts of reshaping go.
The best take per emotion is kept in <BANKS>/<voice>/<emotion>.wav with its exact transcript (F5 needs it).
swar_worker then speaks each line of a script from the bank piece of *that line's* emotion.

Build:   contentkit tts --bank maya aarav          (about an hour per voice on an M1 Pro; resumable)
"""
import json
import os
import re
import sys
from pathlib import Path

BANKS = Path(os.environ.get("CONTENTKIT_VOICE_BANKS", Path.home() / ".contentkit" / "voices" / "banks"))
SER_MODEL = os.environ.get("CONTENTKIT_SER_MODEL", "emotion2vec/emotion2vec_plus_large")
SER_LABELS = ("angry", "disgusted", "fearful", "happy", "neutral", "other", "sad", "surprised", "unknown")

# Per emotion:
#   ser      weights over emotion2vec+ classes: the judge's score is the weighted sum of their probabilities
#   arousal  target liveliness relative to the voice's neutral read (-1 flat and low .. +1 lively and high)
#   pause    multiplier on the pauses after this emotion's sentences
#   gain     loudness offset in dB against the script's level (sad lines are quieter, excited ones louder)
#   texts    reference lines written to carry the feeling, so the delivery has something to hold on to
EMOTIONS = {
    "neutral": {"ser": {"neutral": 1.0}, "arousal": 0.0, "pause": 1.0, "gain": 0.0, "texts": [
        "आज हामी तपाईंलाई यो सेवाको बारेमा छोटकरीमा जानकारी दिँदैछौँ।",
        "यो कार्यक्रम हरेक हप्ताको शुक्रबार बिहान दस बजे सुरु हुन्छ, र दुई घण्टा चल्छ।",
        "हाम्रो कार्यालय काठमाडौँको नयाँ बानेश्वरमा छ, जहाँ तपाईं जुनसुकै दिन आउन सक्नुहुन्छ।"]},
    "warm": {"ser": {"happy": 0.55, "neutral": 0.45, "disgusted": -1.0, "angry": -1.0}, "arousal": 0.1,
             "pause": 1.1, "gain": -0.5, "texts": [
        "तपाईं यहाँ आउनुभयो, साँच्चै खुसी लाग्यो। आफ्नै घर सम्झेर बस्नुहोस् है।",
        "हजुरको माया र भरोसाले नै हामीलाई यहाँसम्म ल्याएको हो, मनैदेखि धन्यवाद।",
        "आमाको हातको तातो खाना जस्तै, यो ठाउँमा सधैँ आफ्नोपन पाउनुहुन्छ।"]},
    "happy": {"ser": {"happy": 1.0, "surprised": 0.4}, "arousal": 0.55, "pause": 0.9, "gain": 0.8, "texts": [
        "वाह, कस्तो राम्रो खबर! आज त मन साँच्चै फुरुङ्ग भयो।",
        "हामीले जित्यौँ! सबैको मेहनत आज सफल भयो, कति रमाइलो लागेको!",
        "आज मेरो जन्मदिन, साथीहरू सबै आए, केक पनि आयो, मज्जै मज्जा!"]},
    "excited": {"ser": {"happy": 0.8, "surprised": 0.8}, "arousal": 1.0, "pause": 0.75, "gain": 1.5, "texts": [
        "पर्खनुहोस्, पर्खनुहोस्! यस्तो अफर त तपाईंले पहिले कहिल्यै देख्नुभएको छैन!",
        "यो हेर्नुहोस्! एउटै क्लिकमा सबै काम सकियो, अविश्वसनीय छ!",
        "अन्ततः त्यो दिन आयो! हाम्रो नयाँ शाखा भोलिदेखि खुल्दैछ, सबै जना आउनुहोस्!"]},
    "sad": {"ser": {"sad": 1.0, "fearful": 0.2}, "arousal": -0.8, "pause": 1.45, "gain": -2.5, "texts": [
        "उहाँ अब हाम्रो बीचमा हुनुहुन्न। उहाँको याद सधैँ मनमा रहिरहनेछ।",
        "धेरै कोसिस गरेँ, तर सबै सपना अधुरै रहे। मन निकै भारी छ।",
        "आमा, तपाईं गएपछि यो घर एकदमै सुनसान भएको छ।"]},
    "calm": {"ser": {"neutral": 0.8, "sad": 0.1, "happy": 0.1, "angry": -1.0}, "arousal": -0.6, "pause": 1.3,
             "gain": -1.5, "texts": [
        "बिस्तारै सास लिनुहोस्, अनि बिस्तारै छोड्नुहोस्। सबै कुरा ठिक हुनेछ।",
        "बिहानको शान्त हावा, चराको मीठो आवाज, र एक कप तातो चिया।",
        "हतार गर्नु पर्दैन, आफ्नो समय लिनुहोस्, हामी यहीँ छौँ।"]},
    "serious": {"ser": {"neutral": 0.8, "sad": 0.15, "happy": -0.5, "surprised": -0.3}, "arousal": -0.3,
                "pause": 1.2, "gain": 0.0, "texts": [
        "यो कुरा ध्यान दिएर सुन्नुहोस्। तपाईंको सुरक्षा हाम्रो पहिलो जिम्मेवारी हो।",
        "नियम सबैका लागि बराबर छ, र यसको पालना अनिवार्य छ।",
        "हरेक वर्ष हजारौँ दुर्घटना केवल एउटा सानो लापरबाहीले हुन्छन्।"]},
    "story": {"ser": {"neutral": 0.35, "happy": 0.3, "surprised": 0.35, "disgusted": -1.0}, "arousal": 0.2,
              "pause": 1.2, "gain": 0.0, "texts": [
        "धेरै पहिले, हिमालको काखमा एउटा सानो गाउँ थियो। त्यहाँ एउटी जिज्ञासु केटी बस्थिन्।",
        "एक रात, अचानक ढोकामा कसैले ढकढक गर्‍यो, अनि घरमा सबै चुप भए।",
        "अनि त्यो दिन, उसले पहिलो पटक आफ्नो सपना सबैलाई सुनायो।"]},
    "urgent": {"ser": {"surprised": 0.45, "fearful": 0.45, "angry": 0.4, "happy": 0.45}, "arousal": 0.85,
               "pause": 0.7, "gain": 1.2, "texts": [
        "छिटो गर्नुहोस्! यो अफर आज राति बाह्र बजेसम्म मात्र छ, नछुटाउनुहोस्!",
        "अहिले नै सम्पर्क गर्नुहोस्, सिट धेरै कम मात्र बाँकी छन्!",
        "समय सकिँदैछ! अन्तिम दुई घण्टा, अहिले नै अर्डर गर्नुहोस्!"]},
    "surprised": {"ser": {"surprised": 1.0, "happy": 0.3}, "arousal": 0.8, "pause": 0.95, "gain": 1.0, "texts": [
        "के? साँच्चै? यति सस्तोमा यो सबै पाइन्छ? पत्याउनै गाह्रो भयो!",
        "अरे! तिमी यहाँ? मैले त कल्पना पनि गरेको थिइनँ!",
        "ओहो! यो त मैले सोचेभन्दा धेरै राम्रो रहेछ!"]},
    "angry": {"ser": {"angry": 1.0, "disgusted": 0.2}, "arousal": 0.8, "pause": 0.85, "gain": 1.5, "texts": [
        "यो के तरिका हो? कति पटक भन्नु पर्छ, यस्तो लापरबाही अब सहिँदैन!",
        "बस भयो! अब झुटो आश्वासन होइन, काम चाहियो, काम!",
        "हामीलाई ठगेर कसैले पनि सजिलै उम्कन पाउने छैन!"]},
    "worried": {"ser": {"fearful": 1.0, "sad": 0.7}, "arousal": -0.1, "pause": 1.2, "gain": -1.0, "texts": [
        "उसले अझै फोन उठाएको छैन। केही भयो कि? मलाई त डर लाग्न थाल्यो।",
        "पैसा पनि सकिँदैछ, काम पनि छैन। अब के गर्ने होला?",
        "रिपोर्ट आउन अझै दुई दिन बाँकी छ, मन बेचैन भइरहेको छ।"]},
    "inspiring": {"ser": {"happy": 0.5, "neutral": 0.4, "surprised": 0.1, "disgusted": -1.0, "sad": -0.5},
                  "arousal": 0.45, "pause": 1.15, "gain": 0.5, "texts": [
        "सानो सुरुवात नै ठूलो सफलताको पहिलो पाइला हो। आज नै सुरु गरौँ।",
        "हाम्रो गाउँको माटोबाट उठेको सपना, आज संसारभरि पुगेको छ।",
        "हार नमान्नुहोस्। हरेक बिहान नयाँ अवसर लिएर आउँछ।"]},
}
ALIASES = {"joy": "happy", "joyful": "happy", "glad": "happy", "hype": "excited", "energetic": "excited",
           "thrilled": "excited", "grief": "sad", "sorrow": "sad", "emotional": "sad", "soft": "calm",
           "gentle": "calm", "soothing": "calm", "peaceful": "calm", "grave": "serious", "formal": "serious",
           "news": "neutral", "plain": "neutral", "narrate": "story", "narration": "story", "storytelling": "story",
           "hurry": "urgent", "shock": "surprised", "wow": "surprised", "amazed": "surprised", "mad": "angry",
           "frustrated": "angry", "anxious": "worried", "fear": "worried", "scared": "worried", "nervous": "worried",
           "proud": "inspiring", "hopeful": "inspiring", "motivational": "inspiring", "friendly": "warm",
           "caring": "warm", "grateful": "warm", "thankful": "warm"}


def emotion_name(e):
    e = (e or "neutral").strip().lower()
    e = ALIASES.get(e, e)
    if e not in EMOTIONS:
        raise SystemExit(f"unknown emotion {e!r}: use {', '.join(EMOTIONS)}")
    return e


def log(*a):
    print(*a, file=sys.stderr, flush=True)


# --- the judge ---------------------------------------------------------------------------------------------------

_J = {}


def judge_ready():
    try:
        import funasr  # noqa: F401
        return os.environ.get("CONTENTKIT_EMOTION_JUDGE", "1") != "0"
    except ImportError:
        return False


def ser(path):
    """{label: probability} from emotion2vec+ (9 classes), or {} when the judge is not installed."""
    if not judge_ready():
        return {}
    if "ser" not in _J:
        import logging
        logging.getLogger().setLevel(logging.ERROR)
        from funasr import AutoModel
        _J["ser"] = AutoModel(model=SER_MODEL, hub="hf", disable_update=True, log_level="ERROR")
    r = _J["ser"].generate(str(path), granularity="utterance", extract_embedding=False, disable_pbar=True)[0]
    return {l.split("/")[-1].replace("<unk>", "unknown"): float(s) for l, s in zip(r["labels"], r["scores"])}


def prosody(path):
    """Pitch (median Hz), melody spread (st), loudness (dB of voiced frames) and letters per second."""
    import librosa
    import numpy as np
    w, sr = librosa.load(str(path), sr=16000)
    f0, voiced, _ = librosa.pyin(w, fmin=60, fmax=600, sr=sr, frame_length=1024)
    f = f0[voiced & ~np.isnan(f0)]
    rms = librosa.feature.rms(y=w, frame_length=1024, hop_length=256)[0]
    act = rms[rms > max(1e-4, np.percentile(rms, 30))]
    if len(f) < 10:
        return {"hz": 0.0, "spread": 0.0, "db": -60.0, "dyn": 0.0, "dur": len(w) / sr}
    st = 12 * np.log2(f / np.median(f))
    return {"hz": float(np.median(f)), "spread": float(np.std(st)), "db": float(20 * np.log10(np.mean(act) + 1e-9)),
            "dyn": float(np.std(20 * np.log10(act + 1e-9))), "dur": len(w) / sr}


def arousal(p, base):
    """Liveliness against the voice's neutral read: higher pitch, wider melody, louder, more dynamic -> positive."""
    if not base or not p["hz"]:
        return 0.0
    return (0.35 * 12 * __import__("math").log2(max(1.0, p["hz"]) / max(1.0, base["hz"])) / 3.0
            + 0.35 * (p["spread"] - base["spread"]) / 1.5
            + 0.2 * (p["db"] - base["db"]) / 4.0
            + 0.1 * (p["dyn"] - base["dyn"]) / 2.0)


def score(path, emotion, base=None, probs=None, pros=None):
    """How much a take sounds like `emotion` (higher is better) and the parts it came from."""
    e = EMOTIONS[emotion]
    probs = ser(path) if probs is None else probs
    pros = prosody(path) if pros is None else pros
    a = arousal(pros, base)
    s_ser = sum(w * probs.get(k, 0.0) for k, w in e["ser"].items()) if probs else 0.0
    s = s_ser - 0.35 * abs(a - e["arousal"]) - 0.5 * probs.get("unknown", 0.0) - 0.3 * probs.get("other", 0.0)
    top = max(probs, key=probs.get) if probs else ""
    return s, {"ser": round(s_ser, 3), "arousal": round(a, 2), "heard_as": top,
               "p_top": round(probs.get(top, 0.0), 2) if top else 0.0}


# --- the bank ----------------------------------------------------------------------------------------------------

def bank_dir(voice):
    return BANKS / voice


def bank(voice):
    j = bank_dir(voice) / "bank.json"
    return json.loads(j.read_text()) if j.exists() else {}


def bank_piece(voice, emotion):
    """The reference piece for `emotion` in `voice`'s bank, as swar_worker's piece dict, or None."""
    b = bank(voice).get(emotion)
    if not b or not Path(b["wav"]).exists():
        return None
    return {"wav": b["wav"], "text": b["text"], "speed": 1.0, "hz": b["hz"], "spread": b["spread"],
            "emotion": emotion, "bank": True}


def _save_bank(voice, data):
    d = bank_dir(voice)
    d.mkdir(parents=True, exist_ok=True)
    (d / "bank.json").write_text(json.dumps(data, ensure_ascii=False, indent=1))


def _pad(src, dst):
    """A bank piece: the take with a short quiet head and a 0.3 s tail (F5 cuts the reference at its end)."""
    import numpy as np
    import soundfile as sf
    w, sr = sf.read(str(src), dtype="float32")
    w = w.mean(1) if w.ndim > 1 else w
    w = w / max(1e-6, np.abs(w).max()) * 0.9
    sf.write(str(dst), np.concatenate([np.zeros(int(0.08 * sr), np.float32), w, np.zeros(int(0.3 * sr), np.float32)]), sr)


def build(voice, emotions=None, takes=16, round2=6, force=False):
    """Make (or finish) `voice`'s emotion bank. Resumable: finished emotions are kept unless force."""
    import tempfile
    import swar_worker as W
    voice = W.voice_name(voice)
    data = bank(voice)                   # force rebuilds the named emotions only; the rest of the bank stays
    d = bank_dir(voice)
    d.mkdir(parents=True, exist_ok=True)
    emotions = [emotion_name(e) for e in (emotions or EMOTIONS)]
    if force:
        for e in emotions:
            data.pop(e, None)
    # the voice's neutral read, the yardstick for arousal
    base = data.get("_base")
    if not base:
        nd = Path(tempfile.mkdtemp(dir=str(W.CACHE)))
        best, _ = W.say_sentence(EMOTIONS["neutral"]["texts"][0], voice, W.settings({"voice": voice, "style": "neutral"}),
                                 2, nd)
        base = prosody(best["file"])
        data["_base"] = base
        _save_bank(voice, data)
    for emo in emotions:
        if emo in data and not force:
            log(f"{voice}/{emo}: kept ({data[emo]['score']:+.2f}, heard as {data[emo]['heard_as']})")
            continue
        texts = EMOTIONS[emo]["texts"]
        cands = []
        work = Path(tempfile.mkdtemp(dir=str(W.CACHE)))
        # round 1: preset pieces, reshaped at the style's strength and 1.5x it
        style = emo if emo in W.STYLES else "neutral"
        strengths = (1.0, 1.6) if W.STYLES[style].get("quality") else (1.0, 1.5)
        for k, strength in enumerate(strengths):
            s = W.settings({"voice": voice, "style": style})
            if strength != 1.0:
                st = W.STYLES[style]
                s["pitch"] = max(-W.MAX_SHIFT, min(W.MAX_SHIFT, s["pitch"] + st["pitch"] * (strength - 1)))
                s["range"] = max(W.MIN_RANGE, min(W.MAX_RANGE, s["range"] * (1 + (st["range"] - 1) * (strength - 1))))
                s["speed"] *= 1 + (st["speed"] - 1) * (strength - 1)
                s["quality"] = {q: v * strength for q, v in s.get("quality", {}).items()}
            for ti, text in enumerate(texts[:2]):
                pieces = W.pick_pieces(W.preset(voice), s["pick"], 2)
                n_each = max(1, takes // (2 * len(texts[:2]) * len(pieces)))
                for pi, pc in enumerate(pieces):
                    wdir = work / f"r1_{k}{ti}{pi}"
                    wdir.mkdir()
                    for c in W.takes_for(text, voice, s, n_each, wdir, piece=pc, seed0=7 * k + ti):
                        c["text"] = text
                        cands.append(c)
        r1 = _judge(cands, emo, base)
        if not r1:
            log(f"{voice}/{emo}: no accurate take in round 1")
            continue
        best = r1[0]
        log(f"{voice}/{emo}: round 1 best {best['score']:+.2f} (heard as {best['heard_as']} {best['p_top']:.2f}, "
            f"err {100 * best['err']:.0f}%) of {len(cands)}")
        # round 2: the round-1 winner is the reference, unshaped; the emotion's other lines are spoken from it
        if round2:
            ref = d / f"{emo}_r1.wav"
            _pad(best["file"], ref)
            piece = {"wav": str(ref), "text": best["text"], "speed": 1.0, "hz": 0, "spread": 0}
            s = W.settings({"voice": voice, "style": "neutral"})
            s.update({"pitch": 0.0, "range": 1.0, "speed": 1.0, "tone": None, "tempo": 1.0, "quality": {}})
            c2 = []
            for ti, text in enumerate(t for t in texts if t != best["text"]):
                wdir = work / f"r2_{ti}"
                wdir.mkdir()
                for c in W.takes_for(text, voice, s, max(1, round2 // 2), wdir, piece=piece, seed0=31 + ti):
                    c["text"] = text
                    c2.append(c)
            r2 = _judge(c2, emo, base)
            if r2 and r2[0]["score"] > best["score"]:
                log(f"{voice}/{emo}: round 2 better {r2[0]['score']:+.2f} (heard as {r2[0]['heard_as']} {r2[0]['p_top']:.2f})")
                best = r2[0]
                best["round"] = 2
        out = d / f"{emo}.wav"
        _pad(best["file"], out)
        p = prosody(out)
        data[emo] = {"wav": str(out), "text": best["text"], "score": round(best["score"], 3), "ser": best["ser"],
                     "heard_as": best["heard_as"], "p_top": best["p_top"], "arousal": best["arousal"],
                     "err": round(best["err"], 3), "hz": round(p["hz"], 1), "spread": round(p["spread"], 2),
                     "round": best.get("round", 1), "takes": len(cands)}
        _save_bank(voice, data)
        import shutil
        shutil.rmtree(work, ignore_errors=True)
    return data


def _judge(cands, emo, base, max_err=0.12):
    """Accurate takes only, best emotion score first."""
    ok = [c for c in cands if c["err"] <= max_err] or sorted(cands, key=lambda c: c["err"])[:2]
    for c in ok:
        c["score"], info = score(c["file"], emo, base)
        c.update(info)
    return sorted(ok, key=lambda c: -c["score"])


if __name__ == "__main__":     # <tts python> swar_emotion.py maya aarav [--only sad,happy] [--force]
    sys.path.insert(0, str(Path(__file__).parent))
    args = sys.argv[1:]
    only = next((a.split("=", 1)[1].split(",") for a in args if a.startswith("--only=")), None)
    for v in [a for a in args if not a.startswith("--")]:
        res = build(v, only, force="--force" in args)
        print("RESULT " + json.dumps({k: {kk: vv for kk, vv in r.items() if kk in ("score", "heard_as", "p_top", "err")}
                                       for k, r in res.items() if not k.startswith("_")}, ensure_ascii=False), flush=True)
