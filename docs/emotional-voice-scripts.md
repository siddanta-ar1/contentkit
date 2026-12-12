# Writing voice scripts that carry feeling (Swar: maya, aarav)

The voice can only be as moving as the script lets it be. Two things decide how a line sounds:

1. **The reference it is spoken from.** F5-TTS (Swar) copies the delivery of a reference clip. contentkit keeps
   an *emotion bank* per voice (`contentkit tts --bank maya aarav`): for every emotion, a reference chosen by a
   speech-emotion judge from dozens of takes. A line tagged `[sad]` is spoken from the sad reference and a line
   tagged `[excited]` from the excited one, in the same voice.
2. **The words.** The model still reads the text: punctuation, interjections, sentence length and spoken
   particles change the melody. A sad reference reading a price list still sounds like a price list.

So: write the feeling into the words, *and* direct each line.

## Direction markup

```
[warm] नमस्ते साथीहरू, म माया।
[excited 1.3] आज एउटा *खास* कुरा ल्याएको छु!
[sad 0.7 slow] तर यो कथा सजिलो थिएन... धेरै रात जाग्राम बसेँ।
(pause 0.8)
[inspiring] अनि आज? हामी यहाँ छौँ।
```

| Mark | Does |
|---|---|
| `[emotion]` | this line and the ones after it, until the next tag |
| `[emotion 0.6]` | intensity 0.4 (a hint) .. 1 (as the bank speaks it) .. 1.6 (pushed: use rarely) |
| `[emotion slow]` | pace: `slow` 0.9x, `slower` 0.82x, `fast` 1.08x, `faster` 1.15x |
| `*word*` | emphasis: a breath before the word, the word lifted. **One per sentence**, on the word that carries the contrast |
| `...` / `…` | a dramatic beat (0.55 s), the sentence is split there |
| `(pause 1.2)` | an explicit pause in seconds |
| blank line | new paragraph: a longer pause |
| `# note` | a comment for the writer, not spoken |

Emotions: `neutral warm happy excited sad calm serious story urgent surprised angry worried inspiring`.

How strongly each one comes through (emotion2vec+ judge on the banks, maya, 2026-12-12): happy, excited,
surprised and warm are clear; calm, serious, story and inspiring are steady deliveries; **sad** works once the
reference is slowed and made breathy and falling; **worried** comes out as an anxious sadness; **urgent** as
energetic insistence. **angry could not be built** from the model-made presets: it stays an intense read. For
real anger (or any feeling to its full depth), enroll a consenting speaker reading that emotion
(`contentkit tts --enroll`): a real emotional recording beats every reshaped one.
Aliases work too: `proud`/`hopeful` → inspiring, `anxious`/`nervous` → worried, `grateful`/`friendly` → warm,
`shock`/`wow` → surprised.

Check a script before rendering it:

```
contentkit tts --check @script.txt          # each segment with its emotion, plus warnings
contentkit tts @script.txt --voice maya -o vo.wav
```

`--check` warns about a script that never changes emotion, five same-emotion sentences in a row, sentences over
22 words, more than two emphasised words in a sentence, and unknown tags. Captions and on-screen text must use
the words without markup: `contentkit.script_direction.plain(text)`.

## The arc: a reel is a small story

A flat script is the most common reason a voice "feels the same". Plan the turns before writing the lines.

| Beat (30 s reel) | Seconds | Emotion | What the line does |
|---|---|---|---|
| Hook | 0-3 | `surprised`, `worried` or `excited` | a question or a surprising fact, one short sentence |
| Problem | 3-8 | `sad` 0.6 (maya's `worried` bank is weak, see below) | the viewer's pain in their own words; quieter |
| Turn | 8-10 | `surprised` / `story` | "अनि..." / "तर एक दिन..." the moment things change |
| Solution | 10-20 | `excited`, `happy` | what it is, what it does; short punchy sentences |
| Proof | 20-25 | `warm` or `serious` | a number, a name, a place: steadier delivery = believable |
| Call to action | 25-30 | `inspiring` then `urgent` 0.7 | invite, then the one action; never shout the URL |

Rules of thumb:
- **Change emotion every 1-3 sentences.** Contrast is what the ear hears as feeling: excitement after a quiet
  worried line lands twice as hard as excitement after excitement.
- **Use intensity, not only emotion.** A business ad's "problem" is `sad 0.6`, not a funeral. A CTA is
  `urgent 0.6-0.8`. Keep 1.3+ for one peak moment.
- **Calm, serious and sad need room**: they get longer pauses automatically; do not cram words into them.

## Writing Nepali that sounds spoken

Write how people *talk*, not how notices are written.

| Instead of (written) | Write (spoken) | Why |
|---|---|---|
| सम्पर्क गर्न सकिनेछ। | अहिले नै फोन गर्नुहोस् न! | direct address and a particle carry warmth and push |
| यो सेवा उपलब्ध छ। | यो सेवा अब तपाईंको शहरमै! | a fragment with an exclamation has a melody |
| ग्राहकहरूको सन्तुष्टि उच्च रहेको छ। | ग्राहक खुसी छन्, साँच्चै खुसी। | repetition is emphasis the model hears |
| मूल्य रु. ५०० मात्र। | मूल्य? जम्मा पाँच सय रुपैयाँ! | question then answer = a natural rise and fall |

What gives each emotion something to hold on to:

- **Happy / excited**: interjections (वाह!, ओहो!, ल!, हेर्नुहोस् त!), exclamation marks, short sentences (4-9 words),
  repetition (पर्खनुहोस्, पर्खनुहोस्!).
- **Surprised**: a question followed by its answer (के? साँच्चै?), अरे!, रहेछ endings (राम्रो रहेछ!).
- **Warm**: second person with respect (हजुर, तपाईं), particles है / नि / न, thanks and belonging
  (आफ्नै घर, मनैदेखि).
- **Sad / worried**: past tense and absence (थियो, रहेन, हुनुहुन्न), soft endings without exclamation, ellipsis
  for the catch in the voice, questions with no answer (अब के गर्ने होला?).
- **Calm**: long flowing sentences with commas, sensory images (हावा, चिया, बिहान), no exclamation marks.
- **Serious**: plain statements, facts and numbers, full stops; no particles, no exclamations.
- **Story**: time openers (धेरै पहिले, एक दिन, अनि), names and places, a pause before the turn.
- **Inspiring**: "we" (हामी, गरौँ), future and possibility (सक्छौँ, हुनेछ), a short final line.
- **Urgent**: imperatives (छिटो!, अहिले नै!), deadlines (आज राति बाह्र बजेसम्म), short sentences.

Mechanics the voice depends on:
- **8-18 words per sentence.** Longer sentences lose the feeling halfway; split them. 1-3 word sentences are
  joined to the next one automatically (alone they come out rushed).
- **Punctuation is melody**: `?` rises, `!` lifts and energises, `।` falls and settles, `,` breathes, `...` holds.
- **Numbers and English**: write numbers as words when the reading matters (अठार, not १८) and brand names the
  way they are said (ओ एम एक्स ल्याब). English phrases can stay in Latin letters inside Nepali lines.
- **Emphasis**: one word, the one that carries the contrast or the number: `*अठार* प्रोजेक्ट`, not
  `*अठार प्रोजेक्ट सकियो*`.

## Example: the OMX Lab presenter script

Before (every line spoken the same way):

```
तपाईंको व्यवसायलाई आफ्नै सफ्टवेयर चाहिएको छ?
नमस्ते, हामी ओ एम एक्स ल्याब। चितवनको भरतपुरबाट हामी नेपालका लागि सफ्टवेयर बनाउँछौं।
वेबसाइट, मोबाइल एप, अनलाइन स्टोर, र थ्रीडी नक्सा।
अहिलेसम्म अठार प्रोजेक्ट सकियो: एघार ग्राहकका लागि, सात हाम्रै अनुसन्धान।
रेस्टुरेन्टका लागि हाम्रो के के खाने अहिले नै चलिरहेको छ।
के बनाउनु छ, भन्नुहोस्। हामी योजना, समय र मूल्यसहित जवाफ दिन्छौं।
ओ एम एक्स ल्याब डट कम डट एन पी।
```

After (same facts; directed, and the words loosened into speech):

```
# hook: a question the owner asks themselves
[surprised 0.8] तपाईंको व्यवसायलाई आफ्नै सफ्टवेयर चाहिएको छ?
[warm] नमस्ते! हामी ओ एम एक्स ल्याब। चितवनको भरतपुरबाट, नेपालका लागि सफ्टवेयर बनाउँछौँ।
# the list builds: each item a little lift, the last one held
[excited 0.9] वेबसाइट, मोबाइल एप, अनलाइन स्टोर... र थ्रीडी नक्सा!
# proof: steady, the number emphasised
[inspiring] अहिलेसम्म *अठार* प्रोजेक्ट सकियो: एघार ग्राहकका लागि, सात हाम्रै अनुसन्धान।
[happy] रेस्टुरेन्टका लागि हाम्रो के के खाने, अहिले नै चलिरहेको छ।
# CTA: invite warmly, then the address, firm but not shouted
[warm] के बनाउनु छ, भन्नुहोस् न। हामी योजना, समय र मूल्यसहित जवाफ दिन्छौँ।
[urgent 0.6] ओ एम एक्स ल्याब डट कम डट एन पी।
```

## Measured: the Nepali voice lab (2026-12-12)

Seven rounds on one 35 s reel script (maya, emotion banks), plus one-line experiments. Every take was scored by
Kriti read-back, Whisper large-v3-turbo read-back, the emotion2vec+ judge that picks takes, and, independently,
SenseVoice (emotion), SQUIM (predicted naturalness MOS, PESQ, SI-SDR) and pitch/energy measures.

| What | Result |
|---|---|
| Every take for emotional lines (no early stop at two perfect read-backs) | sad +0.04 -> +0.73, happy -0.13 -> +0.60 judged emotion, read-back error unchanged; now the default (`CONTENTKIT_EXPLORE=0` turns it off) |
| An interjection opening the line (`वाह!`) | flat excited line -> upbeat by **both** judges (emotion2vec surprised +0.74, SenseVoice happy), 3.9% error |
| `[excited]` tag alone on a list of nouns | neutral in 6 of 6 takes: tags cannot add feeling the words do not carry |
| Global `speed` 0.92 / 0.88 | pace barely moved (F5 copies the reference's rate), excited and happy lines went neutral: do not slow the whole script |
| Time-stretching the bank reference for `slow` lines | better alone (sad 0.85x: emotion +0.84, MOS 4.46), worse in the full script (MOS 3.87 at 0.9x and 0.82x): not adopted |
| cfg 3.0 | no effect on emotion (Swar's own tests: cfg 1.5-2.5, NFE 64, sway -0.5 no gain either) |
| Activation steering (EmoSteer-style) from the neutral reference | unit vector x4: emotion2vec happy +0.71 at 2.6% error, but a *narrower* melody and SenseVoice not happy (the judge is fooled, the voice is not livelier); x8 breaks the speech. Not adopted |
| Naturalness across all rounds | SQUIM 4.36-4.39 for every version: none of the changes cost realism |

How far to trust the judges: emotion2vec+ and SenseVoice agree on 38-75% of lines. Neither ever hears Nepali
*sad* reliably (Swar's authors saw the same on real recordings: sad 0.16, fear 0.08). Whisper drops whole
sentences in Nepali (its error doubles when it does); read its transcript, not only the number. Use both emotion
judges and agree with a listener before believing an emotion score.

What still limits the voice is the reference: maya's bank pieces are model-made, `worried` and `angry` scored
about 0 when the bank was built and `story` / `inspiring` 0.35-0.40. Real emotional recordings from a consenting
speaker (`contentkit tts --enroll`) are the next real gain.

**Sad lines.** Measured with an acoustic sadness index (lower, narrower, slower, quieter, falling vs the same words
read neutrally; `tools/voice_lab/sadx.py`), because neither judge hears Nepali sad:
- Swar takes the feeling from the reference clip, not the words: sad sentences spoken from a calm or neutral clip
  barely move. Sad intensity 1.0 is no sadder than 0.6.
- Write sad lines as falling statements, not questions. "…कहाँ पाउने होला?" was heard as sad in 1-2 of 4 takes;
  "हरेक बिहान अफिसको हतार, चिया नपिई नै निस्कनु पर्थ्यो।" in 4 of 4, at the same accuracy and naturalness.
- The male voice cannot sound sad yet. aarav's announcer profile (pitch -3.4, tempo 0.74, deep EQ) costs about
  1.6 naturalness points (SQUIM MOS 4.31 raw, 2.68 with the profile; every part of it costs on its own), and no
  aarav reference clip is sad. A real sad reading from a consenting male speaker is the fix.

## For script writers (people and models)

When a model writes a voiceover, ask for the direction in the same pass (lts-studio's writer prompt does):
"Tag each line with one of these emotions and an optional intensity; change the emotion at least every three
sentences following hook → problem → turn → solution → proof → CTA; one `*emphasis*` per sentence at most;
write spoken Nepali with interjections and particles; 8-18 words per sentence." Then run `--check` on it.
