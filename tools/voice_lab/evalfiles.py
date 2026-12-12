"""Independent check of chosen takes: SenseVoice emotion + SQUIM MOS + pitch range, for each exp's best take.
usage: tts-venv python evalfiles.py <exp.json> [...]   (lineexp.json / steer.json rows with best_file)"""
import json, sys
from pathlib import Path
import librosa
sys.argv, files = [sys.argv[0]], sys.argv[1:]
import evalx as X        # loads the models (its own loop sees no round dirs)
for f in files:
    for r in json.loads(Path(f).read_text()):
        w = librosa.load(r["best_file"], sr=16000)[0]
        q, p = X.squim(w), X.prosody(w)
        print(f"FILE {r['exp']:<26} judge {r['best_heard_as']:<10} emo {r['best_emo']:+.2f} err {r['best_err']:.3f} | "
              f"sensevoice {X.emotion(r['best_file']):<11} MOS {q['mos']:.2f} range {p['range_st']:5.2f}st", flush=True)
