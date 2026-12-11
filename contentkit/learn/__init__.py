"""Learn what good content looks like from a reference library, and use it on every render.

    ingest ─► features ─► train ─► eval            (offline, on the Mac, resumable)
                             │
                             ├─ priors.json     what each format looks like (shot length, hook, cut rate, text, colour)
                             ├─ ranker.json     quality score 0-100, learned from your verdicts + engagement
                             ├─ index.npz       nearest references for any video or poster
                             └─ formats.json    formats discovered by clustering, with exemplars
                             │
    score <file>  ─► score + "this format usually ..." notes + nearest references   (lts-studio stage 5)
    brief <format> ─► the format's numbers and exemplars, for the planner           (lts-studio stage 2)
    review / label ─► one random item per 100 for a human verdict: the strongest training signal

What is learned is measurements, not pictures: third-party references (license "reference") are only
measured and indexed. `export` builds a generative fine-tuning set from own / client / licensed items only.

Data lives in $CONTENTKIT_LEARN (default ~/.contentkit/learn), so it stays on the machine that runs it.
Lay data out as <folder>/<format>/[good|bad]/<files> and `contentkit learn ingest <folder>` picks up
format and verdict from the path.
"""
import os
from pathlib import Path


def root():
    return Path(os.environ.get("CONTENTKIT_LEARN", Path.home() / ".contentkit" / "learn")).expanduser()
