"""Build the test reel recipe from a lab round: scenes cut on the sentence boundaries of vo.wav.
usage: contentkit-venv python reel.py <round_dir> <script.txt>  -> <round_dir>/reel.yaml"""
import json, os, sys
from pathlib import Path
import librosa, numpy as np, yaml
sys.path.insert(0, str(Path.home() / "contentkit" / "contentkit"))
import script_direction as D

rd, script = Path(sys.argv[1]), Path(sys.argv[2])
lab = rd.parent
y, sr = librosa.load(str(rd / "vo.wav"), sr=None)
spans = librosa.effects.split(y, top_db=35, frame_length=1024, hop_length=256)
gaps = [((spans[i][1] + spans[i + 1][0]) / 2 / sr, (spans[i + 1][0] - spans[i][1]) / sr) for i in range(len(spans) - 1)]
segs = D.parse(script.read_text())
n = len(segs)
res = json.loads((rd / "result.json").read_text())["sentences"]
if all("start" in r for r in res):        # cut halfway through the pause after each sentence (worker's own times)
    cuts = [(res[i]["end"] + res[i + 1]["start"]) / 2 for i in range(len(res) - 1)]
else:
    cuts = sorted(t for t, g in sorted(gaps, key=lambda x: -x[1])[: n - 1])     # the n-1 longest pauses
total = len(y) / sr
DELAY = 0.3                 # contentkit starts the voiceover 0.3 s in (voiceover.delay): picture cuts follow it
bounds = [0.0, *[c + DELAY for c in cuts], total + DELAY]
dur = [round(bounds[i + 1] - bounds[i], 2) for i in range(n)]
M = lambda s: str(lab / "media" / s)
scene_for = [   # one per sentence
    {"image": M("how-about-a-cup-of-heavenly-chai-this-su-4959b718ee.jpg"), "move": "in", "focus": [0.5, 0.5],
     "title": "बिहानको पहिलो *चुस्की*?"},
    {"image": M("mist-over-the-himalayas-and-pokhara-lake-fae2fb0b9c.jpg"), "move": "right", "look": "film"},
    {"image": M("phewa-lake-in-pokhara-acbcf998d4.jpg"), "move": "left", "kicker": "लेकसाइड, पोखरा"},
    {"image": M("masala-chai-1a2c16e27f.jpg"), "move": "in", "title": "चुस्की *चिया* घर"},
    {"layout": "stat", "stat": "३००+", "label": "हरेक बिहान आउने *साथीहरू*", "source": "चुस्की चिया घर, लेकसाइड"},
    {"image": M("tawa-sel-roti-6c670c4902.jpg"), "move": "in", "title": "दुई कप चिया, सेलरोटी *फ्री*"},
    {"image": M("handmade-sel-roti-in-nepal-1-4f6441760a.jpg"), "move": "up"},
    {"layout": "announce", "title": "आजै *आउनुहोस्*", "label": "यो हप्ता मात्र", "date": "शुक्रबारसम्म"},
]
scenes = []
for i, d in enumerate(dur):
    sc = dict(scene_for[min(i, len(scene_for) - 1)])
    sc["duration"] = d
    scenes.append(sc)
recipe = {
    "brand": str(Path(__file__).resolve().parent / "test-brand.yaml"), "format": "reel",
    "voiceover": {"file": str(rd / "vo.wav"), "text": D.plain(script.read_text()), "exact": True, "clean": False},
    "music": {"file": os.environ.get("LAB_MUSIC", str(Path.home() / "lts-studio/studio/shared/music/library/mixkit-866.mp3")),
              "volume": 0.22},
    "captions": {"style": "pop"}, "progress": False, "scenes": scenes,
}
(rd / "reel.yaml").write_text(yaml.safe_dump(recipe, allow_unicode=True, sort_keys=False))
print(json.dumps({"durations": dur, "total": round(total, 2)}))
