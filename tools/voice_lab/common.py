"""Shared bits for the line experiments: worker import (a candidate swar_worker.py in ./ovr with LAB_OVR=1),
per-take scoring."""
import json, os, sys, time
from pathlib import Path
LAB = Path(__file__).resolve().parent
sys.path.insert(0, str(Path.home() / "contentkit" / "contentkit"))
if os.environ.get("LAB_OVR") == "1":
    sys.path.insert(0, str(LAB / "ovr"))
import swar_worker as W, swar_emotion as E, script_direction as D
W.CACHE.mkdir(parents=True, exist_ok=True)

def takes(text, emotion, intensity=1.0, pace=1.0, n=4, piece=None, voice="maya", work=None, seed0=0, tweak=None):
    """n takes of one line, each with Kriti read-back error and the emotion2vec judge's score. Returns rows."""
    seg = {"emotion": emotion, "intensity": intensity, "pace": pace}
    bp = piece if piece is not None else E.bank_piece(voice, emotion)
    s = W.segment_settings({"voice": voice}, voice, seg, bp)
    if tweak:
        s.update(tweak)
    work.mkdir(parents=True, exist_ok=True)
    cands = W.takes_for(text, voice, s, n, work, piece=bp, seed0=seed0, explore=True)
    base = E.bank(voice).get("_base")
    for c in cands:
        c["emo_score"], info = E.score(c["file"], emotion, base)
        c.update(info)
        c["emo_score"] = round(c["emo_score"], 3)
        c["err"] = round(c["err"], 3)
    return cands

def summary(tag, cands, emotion):
    acc = [c for c in cands if c["err"] <= min(x["err"] for x in cands) + 0.03]
    best = max(acc, key=lambda c: c["emo_score"])
    import numpy as _np
    pitch = W.f0_stats(best["file"])[0]
    return {"exp": tag, "pitch_hz": round(float(pitch), 1), "n": len(cands), "best_err": best["err"], "best_emo": best["emo_score"],
            "best_heard_as": best["heard_as"], "mean_err": round(sum(c["err"] for c in cands) / len(cands), 3),
            "mean_emo": round(sum(c["emo_score"] for c in cands) / len(cands), 3),
            "hit_rate": round(sum(c["heard_as"] == emotion or (emotion == "excited" and c["heard_as"] == "happy")
                                  for c in cands) / len(cands), 2), "best_file": best["file"]}
