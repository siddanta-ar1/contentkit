"""contentkit learn <action>: see contentkit/learn/__init__.py for the pipeline."""
import json

ACTIONS = ["status", "ingest", "fetch", "features", "train", "eval", "score", "brief", "formats", "review", "label", "export", "run"]


def add_args(s):
    s.add_argument("action", choices=ACTIONS)
    s.add_argument("target", nargs="*", help="ingest: folder or CSV · score: file · brief: format · label: id good|bad")
    s.add_argument("--format", help="ingest: format for every file · score: compare against this format")
    s.add_argument("--kind", default="video", choices=["video", "poster"], help="brief/formats: video or poster")
    s.add_argument("--license", default="reference", help="ingest: own | client | licensed | reference (default)")
    s.add_argument("--platform", default="", help="ingest: where the files came from")
    s.add_argument("--jobs", type=int, default=2, help="features: parallel workers")
    s.add_argument("--limit", type=int, default=50, help="fetch: downloads this run")
    s.add_argument("--browser", help="fetch: browser login for Instagram")
    s.add_argument("--note", default="", help="label: why")
    s.add_argument("--json", action="store_true", help="score: print JSON")
    s.add_argument("-o", "--output", help="export: folder")


def main(a):
    from . import data, model, use, features
    act, t = a.action, a.target
    if act == "status":
        print(use.status())
    elif act == "ingest":
        if not t:
            raise SystemExit("ingest needs a folder or a CSV")
        for x in t:
            data.ingest_csv(x) if x.lower().endswith(".csv") else data.ingest_folder(x, a.format, a.license, a.platform)
    elif act == "fetch":
        data.fetch(a.limit, browser=a.browser)
    elif act == "features":
        errs = features.run(data.manifest(), a.jobs)
        for i, e in list(errs.items())[:10]:
            print(f"  {i}: {e}")
    elif act == "train":
        model.train()
    elif act == "eval":
        model.evaluate()
    elif act == "run":                      # the whole offline loop, resumable
        errs = features.run(data.manifest(), a.jobs)
        print(f"{len(errs)} failed to measure") if errs else None
        model.train()
        model.evaluate()
        _review(data, 100)
    elif act == "score":
        if not t:
            raise SystemExit("score needs a file")
        r = use.score(t[0], a.format)
        if a.json:
            print(json.dumps(r, indent=2, ensure_ascii=False))
        else:
            print(f"{r['score']}/100  ·  {r['kind']} · compared with '{r['format']}' ({r['format_n']} references)")
            for n in r["notes"]:
                print(f"  IMPROVE: {n['note']}")
            print("  nearest references:")
            for n in r["nearest"]:
                print(f"    {n['format']:<28} {n['ref']}")
    elif act == "brief":
        print(use.brief(t[0] if t else a.format or "*", a.kind))
    elif act == "formats":
        m = model.load_model() or {}
        for f in m.get("formats", {}).get(a.kind, []):
            print(f"#{f['cluster']:<3} {f['size']:>5} items  quality {f['mean_quality']:.2f}  {f['looks_like']}")
            print(f"      labelled: {', '.join(f'{k} ({n})' for k, n in f['labels'])}")
            print(f"      e.g. {f['exemplars'][0]}")
    elif act == "review":
        _review(data, 100)
    elif act == "label":
        if len(t) != 2:
            raise SystemExit("label <id> good|bad")
        data.add_label(t[0], {"fine": "good", "not-fine": "bad"}.get(t[1], t[1]), a.note, by="review")
        print(f"{t[0]}: {t[1]}")
    elif act == "export":
        use.export(a.output or "learn-export")


def _review(data, every):
    item, due = data.pick_for_review(every)
    if not item:
        print("review: nothing unlabelled")
        return
    print(f"review ({max(due, 0)} checkpoints due, one per {every} measured):")
    print(f"  {item['id']}  {item.get('format')}  {item.get('url') or item.get('path')}")
    print(f"  then: contentkit learn label {item['id']} good|bad --note \"why\"")
