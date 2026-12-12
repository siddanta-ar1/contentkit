# Voice lab: measuring and tuning the Swar voices

The harness behind the 2026-12-12 Nepali voice lab (findings: `docs/emotional-voice-scripts.md`, "Measured").
It speaks a directed script or single lines with Swar, then scores every take several independent ways, because
no single judge can be trusted on Nepali:

| Signal | Tool | Trust it for |
|---|---|---|
| Read-back error | Kriti (in `swar_worker`) + Whisper large-v3-turbo | accuracy; Whisper drops whole Nepali sentences, so read its transcript |
| Emotion | emotion2vec+ (the judge that picks takes) and SenseVoice (independent) | only when both agree; neither hears Nepali *sad* |
| Naturalness | torchaudio SQUIM (MOS, PESQ, SI-SDR) | regressions; it barely moves between good versions |
| Sadness | `sadx.py`: lower pitch, narrower melody, slower, quieter, falling end vs the same words read neutrally | language-agnostic sad shape, not whether a listener feels it |

Run everything on the Mac with the TTS environment (`contentkit tts --setup`), from a work folder such as
`~/contentkit/out/ne-voice-lab`. Outputs land in that folder (out/ is git-ignored).

```sh
PY=~/.contentkit/tts-venv/bin/python
export SSL_CERT_FILE=$($PY -c "import certifi; print(certifi.where())")   # python.org builds have no CA bundle
export PYTORCH_ENABLE_MPS_FALLBACK=1 TOKENIZERS_PARALLELISM=false PYTHONWARNINGS=ignore
L=~/contentkit/tools/voice_lab

$PY $L/lab.py $L/scripts/maya-final.txt r1 '{"takes": 6}'   # a whole script -> r1/vo.wav, result.json, score.json
$PY $L/evalx.py r1                                           # independent scores per sentence (CPU)
$PY $L/lineexp.py $L/plans/lines-maya.json x1                # one-line experiments (wording, cfg, pace)
$PY $L/evalfiles.py x1/lineexp.json                          # independent scores of each experiment's best take
$PY $L/lineexp.py $L/plans/sad-wording.json sad1 && $PY $L/sadscore.py   # sad wording x intensity, sadness index
$PY $L/sadref.py sad2 maya aarav-plain                       # sad reference clips chosen by acoustics
$PY $L/bankmos.py                                            # naturalness ceiling of every emotion-bank clip
$PY $L/profgrid.py                                           # what each part of aarav's profile costs
$PY $L/steer.py x3 happy 2,4,8 --no-baseline                 # EmoSteer-style activation steering (not adopted)
$PY $L/reel.py r1 $L/scripts/maya-final.txt && contentkit video r1/reel.yaml -o r1/reel.mp4   # test reel
python3 $L/segloud.py r1                                     # loudness of each sentence, voice and reel mix
```

Notes:
- `reel.py` builds the test reel for the made-up tea shop in `test-brand.yaml`; it expects its photos in
  `<work folder>/media` (`contentkit find image ... --use client --get N -o media`) and cuts scenes on the
  worker's sentence times, shifted by the voiceover's 0.3 s delay. `LAB_MUSIC` overrides the track.
- `LAB_OVR=1` puts `./ovr/swar_worker.py` (a candidate worker under test) ahead of the installed one.
- One synthesis process at a time on a 16 GB Mac: two in parallel each ran at half speed and filled swap.
  Scoring (`evalx`, `evalfiles`, `sadscore`, `bankmos`) is CPU-only and can run beside one.
- `sadscore.py` and `sadref.py` are written for the problem line of the tea-shop script; change their texts for
  another line.
