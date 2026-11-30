"""Edit a talking-head video by editing its transcript.

    contentkit textcut talk.mp4             transcribe -> talk.transcript.txt (one sentence a line)
    (delete words, sentences or whole lines in that file; don't add or reword anything)
    contentkit textcut talk.mp4 --apply     cut the video to the words that are left
    contentkit textcut talk.mp4 --fillers   no editing: just drop um / uh / erm ... and long pauses

The edited text is matched back to the timed words with a sequence diff, so punctuation, case
and line breaks don't matter, and a word typed by mistake is ignored (and reported), never invented.
Kept words become ranges; a gap longer than --max-gap between two kept words is closed up,
so deleting a sentence also deletes the pause around it. Transcripts are cached beside the
video (see captions.transcribe), so --apply never re-transcribes.
"""
import difflib
import re
from pathlib import Path

from . import ff
from .audio import cut_report, render_keeps
from .captions import transcribe, write_srt

FILLERS = {"um", "umm", "uh", "uhh", "uhm", "erm", "er", "ah", "ahh", "hmm", "hm", "mm", "mmm", "eh"}
HEADER = ("# contentkit textcut: delete words, sentences or whole lines to cut them from the video.\n"
          "# Don't add or reword words (added text is ignored). Lines starting with # are ignored.\n"
          "# Then run: contentkit textcut {name} --apply\n")


def norm(word):
    return re.sub(r"[^\w']+", "", word.lower())


def transcript_path(video):
    video = Path(video)
    return video.with_name(video.stem + ".transcript.txt")


def words_of(video, model="small", language=None):
    words = transcribe(video, model, language)
    if not words:
        raise SystemExit("textcut needs faster-whisper (pip install 'contentkit[captions]') to time the words.")
    return words


def write_transcript(video, words, per_line=14):
    """One sentence per line (or a break every `per_line` words), so whole lines are easy to delete."""
    lines, cur = [], []
    for _, _, w in words:
        cur.append(w)
        if w[-1:] in ".?!" or len(cur) >= per_line:
            lines.append(" ".join(cur))
            cur = []
    if cur:
        lines.append(" ".join(cur))
    out = transcript_path(video)
    out.write_text(HEADER.format(name=Path(video).name) + "\n".join(lines) + "\n", encoding="utf-8")
    return out


def kept_indices(words, edited_text):
    """Indices of `words` still present in `edited_text`, plus the edited tokens that matched nothing."""
    body = "\n".join(l for l in edited_text.splitlines() if not l.lstrip().startswith("#"))
    edited = [t for t in (norm(x) for x in body.split()) if t]
    original = [norm(w) for _, _, w in words]
    sm = difflib.SequenceMatcher(None, original, edited, autojunk=False)
    keep, extra = [], []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            keep.extend(range(i1, i2))
        elif tag in ("replace", "insert"):
            extra.extend(edited[j1:j2])
    return keep, extra


def ranges(words, keep, total, pad=0.08, max_gap=0.6):
    """Kept word indices -> [(start, end)]: neighbours closer than max_gap merge into one range."""
    out = []  # [start, end, first_index, last_index]
    for i in keep:
        s, e = words[i][0], words[i][1]
        if out and s - out[-1][1] <= max_gap and i - 1 == out[-1][3]:
            out[-1][1], out[-1][3] = e, i
        else:
            out.append([s, e, i, i])
    # pad, but never into a neighbouring word: a deleted word must not leak back in through the pad
    spans = []
    for s, e, i0, i1 in out:
        lo = words[i0 - 1][1] if i0 > 0 else 0.0
        hi = words[i1 + 1][0] if i1 + 1 < len(words) else total
        spans.append((max(s - pad, lo, 0.0), min(e + pad, hi, total)))
    merged = []
    for a, b in spans:
        if merged and a <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(b, merged[-1][1]))
        else:
            merged.append((a, b))
    return merged


def retime(words, keep, spans):
    """Kept words on the new timeline (for the SRT of the cut)."""
    out, offset, k = [], 0.0, 0
    kept = [words[i] for i in keep]
    for a, b in spans:
        while k < len(kept) and kept[k][0] < b:
            s, e, w = kept[k]
            if s >= a - 1e-6:
                out.append((round(s - a + offset, 3), round(min(e, b) - a + offset, 3), w))
            k += 1
        offset += b - a
    return out


def run(video, apply=False, fillers=False, output=None, model="small", language=None, pad=0.08, max_gap=0.6,
        punch=1.0, srt=False, log=print):
    video = Path(video).resolve()
    words = words_of(video, model, language)
    tpath = transcript_path(video)
    if not apply and not fillers:
        out = write_transcript(video, words)
        log(f"{len(words)} words -> {out}\nEdit it, then: contentkit textcut {video.name} --apply")
        return {"transcript": str(out), "words": len(words)}
    if apply:
        if not tpath.exists():
            raise SystemExit(f"No {tpath.name} yet: run `contentkit textcut {video.name}` first, then edit it.")
        keep, extra = kept_indices(words, tpath.read_text(encoding="utf-8"))
        if extra:
            log(f"ignored {len(extra)} word(s) not in the recording: {' '.join(extra[:12])}"
                + (" ..." if len(extra) > 12 else ""))
    else:
        keep, extra = list(range(len(words))), []
    dropped_fillers = 0
    if fillers:
        before = len(keep)
        keep = [i for i in keep if norm(words[i][2]) not in FILLERS]
        dropped_fillers = before - len(keep)
    if not keep:
        raise SystemExit("Nothing left to keep: the edited transcript is empty.")
    total = ff.duration(video)
    spans = ranges(words, keep, total, pad, max_gap)
    out = Path(output) if output else video.with_name(video.stem + "_textcut" + video.suffix)
    render_keeps(video, out, spans, punch)
    report = cut_report(video, out, spans, total, words_total=len(words), words_kept=len(keep),
                        fillers_removed=dropped_fillers, ignored_words=extra)
    if srt:
        report["srt"] = str(write_srt(retime(words, keep, spans), out.with_suffix(".srt")))
    log(f"kept {len(keep)}/{len(words)} words in {len(spans)} segments"
        + (f", {dropped_fillers} fillers out" if fillers else "")
        + f"; removed {report['removed_s']:.1f}s of {total:.1f}s -> {out}")
    return report
