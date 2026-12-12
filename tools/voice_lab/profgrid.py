"""Which part of aarav's announcer profile costs naturalness? SQUIM MOS of preset pieces reshaped per setting."""
import sys
from pathlib import Path
import librosa, numpy as np
sys.argv = [sys.argv[0]]
import evalx as X
sys.path.insert(0, str(Path.home() / "contentkit" / "contentkit"))
import swar_worker as W
W.CACHE.mkdir(parents=True, exist_ok=True)
pieces = W.preset("aarav")[:3]
grid = [("raw", 0, 1.0, None, 1.0, "world"),
        ("pitch-3.4 world", -3.4, 1.0, None, 1.0, "world"), ("pitch-3.4 rubberband", -3.4, 1.0, None, 1.0, "rubberband"),
        ("pitch-1.5 world", -1.5, 1.0, None, 1.0, "world"), ("pitch-1.5 rubberband", -1.5, 1.0, None, 1.0, "rubberband"),
        ("melody x1.45", 0, 1.45, None, 1.0, "world"),
        ("tempo 0.74", 0, 1.0, None, 0.74, "world"), ("tempo 0.88", 0, 1.0, None, 0.88, "world"),
        ("deep EQ", 0, 1.0, "deep", 1.0, "world"),
        ("full profile (today)", -3.4, 1.45, "deep", 0.74, "world"),
        ("full profile, rubberband", -3.4, 1.45, "deep", 0.74, "rubberband"),
        ("mild: -1.5rb, x1.2, 0.88, no EQ", -1.5, 1.2, None, 0.88, "rubberband"),
        ("mild + deep EQ", -1.5, 1.2, "deep", 0.88, "rubberband")]
for name, shift, spread, tone, tempo, shaper in grid:
    ms, hz = [], []
    for pc in pieces:
        f = W.shape_prompt(pc, "aarav", shift, spread, shaper, tone, tempo, None)
        ms.append(X.squim(librosa.load(f, sr=16000)[0])["mos"]); hz.append(W.f0_stats(f)[0])
    print(f"GRID {name:<34} MOS {np.mean(ms):.2f}  ({' '.join(f'{m:.2f}' for m in ms)})  pitch {np.mean(hz):.0f} Hz", flush=True)
