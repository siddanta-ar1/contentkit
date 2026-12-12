"""Sadness measured from acoustics, relative to the speaker's own neutral voice (language-agnostic; emotion judges
do not hear Nepali sad). Sad speech: lower pitch, narrower melody, slower, quieter, falling at the end.
sad_index > 0 means sadder than neutral; each part is in standard units so none dominates."""
import numpy as np, librosa, re

def feats(path, text=None):
    y, sr = librosa.load(str(path), sr=16000)
    f0, vf, _ = librosa.pyin(y, fmin=60, fmax=450, sr=sr, frame_length=1024, hop_length=160)
    v = f0[vf] if vf.any() else np.array([np.nan])
    st = 12 * np.log2(v / 100.0)
    spans = librosa.effects.split(y, top_db=35)
    speech = max(sum(b - a for a, b in spans) / sr, 0.1)
    rms = librosa.feature.rms(y=y, hop_length=160)[0]
    loud = 20 * np.log10(np.percentile(rms[rms > 1e-4], 75) + 1e-9) if (rms > 1e-4).any() else -60
    voiced_t = np.where(vf)[0]
    tail = st[-max(5, len(st) // 4):] if len(st) > 8 else st
    slope = np.polyfit(np.arange(len(tail)), tail, 1)[0] * 100 if len(tail) > 3 else 0.0   # st per second
    syl = len(re.findall(r"[क-हअ-औ](?!्)", text)) if text else None
    return {"pitch_st": float(np.nanmedian(st)), "range_st": float(np.nanpercentile(st, 90) - np.nanpercentile(st, 10)),
            "rate": (syl / speech) if syl else None, "loud_db": float(loud), "end_slope": float(slope)}

def sad_index(f, n):
    """f: take's features, n: the speaker's neutral features (same text if possible)."""
    parts = {"lower": (n["pitch_st"] - f["pitch_st"]) / 2.0,          # 2 st lower = 1 unit
             "narrower": (n["range_st"] - f["range_st"]) / 2.0,
             "quieter": (n["loud_db"] - f["loud_db"]) / 3.0,
             "falling": (-f["end_slope"]) / 6.0}
    if f.get("rate") and n.get("rate"):
        parts["slower"] = (n["rate"] - f["rate"]) / (0.15 * n["rate"])  # 15% slower = 1 unit
    return round(float(np.mean(list(parts.values()))), 3), {k: round(v, 2) for k, v in parts.items()}
