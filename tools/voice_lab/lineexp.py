"""Shell 1: one-line experiments (wording, cfg, pace on bank references).
usage: tts-venv python lineexp.py <plan.json> <out_dir>   plan: [{"tag", "text", "emotion", ...takes() kwargs}]"""
import json, sys
from pathlib import Path
from common import takes, summary
plan, out = json.loads(Path(sys.argv[1]).read_text()), Path(sys.argv[2])
rows = []
for e in plan:
    tag = e.pop("tag")
    c = takes(work=out / tag, **e)
    r = summary(tag, c, e["emotion"])
    r["cands"] = [{"file": x["file"], "err": x["err"], "emo": x["emo_score"], "heard_as": x["heard_as"]} for x in c]
    r["text"] = e["text"]; r["voice"] = e.get("voice", "maya"); r["emotion"] = e["emotion"]
    rows.append(r)
    print("LINE", json.dumps({k: v for k, v in r.items() if k != "cands"}, ensure_ascii=False), flush=True)
    (out / "lineexp.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1))
