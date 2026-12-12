"""Voice lab: speak a directed Nepali script with Swar, then score it.
usage: tts-venv/bin/python lab.py <script.txt> <out_dir> [job JSON overrides]
writes <out_dir>/vo.wav, result.json, score.json; prints a summary."""
import json, os, re, subprocess, sys, time
from pathlib import Path
CK = Path.home() / "contentkit" / "contentkit"
sys.path.insert(0, str(CK))
OVR = Path(__file__).resolve().parent / "ovr"
if os.environ.get("LAB_OVR") == "1":
    sys.path.insert(0, str(OVR))     # a candidate swar_worker.py under test
import numpy as np, soundfile as sf, librosa
import swar_worker as W, script_direction as D

script, out = Path(sys.argv[1]), Path(sys.argv[2]); out.mkdir(parents=True, exist_ok=True)
over = json.loads(sys.argv[3]) if len(sys.argv) > 3 else {}
text = script.read_text()
job = {"text": text, "out": str(out / "vo.wav"), "voice": "maya", "style": "warm", "takes": 4, **over}
W.CACHE.mkdir(parents=True, exist_ok=True)
t0 = time.time()
r = W.run(job)
r["wall"] = round(time.time() - t0, 1)
(out / "result.json").write_text(json.dumps(r, ensure_ascii=False, indent=1))

# ---- independent read-back: whisper large-v3-turbo (Nepali) vs the plain words
def norm(t):
    t = re.sub(r"[।?!.,:;\"'“”‘’()\-–—…*]", " ", t)
    return re.sub(r"\s+", "", t)
words = D.plain(text)
try:
    from faster_whisper import WhisperModel
    m = WhisperModel("mobiuslabsgmbh/faster-whisper-large-v3-turbo", device="cpu", compute_type="int8")
    segs, _ = m.transcribe(str(out / "vo.wav"), language="ne", beam_size=5, condition_on_previous_text=False, vad_filter=False)
    heard = " ".join(s.text for s in segs)
    wcer = W.char_err(norm(words), norm(heard))
except Exception as e:
    heard, wcer = f"whisper failed: {e}", None

# ---- signal: loudness, peaks, pace, melody, pauses
y, sr = sf.read(out / "vo.wav", dtype="float32")
y = y.mean(1) if y.ndim > 1 else y
lufs = None
p = subprocess.run(["ffmpeg", "-nostats", "-i", str(out / "vo.wav"), "-af", "ebur128=peak=true", "-f", "null", "-"],
                   capture_output=True, text=True)
mI = re.findall(r"I:\s+(-?[\d.]+) LUFS", p.stderr); mLRA = re.findall(r"LRA:\s+([\d.]+) LU", p.stderr)
lufs = float(mI[-1]) if mI else None; lra = float(mLRA[-1]) if mLRA else None
spans = librosa.effects.split(y, top_db=35, frame_length=1024, hop_length=256)
speech = sum(b - a for a, b in spans) / sr
gaps = [(spans[i + 1][0] - spans[i][1]) / sr for i in range(len(spans) - 1)]
akshara = len(re.findall(r"[\u0915-\u0939\u0905-\u0914](?!\u094d)", words))   # a consonant with virama joins the next     # consonants + independent vowels ~ syllables
hz, spread = W.f0_stats(out / "vo.wav")
rows = r["sentences"]
seg_lufs = []
score = {
    "seconds": r["seconds"], "wall": r["wall"], "kriti_err": r["error"],
    "whisper_cer": None if wcer is None else round(wcer, 3),
    "worst_err": max(x["err"] for x in rows),
    "emotion_hit": round(np.mean([x.get("sounds") == x["emotion"] or
                                   (x["emotion"] in ("warm", "inspiring", "story", "calm", "serious") and x.get("sounds") in ("neutral", "happy"))
                                   or (x["emotion"] in ("excited",) and x.get("sounds") == "happy")
                                   for x in rows]), 2),
    "emotion_score": round(float(np.mean([x.get("emotion_score", 0) for x in rows])), 3),
    "lufs": lufs, "lra": lra, "peak": round(float(np.abs(y).max()), 3),
    "syll_per_s": round(akshara / max(speech, 0.1), 2), "pitch_hz": round(hz, 1), "melody_st": round(spread, 2),
    "longest_gap": round(max(gaps), 2) if gaps else 0, "bank": r["bank"], "worker": W.__file__,
}
(out / "score.json").write_text(json.dumps({"score": score, "heard": heard, "sentences": rows}, ensure_ascii=False, indent=1))
print("SCORE", json.dumps(score, ensure_ascii=False))
for x in rows:
    print(f"  {x['emotion']:<10}{x['intensity']:<5g} err {100*x['err']:3.0f}%  sounds {x.get('sounds','?'):<10} "
          f"emo {x.get('emotion_score',0):+.2f}  takes {x['takes']}  {x['text'][:60]}")
    if x["err"] > 0.05:
        print(f"      heard: {x['heard'][:90]}")
print("WHISPER", heard[:400])
