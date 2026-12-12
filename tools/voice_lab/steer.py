"""Shell 2: EmoSteer-style activation steering on Swar (F5-TTS DiT), simplified and measured.
Vectors: mean block-input activation (conditional CFG branch, generated frames, all flow steps) with an emotion-bank
reference minus with the neutral-bank reference, over held-out sentences. Steering: x <- renorm(x + alpha * u) on the
conditional branch's generated frames at layers 0,5,10,15,20, speaking from the NEUTRAL reference (the accurate one).
usage: tts-venv python steer.py <out_dir> <emotion,...>"""
import json, sys
from pathlib import Path
import soundfile as sf, torch
from common import W, E, takes, summary
out, emos = Path(sys.argv[1]), sys.argv[2].split(",")
ALPHAS = [float(a) for a in (sys.argv[3] if len(sys.argv) > 3 else "2,4,8").split(",")]
out.mkdir(parents=True, exist_ok=True)
VOICE, LAYERS = "maya", [0, 5, 10, 15, 20]
m = W.f5(False)
blocks = m.ema_model.transformer.transformer_blocks
st = {"mode": None, "ref": 0, "acc": {}, "vec": {}, "alpha": 0.0}

def hook(l):
    def pre(mod, args, kwargs):
        x = args[0]
        r = st["ref"]
        if st["mode"] == "capture":
            st["acc"].setdefault(l, []).append(x[0, r:].detach().float().mean(0).cpu())
        elif st["mode"] == "steer" and st["alpha"]:
            v = st["vec"][l].to(x.device, x.dtype)
            x = x.clone()
            g = x[0, r:]
            n0 = g.norm(dim=-1, keepdim=True)
            g2 = g + st["alpha"] * v
            x[0, r:] = g2 * (n0 / g2.norm(dim=-1, keepdim=True).clamp_min(1e-6))
            return (x, *args[1:]), kwargs
    return pre
for l in LAYERS:
    blocks[l].register_forward_pre_hook(hook(l), with_kwargs=True)

def ref_frames(piece):
    return int(min(sf.info(piece["wav"]).duration, 12.0) * 24000 / 256) + 2

CAPTURE = ["आज हामी नयाँ सेवा सुरु गर्दैछौँ, सबैलाई निम्तो छ।", "हाम्रो पसल बिहान सात बजेदेखि खुला हुन्छ।",
           "यो किताबले मेरो सोच्ने तरिका नै बदलिदियो।", "भोलि बिहान हामी पोखरा जाँदैछौँ, तपाईं पनि आउनुहोस्।",
           "यस पटक पनि हाम्रो टिमले राम्रो काम गर्‍यो।", "घरमै बसेर अर्डर गर्नुहोस्, हामी ढोकासम्म ल्याइदिन्छौँ।"]

def mean_acts(piece, tag):
    st["acc"], st["mode"], st["ref"] = {}, "capture", ref_frames(piece)
    takes(CAPTURE[0], "neutral", n=1, piece=piece, work=out / "cap" / tag / "0")   # warm-up shapes nothing new
    st["acc"] = {}
    for i, t in enumerate(CAPTURE):
        takes(t, "neutral", n=1, piece=piece, work=out / "cap" / tag / str(i))
    st["mode"] = None
    return {l: torch.stack(v).mean(0) for l, v in st["acc"].items()}

neutral = E.bank_piece(VOICE, "neutral")
mu_n = mean_acts(neutral, "neutral")
TESTS = {"excited": ("चुस्की चिया घर! इलामको ताजा पत्ती, घरकै दूध, र अदुवाको मीठो बास्ना।", "excited"),
         "happy": ("यो हप्ता, दुईवटा चिया किन्नुस्, सेल रोटी बिल्कुलै फ्री!", "happy"),
         "sad": ("तर अफिसको हतारमा, राम्रो चिया कहाँ पाउने होला?", "sad")}
rows = []
for emo in emos:
    mu_e = mean_acts(E.bank_piece(VOICE, emo), emo)
    raw = {l: (mu_e[l] - mu_n[l]) for l in LAYERS}
    # paper-faithful: unit direction (Eq. 1 normalises), alpha in units of activation norm ~ |x| per token
    st["vec"] = {l: raw[l] / raw[l].norm().clamp_min(1e-6) for l in LAYERS}
    import sys as _s
    print("VEC", emo, {l: (round(float(raw[l].norm()), 2), round(float(mu_n[l].norm()), 2)) for l in LAYERS},
          file=_s.stderr, flush=True)
    text, e = TESTS[emo]
    # baseline A: today's method (the emotion's own bank reference), no steering
    st["mode"] = None
    if "--no-baseline" not in sys.argv:
        r = summary(f"{emo}/bankref", takes(text, e, n=4, work=out / emo / "bankref"), e); rows.append(r)
        print("STEER", json.dumps(r, ensure_ascii=False), flush=True)
    for a in ALPHAS:
        st["mode"], st["alpha"], st["ref"] = "steer", a, ref_frames(neutral)
        r = summary(f"{emo}/neutral+steer{a:g}", takes(text, e, n=4, piece=neutral, work=out / emo / f"a{a:g}"), e)
        rows.append(r)
        print("STEER", json.dumps(r, ensure_ascii=False), flush=True)
    st["mode"] = None
    (out / "steer.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1))
