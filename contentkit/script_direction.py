"""Directed voice scripts: the emotion, intensity, pace, emphasis and pauses of every line, written in the script.

A plain script still works (every line takes the job's style). Direction is added inline:

    [warm] नमस्ते साथीहरू, म माया।
    [excited 1.3] आज एउटा *खास* कुरा ल्याएको छु!
    [sad slow] तर यो कथा सजिलो थिएन... धेरै रात जाग्राम बसेँ।
    (pause 0.8)
    [inspiring] अनि आज? हामी यहाँ छौँ।

  [emotion]            from here on, until the next tag (a tag on its own line applies to the lines after it)
  [emotion 0.6]        intensity: 0.4 (a hint of it) .. 1 (as the bank speaks it) .. 1.6 (pushed)
  [emotion slow|fast]  pace: slow = 0.9x, slower = 0.82x, fast = 1.08x, faster = 1.15x
  *word*               emphasis: a breath of space before the word and the word lifted (louder)
  ...  or  …           a dramatic beat: the sentence is split there with a 0.55 s pause
  (pause 1.2)          an explicit pause in seconds, also written [pause 1.2]
  # a comment          ignored; a blank line starts a new paragraph (a longer pause)

Emotions: neutral warm happy excited sad calm serious story urgent surprised angry worried inspiring
(plus aliases such as proud, hopeful, anxious, shock, grateful: swar_emotion.ALIASES).

parse(text) -> [Segment dict]; check(text) -> warnings a writer should fix before rendering.
Pure Python, no dependencies: imported by contentkit, by swar_worker in the TTS env and by lts-studio.
"""
import re

EMOTIONS = ("neutral", "warm", "happy", "excited", "sad", "calm", "serious", "story", "urgent", "surprised", "angry",
            "worried", "inspiring")
ALIASES = {"joy": "happy", "joyful": "happy", "glad": "happy", "hype": "excited", "energetic": "excited",
           "thrilled": "excited", "grief": "sad", "sorrow": "sad", "emotional": "sad", "soft": "calm",
           "gentle": "calm", "soothing": "calm", "peaceful": "calm", "grave": "serious", "formal": "serious",
           "news": "neutral", "plain": "neutral", "narrate": "story", "narration": "story", "storytelling": "story",
           "hurry": "urgent", "shock": "surprised", "wow": "surprised", "amazed": "surprised", "mad": "angry",
           "frustrated": "angry", "anxious": "worried", "fear": "worried", "scared": "worried", "nervous": "worried",
           "proud": "inspiring", "hopeful": "inspiring", "motivational": "inspiring", "friendly": "warm",
           "caring": "warm", "grateful": "warm", "thankful": "warm"}
PACE = {"slow": 0.9, "slower": 0.82, "fast": 1.08, "faster": 1.15, "normal": 1.0}
BEAT = 0.55
MIN_I, MAX_I = 0.4, 1.6

_TAG = re.compile(r"\[([^\]]*)\]|\((pause|रोक)\s*([0-9.]+)?\s*s?\)", re.I)
_END = re.compile(r"(?:[^।?!.]|\.(?=[^\s.]))+[।?!.]*")   # a '.' inside a word (kkkhane.com, 2.5) does not end it


def emotion_of(word):
    w = word.strip().lower()
    w = ALIASES.get(w, w)
    return w if w in EMOTIONS else None


def _tag(body, state):
    """Apply one [ ... ] tag to the running state; returns a pause in seconds if the tag is a pause."""
    words = [w for w in re.split(r"[\s,;/]+", body.strip()) if w]
    if words and words[0].lower() in ("pause", "beat", "रोक"):
        try:
            return float(words[1]) if len(words) > 1 else BEAT
        except ValueError:
            return BEAT
    unknown = []
    for w in words:
        e = emotion_of(w)
        if e:
            state["emotion"], state["intensity"], state["pace"] = e, 1.0, 1.0
        elif w.lower() in PACE:
            state["pace"] = PACE[w.lower()]
        elif re.fullmatch(r"[0-9]*\.?[0-9]+", w):
            state["intensity"] = max(MIN_I, min(MAX_I, float(w)))
        else:
            unknown.append(w)
    if unknown:
        state.setdefault("unknown", []).extend(unknown)
    return None


def _letters(t):
    return len(re.sub(r"[\W_]", "", t))


def parse(text, emotion="neutral", intensity=1.0, pace=1.0):
    """The script as spoken segments: [{text, emotion, intensity, pace, emphasis, pause, para}].
    `text` has the markup removed; `emphasis` lists the emphasised words (as written in `text`); `pause` is the
    pause after the segment in seconds when the script sets one (else None: the voice picks it from punctuation,
    paragraph and emotion); `para` is the paragraph index."""
    state = {"emotion": emotion_of(emotion) or "neutral", "intensity": intensity, "pace": pace}
    segs, para, pending_para = [], 0, False

    def add(chunk, pause=None):
        chunk = re.sub(r"\s+", " ", chunk).strip()
        if not re.sub(r"[\s।?!.,*…]", "", chunk):
            if pause is not None and segs:
                segs[-1]["pause"] = (segs[-1]["pause"] or 0) + pause
            return
        emph = re.findall(r"\*([^*]+)\*", chunk)
        plain = chunk.replace("*", "")
        segs.append({"text": plain, "emotion": state["emotion"], "intensity": state["intensity"],
                     "pace": state["pace"], "emphasis": [e.strip() for e in emph if e.strip()],
                     "pause": pause, "para": para})

    for line in text.split("\n"):
        if line.strip().startswith("#"):
            continue
        if not line.strip():
            pending_para = True
            continue
        if pending_para and segs:
            para += 1
        pending_para = False
        pos, buf = 0, ""
        pieces = []          # (text, pause_after) between tags, in order
        for m in _TAG.finditer(line):
            buf += line[pos:m.start()]
            pos = m.end()
            if m.group(1) is not None:
                st = dict(state)
                p = _tag(m.group(1), st)
                if p is not None:
                    pieces.append((buf, p))
                    buf = ""
                else:
                    pieces.append((buf, None))
                    buf = ""
                    pieces.append(("\0TAG", st))
            else:
                pieces.append((buf, float(m.group(3) or BEAT)))
                buf = ""
        pieces.append((buf + line[pos:], None))
        for chunk, extra in pieces:
            if chunk == "\0TAG":
                unknown = extra.pop("unknown", None)
                state.update(extra)
                if unknown:
                    state.setdefault("unknown", []).extend(unknown)
                continue
            # dramatic beats split the chunk, then sentence ends
            beats = re.split(r"\s*(?:\.\.\.+|…)\s*", chunk)
            for bi, b in enumerate(beats):
                last = bi == len(beats) - 1
                sents = [s for s in _END.findall(b) if s.strip(" ।?!.")] or ([b] if b.strip() else [])
                if not sents and last and extra is not None:      # a pause on its own: it follows the last segment
                    add("", extra)
                for si, sent in enumerate(sents):
                    end_of_piece = si == len(sents) - 1
                    if end_of_piece and not last:
                        add(sent, BEAT)
                    elif end_of_piece and last:
                        add(sent, extra)
                    else:
                        add(sent)
    # 1-3 word fragments alone come out rushed and off-voice: join them to the next segment of the same direction
    out = []
    i = 0
    while i < len(segs):
        s = segs[i]
        nxt = segs[i + 1] if i + 1 < len(segs) else None
        if nxt and _letters(s["text"]) < 12 and s["pause"] is None and s["para"] == nxt["para"] and \
                (s["emotion"], s["intensity"], s["pace"]) == (nxt["emotion"], nxt["intensity"], nxt["pace"]):
            nxt["text"] = s["text"] + " " + nxt["text"]
            nxt["emphasis"] = s["emphasis"] + nxt["emphasis"]
        else:
            out.append(s)
        i += 1
    for s in out:
        s.pop("unknown", None)
    return out


def plain(text):
    """The words only (markup removed): for captions, word timing and on-screen text."""
    return " ".join(s["text"] for s in parse(text))


def check(text, emotion="neutral"):
    """Warnings for a writer: unknown tags, monotone stretches, overlong sentences, too much emphasis."""
    warn = []
    st = {"emotion": emotion_of(emotion) or "neutral", "intensity": 1.0, "pace": 1.0}
    for m in re.finditer(r"\[([^\]]*)\]", text):
        s = dict(st)
        if _tag(m.group(1), s) is None and s.get("unknown"):
            warn.append(f"unknown direction [{m.group(1)}]: use an emotion ({', '.join(EMOTIONS)}), "
                        f"a number 0.4-1.6, slow/fast, or pause N")
    segs = parse(text, emotion)
    if not segs:
        return ["the script is empty"]
    if len({s["emotion"] for s in segs}) == 1 and len(segs) >= 4:
        warn.append(f"all {len(segs)} sentences are {segs[0]['emotion']}: a script that moves (curious -> warm -> "
                    f"excited -> inspiring) keeps people listening; tag the turns")
    run = 1
    for a, b in zip(segs, segs[1:]):
        run = run + 1 if a["emotion"] == b["emotion"] else 1
        if run == 5:
            warn.append(f"5 sentences in a row are {b['emotion']} from {b['text'][:30]!r}: vary the intensity or add a turn")
    for s in segs:
        words = len(s["text"].split())
        if words > 22:
            warn.append(f"{words} words in one sentence ({s['text'][:30]!r}...): split it, a voice keeps feeling "
                        f"for about 8-18 words")
        if len(s["emphasis"]) > 2:
            warn.append(f"{len(s['emphasis'])} emphasised words in {s['text'][:30]!r}: one per sentence lands, "
                        f"three cancel out")
        for e in s["emphasis"]:
            if len(e.split()) > 3:
                warn.append(f"emphasis on a long phrase *{e[:30]}*: emphasise the one word that carries it")
    return warn


def has_direction(text):
    """True when the text carries direction markup."""
    t = text or ""
    return bool(re.search(r"\[[^\]]*\]|\((?:pause|रोक)\s*[0-9.]*\s*s?\)", t, re.I)
                or re.search(r"\*[^*\s][^*]*\*", t))


# --- auto direction: an emotional arc for a plain script -----------------------------------------------------------

UPBEAT = {"neutral", "warm", "happy", "excited", "story", "inspiring", "urgent", "surprised"}
_CUES = {
    "worried": r"समस्या|गाह्रो|चिन्ता|दुःख|दुख|पीडा|झन्झट|थाकेको|हैरान|डर|घाटा|बिग्रि|problem|tired|worr|struggl|"
               r"stress|hard to|difficult|losing|missing|fail",
    "warm": r"धन्यवाद|आभार|माया|परिवार|आफ्नै|स्वागत|हजुर|नमस्ते|नमस्कार|thank|love|family|welcome|grateful|care|"
            r"hello|namaste",
    "number": r"\d|(?<![ऀ-ॿ])(?:दुई|तीन|चार|पाँच|सात|आठ|दस|एघार|बाह्र|पन्ध्र|अठार|बीस|पचास|सय|हजार|लाख|करोड|"
              r"प्रतिशत)(?![ऀ-ॿ])|\b(?:hundred|thousand|million|percent|twenty|fifty)\b",
    "urgent": r"आज मात्र|अन्तिम|छिटो|नछुटाउ|सीमित|बाँकी|today only|last chance|hurry|limited|ends (today|tonight)|"
              r"only \w+ left|don'?t miss",
    "cta": r"गर्नुहोस्|गर्नुस्|आउनुहोस्|सम्पर्क|फोन|भेट्नुहोस्|अर्डर|बुक|डट कम|डट एन पी|\.com|\.np|call|visit|"
           r"order|book|dm|message us|link|download|try it|sign up|join",
}


def auto_direct(text, base="neutral"):
    """A plain script with direction added: an arc around the reel's `base` emotion, from cues each sentence
    already carries. A question hook opens surprised, exclamations lift, problem words go worried, thanks go
    warm, the call to action closes inspiring (urgent when it names a deadline), and runs of the same emotion
    alternate their intensity so no two neighbours sound identical. A script that already has direction, or a
    sombre base (sad, calm, serious, worried, angry), keeps its own: only intensity moves."""
    if has_direction(text):
        return text
    base = emotion_of(base) or "neutral"
    segs = parse(text, base)
    if len(segs) < 2:
        return text
    up = base in UPBEAT
    out = []
    n = len(segs)
    for i, s in enumerate(segs):
        t = s["text"]
        low = t.lower()
        e, k = base, 1.0
        if up:
            end = t.rstrip()[-1:]
            if i == 0 and end == "?":
                e, k = "surprised", 0.8
            elif i == 0 and end == "!":
                e, k = "excited", 0.9
            elif re.search(_CUES["worried"], low):
                e, k = "worried", 0.7
            elif i == n - 1 and re.search(_CUES["urgent"], low):
                e, k = "urgent", 0.75
            elif i == n - 1 and re.search(_CUES["cta"], low):
                e, k = "inspiring", 0.9
            elif re.search(_CUES["warm"], low):
                e, k = "warm", 1.0
            elif t.count(",") + t.count("،") >= 2 and end != "?":     # a list builds
                e, k = "excited", 0.9
            elif re.search(_CUES["number"], low):                    # proof: steadier is more believable
                e, k = "warm", 0.9
            elif end == "!" and base not in ("excited", "urgent"):
                e, k = "excited", 0.85
            elif end == "?":
                e, k = "surprised", 0.7
        out.append([e, k, s])
    # alternate intensity inside runs of one emotion (0.9 / 1.1), so neighbours differ
    for i in range(1, n):
        if out[i][0] == out[i - 1][0] and out[i][1] == out[i - 1][1]:
            out[i][1] = round(out[i][1] * (1.12 if i % 2 else 0.9), 2)
    lines, para = [], 0
    for e, k, s in out:
        if s["para"] != para:
            lines.append("")
            para = s["para"]
        tag = f"[{e}{'' if abs(k - 1) < 0.01 else f' {k:g}'}{'' if s['pace'] == 1 else ' slow' if s['pace'] < 1 else ' fast'}]"
        lines.append(f"{tag} {s['text']}" + (f" (pause {s['pause']:g})" if s["pause"] is not None else ""))
    return "\n".join(lines)


# --- ElevenLabs v3 ------------------------------------------------------------------------------------------------
# v3 reads free-form audio tags in square brackets, CAPS as emphasis and "..." as a beat. These tags are the ones
# that reliably change delivery; others ([sarcastic], [curious], [mischievously]) work too and pass through as written.
V3_TAGS = {"excited": "lifted, faster, smiling energy (hooks, reveals, offers)",
           "shouting": "full voice: one short line at most (a CTA punch), never a whole paragraph",
           "whispers": "close, breathy secret (\"here's the thing...\"); keep it to a few words",
           "sighs": "an audible sigh before the line: relief, tired, \"finally\"",
           "laughs": "a light laugh; [chuckles] is smaller", "exhales": "a breath out, a reset between ideas",
           "sad": "softer, slower, lower", "angry": "hard consonants, clipped", "happily": "bright and warm",
           "warmly": "friendly, close", "calmly": "even and unhurried", "nervously": "hesitant, quicker breath",
           "surprised": "pitch up on the key word", "curious": "rising, questioning"}
EMOTION_V3 = {"warm": "warmly", "happy": "happily", "excited": "excited", "sad": "sad", "calm": "calmly",
              "urgent": "excited", "surprised": "surprised", "angry": "angry", "worried": "nervously",
              "inspiring": "excited", "serious": "calmly"}


def to_v3(text):
    """A directed script ([excited 1.3] lines, *emphasis*, (pause 0.8)) as ElevenLabs v3 text: emotions become v3 tags
    (pushed excited/angry -> [shouting], quiet calm -> [whispers]), *word* -> WORD, pauses -> "...". Native v3 tags
    ([sighs], [whispers] ...) are kept as written; comments are dropped."""
    def tag(m):
        if m.group(1) is None:
            return "..."
        words = [w for w in re.split(r"[\s,;/]+", m.group(1).strip()) if w]
        if not words or words[0].lower() in ("pause", "beat", "रोक"):
            return "..."
        if emotion_of(words[0]) is None:   # not ours: a native v3 tag
            return m.group(0)
        e = emotion_of(words[0])
        k = next((float(w) for w in words[1:] if re.fullmatch(r"[0-9]*\.?[0-9]+", w)), 1.0)
        if e in ("excited", "angry", "urgent") and k >= 1.4:
            return "[shouting]"
        if e == "calm" and k <= 0.6:
            return "[whispers]"
        return f"[{EMOTION_V3[e]}]" if e in EMOTION_V3 else ""
    lines = [ln for ln in text.split("\n") if not ln.strip().startswith("#")]
    out = _TAG.sub(tag, "\n".join(lines))
    out = re.sub(r"\*([^*]+)\*", lambda m: m.group(1).upper(), out)
    return re.sub(r"[ \t]+", " ", out).strip()
