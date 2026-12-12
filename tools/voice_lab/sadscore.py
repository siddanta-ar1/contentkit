"""Shell 3 (CPU): every take of the sad line experiments, scored for sadness (acoustics, vs the same words read
neutrally), naturalness (SQUIM) and SenseVoice. Also the reel's own sad lines from rounds 4 and 7."""
import json, sys
from pathlib import Path
import numpy as np
sys.argv = [sys.argv[0]]
import evalx as X, sadx, librosa
rows = json.loads(Path("sad1/lineexp.json").read_text())
neutral = {}
for r in rows:
    if r["emotion"] == "neutral":
        fs = [sadx.feats(c["file"], r["text"]) for c in r["cands"]]
        neutral[r["text"]] = {k: (float(np.mean([f[k] for f in fs])) if fs[0][k] is not None else None) for k in fs[0]}
def score(path, text):
    idx, parts = sadx.sad_index(sadx.feats(path, text), neutral[text])
    return idx, parts, X.squim(librosa.load(str(path), sr=16000)[0])["mos"], X.emotion(path)
for r in rows:
    if r["emotion"] == "neutral":
        continue
    out = []
    for c in r["cands"]:
        idx, parts, m, sv = score(c["file"], r["text"])
        out.append((idx, m, c["err"], c["heard_as"], sv, parts, c["file"]))
    good = [o for o in out if o[2] <= 0.08 and o[1] >= 4.2]
    best = max(good or out, key=lambda o: o[0])
    print(f"SAD {r['exp']:<10} mean sad {np.mean([o[0] for o in out]):+.2f}  best sad {best[0]:+.2f} MOS {best[1]:.2f} "
          f"err {best[2]:.3f} e2v {best[3]:<8} sensevoice {best[4]:<11} {best[5]}", flush=True)
q = "तर अफिसको हतारमा, राम्रो चिया कहाँ पाउने होला?"
for rd in ("r4", "r7"):
    idx, parts, m, sv = score(f"{rd}/seg01.wav", q)
    print(f"REEL {rd} sad line: sad {idx:+.2f} MOS {m:.2f} sensevoice {sv} {parts}", flush=True)
