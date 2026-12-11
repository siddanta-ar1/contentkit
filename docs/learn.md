# contentkit learn: train the studio on a reference library

The pipeline turns thousands of reference videos and posters into four things the studio uses on every job:

| Output | What it is | Used by |
|---|---|---|
| `priors.json` | Per format, the range strong references fall in: length, first cut, shot length, cut rate, on-beat cuts, text on the hook, faces, colours, flat-colour share, text area | the planner's brief; the notes on every render |
| `ranker.json` | Quality score 0–100, learned from your verdicts and engagement | lts-studio stage 5 (`learned_score` next to the existing score) |
| `index.npz` | Nearest references for any video or poster | "looks like these" in each score |
| `formats.json` | Formats discovered by clustering, ranked by quality, with exemplars | new templates and recipe cards |

Everything runs on the Mac and stays in `~/.contentkit/learn`. You can change that location with `CONTENTKIT_LEARN`.

## 1. Hand over the data

Put the data in folders. The **format** and the **verdict** are read from each file's path:

```
drop/
  kinetic-gift/good/*.mp4          ← format "kinetic-gift", judged good
  kinetic-gift/bad/*.mp4           ← judged bad (the ranker learns most from these two)
  ingredient-to-product/*.mp4      ← format only, no verdict yet
  festive-poster/good/*.jpg
  labels.csv                       ← optional, per file: file, verdict, format, license, url, views, likes
```

Ingest the folders, giving each one its licence:

```bash
contentkit learn ingest drop/ --license reference    # other people's work: measured, never used as a training image
contentkit learn ingest our-deliveries/ --license own    # our own work: may also train a generator
contentkit learn ingest ~/contentkit/research/ALL_REFERENCES.csv    # the 24k links
contentkit learn fetch --limit 200 --browser chrome     # download link-only rows (YouTube, Instagram)
```

## 2. Train

```bash
contentkit learn run --jobs 6
```

This one command does the whole cycle:
- Measures anything new (about 2 s per item with 6 workers; resumable).
- Trains the model.
- Evaluates it and writes `model/report.md`.
- Shows one random item for review.

You can also run each step on its own: `features`, `train`, `eval`, `review`.

**Checkpoint rule:** one random item per 100 measured. `learn review` shows it. Record your answer with:

```bash
contentkit learn label <id> good --note "why"
contentkit learn label <id> bad --note "why"
```

Verdicts count 5× an engagement number. Every verdict makes the ranker better.

## 3. Use

```bash
contentkit learn score out/reel.mp4                # 0–100, "strong <format> references are usually …", nearest refs
contentkit learn brief kinetic-gift                # the format's ranges and exemplars, for a planner or a person
contentkit learn formats --kind poster             # discovered formats, best first
contentkit learn export -o lora-set                # fine-tuning set: own / client / licensed only
```

lts-studio picks the model up automatically (`studio/app/learned.py`):
- The month planner gets the measured ranges.
- Every rendered reel gets `learned_score`, `learned_format` and up to 3 `LEARNED:` notes.
- With no model trained, nothing changes.

## How to read `report.md`

- **ranker AUC, human verdicts only**:
  - 0.5 means the ranker is guessing.
  - Above 0.75, it is useful for ranking a month's drafts.
  - Above 0.85, it can gate what gets delivered.
  - It needs 10+ verdicts, with both good and bad among them.
- **format recognised by nearest neighbours**: compare it with the chance rate printed next to it. If it is far above chance, the measurements capture what makes each format distinct.
- **good in the top 10%**: how often the ranker's top picks are actually good.

## What it does not do

It does not copy anyone's footage or designs. Third-party references are reduced to measurements, and those measurements guide timing, hooks, text and colour. Pictures for fine-tuning a generator come only from `own`, `client` or `licensed` items.

That matters for two reasons:
- Platform originality rules demote reposted material.
- Canva's and creators' terms don't allow training a generator on their content.
