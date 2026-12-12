import json, subprocess, re, sys
rd = sys.argv[1]
rows = json.load(open(f"{rd}/result.json"))["sentences"]
def lufs(src, a, b):
    p = subprocess.run(["ffmpeg", "-nostats", "-ss", f"{a}", "-to", f"{b}", "-i", src, "-af", "ebur128", "-f", "null", "-"],
                       capture_output=True, text=True)
    m = re.findall(r"I:\s+(-?[\d.]+) LUFS", p.stderr)
    return float(m[-1]) if m else float("nan")
for r in rows:
    vo = lufs(f"{rd}/vo.wav", r["start"], r["end"])
    mix = lufs(f"{rd}/reel-v2.mp4", r["start"] + 0.3, r["end"] + 0.3)
    print(f"{r['emotion']:<10} voice {vo:6.1f} LUFS | reel mix {mix:6.1f} | {r['text'][:30]}")
