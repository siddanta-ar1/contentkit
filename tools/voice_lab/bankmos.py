"""Naturalness (SQUIM MOS) and pitch of every emotion-bank reference: the ceiling each emotion's lines can reach."""
import sys, json
from pathlib import Path
import librosa
sys.argv = [sys.argv[0]]
import evalx as X
B = Path.home() / ".contentkit" / "voices" / "banks"
for v in ("maya", "aarav"):
    d = json.loads((B / v / "bank.json").read_text())
    row = []
    for emo, x in d.items():
        if not isinstance(x, dict) or "wav" not in x:
            continue
        w = librosa.load(x["wav"], sr=16000)[0]
        row.append((emo, X.squim(w)["mos"], round(x.get("hz") or 0), round(x["score"], 2)))
    print("BANK", v, " ".join(f"{e}:{m:.2f}@{h}Hz(emo{s:+.2f})" for e, m, h, s in row), flush=True)
pres = Path.home() / ".contentkit" / "voices" / "swar" / "presets"
for v in ("maya", "aarav"):
    ms = [X.squim(librosa.load(str(p), sr=16000)[0])["mos"] for p in sorted((pres / v / "pieces").glob("*.wav"))[:6]]
    print("PRESET", v, [round(m, 2) for m in ms], flush=True)
