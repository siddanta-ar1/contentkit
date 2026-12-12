"""Shell 2: new sad reference clips chosen by acoustics (sadx), not by emotion2vec, from unprocessed clips.
For each voice: sad sentences spoken from several starting clips (no reshaping), each take scored for read-back,
SQUIM naturalness and the sadness index against the voice's own neutral reading of the same sentence. The best
clip (accurate, natural, saddest) then speaks the reel's problem line.
usage: tts-venv python sadref.py <out_dir> <voice> [<voice> ...]"""
import json, sys
from pathlib import Path
import librosa, torch
from common import W, E
import sadx
from torchaudio.pipelines import SQUIM_SUBJECTIVE
LAB = Path(__file__).resolve().parent
subj = SQUIM_SUBJECTIVE.get_model().eval()
ref16 = torch.tensor(librosa.load(str(Path.home() / ".contentkit" / "cache" / "squim_ref.wav"), sr=16000)[0])[None]   # evalx downloads it

def mos(f):
    x = torch.tensor(librosa.load(str(f), sr=16000)[0])[None]
    with torch.no_grad():
        return round(float(subj(x, ref16[:, : max(x.shape[1], 48000)])), 2)

out, voices = Path(sys.argv[1]), sys.argv[2:]


def tf(text, voice, s, n, work, piece):
    work.mkdir(parents=True, exist_ok=True)       # takes_for writes into work/ but does not make it
    return W.takes_for(text, voice, s, n, work, piece=piece, explore=True)
TEXTS = E.EMOTIONS["sad"]["texts"]
LINES = ["तर अफिसको हतारमा, राम्रो चिया कहाँ पाउने होला?", "तर अफिसको हतारमा, राम्रो चिया त कहिल्यै पाइँदैनथ्यो।"]
report = {}
for voice in voices:
    s = W.settings({"voice": voice, "style": "neutral"})
    s.update({"tone": None, "tempo": 1.0, "pitch": 0.0, "range": 1.0, "quality": {}})   # no processing at all
    starts = []
    for emo in ("sad", "calm", "neutral"):
        bp = E.bank_piece(voice, emo)
        if bp and emo != "sad" or (bp and voice == "maya"):
            starts.append((f"bank-{emo}", bp))
    if not starts:      # no bank: the preset's two calmest pieces, untouched
        starts = [(f"preset-{i}", {**pc, "bank": True}) for i, pc in enumerate(W.pick_pieces(W.preset(voice), "calm", 2))]
    neutral_piece = starts[-1][1]
    cands = []
    for ti, text in enumerate(TEXTS):
        base = tf(text, voice, s, 1, out / voice / f"n{ti}", neutral_piece)
        nf = sadx.feats(base[0]["file"], text)
        for name, pc in starts:
            for c in tf(text, voice, s, 2, out / voice / f"{name}_{ti}", pc):
                f = sadx.feats(c["file"], text)
                idx, parts = sadx.sad_index(f, nf)
                c.update({"start": name, "text": text, "mos": mos(c["file"]), "sad": idx, "parts": parts,
                          "err": round(c["err"], 3)})
                cands.append(c)
                print("CAND", voice, name, ti, f"err {c['err']:.3f} mos {c['mos']:.2f} sad {idx:+.2f}", parts, flush=True)
    ok = [c for c in cands if c["err"] <= 0.08 and c["mos"] >= 4.2] or sorted(cands, key=lambda c: -c["mos"])[:3]
    best = max(ok, key=lambda c: c["sad"])
    piece = {"wav": best["file"], "text": best["text"], "speed": 1.0, "bank": True}
    print("BEST", voice, json.dumps({k: best[k] for k in ("start", "err", "mos", "sad", "parts", "file")}, ensure_ascii=False), flush=True)
    # the problem line from the new clip, both wordings
    for li, line in enumerate(LINES):
        takes = tf(line, voice, s, 4, out / voice / f"line{li}", piece)
        nb = tf(line, voice, s, 1, out / voice / f"line{li}_neutral", neutral_piece)
        nf = sadx.feats(nb[0]["file"], line)
        for c in takes:
            idx, parts = sadx.sad_index(sadx.feats(c["file"], line), nf)
            print("LINE", voice, li, f"err {c['err']:.3f} mos {mos(c['file']):.2f} sad {idx:+.2f}", parts, c["file"], flush=True)
    report[voice] = {"best": best, "cands": cands}
    (out / "sadref.json").write_text(json.dumps(report, ensure_ascii=False, indent=1, default=str))
