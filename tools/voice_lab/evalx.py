"""Independent evaluation (not the judge that picks takes): SenseVoice emotion tag, SQUIM naturalness (MOS) and
signal quality (STOI/PESQ/SI-SDR estimates), and language-agnostic prosody per sentence.
usage: tts-venv python evalx.py <round_dir> [<round_dir> ...]  -> <round_dir>/evalx.json, prints a table.
CPU only, so it can run beside synthesis."""
import json, re, sys, urllib.request
from pathlib import Path
import numpy as np, librosa, torch, torchaudio
torch.set_num_threads(4)
LAB = Path(__file__).resolve().parent
REF = Path.home() / ".contentkit" / "cache" / "squim_ref.wav"   # clean human speech (SQUIM's non-matching reference)
REF.parent.mkdir(parents=True, exist_ok=True)
if not REF.exists():
    urllib.request.urlretrieve("https://download.pytorch.org/torchaudio/tutorial-assets/"
                               "Lab41-SRI-VOiCES-src-sp0307-ch127535-sg0042.wav", REF)
from torchaudio.pipelines import SQUIM_OBJECTIVE, SQUIM_SUBJECTIVE
obj, subj = SQUIM_OBJECTIVE.get_model().eval(), SQUIM_SUBJECTIVE.get_model().eval()
ref16 = torch.tensor(librosa.load(str(REF), sr=16000)[0])[None]
from funasr import AutoModel
sv = AutoModel(model="FunAudioLLM/SenseVoiceSmall", hub="hf", disable_update=True, device="cpu")

def squim(w):
    x = torch.tensor(w)[None]
    with torch.no_grad():
        stoi, pesq, sisdr = obj(x)
        r = ref16[:, : max(x.shape[1], 16000 * 3)]
        mos = subj(x, r)
    return {"mos": round(float(mos), 2), "stoi": round(float(stoi), 3), "pesq": round(float(pesq), 2),
            "sisdr": round(float(sisdr), 1)}

def emotion(path):
    import tempfile, soundfile as _sf
    w16 = librosa.load(str(path), sr=16000)[0]          # SenseVoice needs 16 kHz; Swar writes 24 kHz
    with tempfile.NamedTemporaryFile(suffix=".wav") as tf:
        _sf.write(tf.name, w16, 16000)
        r = sv.generate(input=tf.name, language="auto", use_itn=False)
    t = r[0]["text"] if r else ""
    tags = re.findall(r"<\|([A-Z_]+)\|>", t)
    emo = next((x for x in tags if x in ("HAPPY", "SAD", "ANGRY", "NEUTRAL", "FEARFUL", "DISGUSTED", "SURPRISED",
                                         "EMO_UNKNOWN")), "?")
    return emo.lower()

def prosody(w, sr=16000):
    f0, vf, _ = librosa.pyin(w, fmin=70, fmax=500, sr=sr, frame_length=1024)
    f0 = f0[vf] if vf.any() else np.array([np.nan])
    st = 12 * np.log2(f0 / np.nanmedian(f0))
    rms = librosa.feature.rms(y=w)[0]
    return {"f0": round(float(np.nanmedian(f0)), 1), "range_st": round(float(np.nanpercentile(st, 95) - np.nanpercentile(st, 5)), 2),
            "energy_var": round(float(np.std(20 * np.log10(rms[rms > 1e-3] + 1e-9))), 2)}

def cut(y, sr, n):
    spans = librosa.effects.split(y, top_db=35, frame_length=1024, hop_length=256)
    gaps = [((spans[i][1] + spans[i + 1][0]) // 2, spans[i + 1][0] - spans[i][1]) for i in range(len(spans) - 1)]
    cuts = sorted(c for c, g in sorted(gaps, key=lambda x: -x[1])[: n - 1])
    b = [0, *cuts, len(y)]
    return [y[b[i]:b[i + 1]] for i in range(len(b) - 1)]

import soundfile as sf
for rd in map(Path, sys.argv[1:]):
    res = json.loads((rd / "result.json").read_text())
    rows = res["sentences"]
    y = librosa.load(str(rd / "vo.wav"), sr=16000)[0]
    whole = squim(y)
    if all("start" in r for r in rows):     # the worker's own sentence times (exact)
        parts = [y[int(r["start"] * 16000): int(r["end"] * 16000)] for r in rows]
    else:
        parts = cut(y, 16000, len(rows))
    out = []
    for k, (row, w) in enumerate(zip(rows, parts)):
        p = rd / f"seg{k:02d}.wav"
        sf.write(p, w, 16000)
        out.append({"emotion": row["emotion"], "judge": row.get("sounds"), "sensevoice": emotion(p), **squim(w),
                    **prosody(w), "text": row["text"][:40]})
    (rd / "evalx.json").write_text(json.dumps({"whole": whole, "lines": out}, ensure_ascii=False, indent=1))
    agree = np.mean([(o["judge"] or "") == o["sensevoice"] for o in out])
    print(f"EVAL {rd.name} whole {whole}  judge/sensevoice agree {agree:.2f}  mean line MOS "
          f"{np.mean([o['mos'] for o in out]):.2f}")
    for o in out:
        print(f"   {o['emotion']:<10} judge {str(o['judge']):<9} sensevoice {o['sensevoice']:<9} MOS {o['mos']:.2f} "
              f"range {o['range_st']:5.2f}st energy_sd {o['energy_var']:4.1f}  {o['text']}")
