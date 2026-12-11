"""contentkit learn: data handling, targets, training, evaluation and the export licence gate.
Features are written directly (no ffmpeg), so this runs in seconds:  .venv/bin/python -m pytest tests -q"""
import json

import numpy as np
import pytest
from PIL import Image


@pytest.fixture()
def lab(tmp_path, monkeypatch):
    monkeypatch.setenv("CONTENTKIT_LEARN", str(tmp_path / "learn"))
    from contentkit.learn import data, features, model
    return tmp_path, data, features, model


def test_metric_and_ids(lab):
    _, data, *_ = lab
    assert data.parse_metric("12,345 views") == (12345.0, "views")
    assert data.parse_metric("4.5K likes") == (4500.0, "likes")
    assert data.parse_metric("") == (None, None)
    a = data.url_id("https://www.youtube.com/watch?v=abcdefghijk&t=3")
    assert a == data.url_id("https://youtube.com/shorts/abcdefghijk")
    assert data.url_id("https://www.instagram.com/someone/reel/DgX7_Q2pYcQ/") == data.url_id("https://www.instagram.com/p/DgX7_Q2pYcQ")


def _fake(data, features, n=40, seed=0):
    """Two formats; 'fast' items are mostly good, and fast cutting is what separates them."""
    rng = np.random.default_rng(seed)
    rows = []
    for i in range(n):
        fast = i % 2 == 0
        num = {k: float(rng.normal()) for k in features.KEYS["video"]}
        num["cuts_per_10s"] = float(rng.normal(10 if fast else 2, 1))
        num["avg_shot"] = float(rng.normal(0.8 if fast else 3, 0.2))
        r = {"id": f"v{i}", "path": "", "url": f"https://example.com/{i}", "kind": "video",
             "format": "fast" if fast else "slow", "license": "reference", "tier": "curated",
             "metric": None, "platform": "YouTube"}
        rows.append(r)
        p = features.item_path(r["id"])
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"kind": "video", "num": num, "palette": [["#112233", 0.5]], "text": ""}))
        good = (fast and rng.random() < 0.9) or (not fast and rng.random() < 0.1)
        data.add_label(r["id"], "good" if good else "bad")
    data.save_manifest(rows)
    return rows


def test_targets_prefer_human_verdicts(lab):
    _, data, features, model = lab
    rows = _fake(data, features, n=10)
    y, w = model.targets(rows)
    assert set(np.unique(y)) <= {0.0, 1.0} and (w == 5).all()


def test_train_eval_learns_the_signal(lab):
    root, data, features, model = lab
    _fake(data, features)
    model.train(log=lambda *_: None)
    m = model.load_model()
    assert "fast" in m["priors"]["video"] and "slow" in m["priors"]["video"]
    top = dict(m["ranker"]["video"]["weights"])
    assert top["cuts_per_10s"] > 0                       # learned that fast cutting is the good signal
    lines = model.evaluate(log=lambda *_: None)
    auc_line = next(l for l in lines if "human verdicts only" in l)
    assert float(auc_line.rsplit(":", 1)[1]) > 0.75
    assert (root / "learn" / "model" / "report.md").exists()


def test_export_only_licensed(lab):
    root, data, features, model = lab
    rows = []
    for i, lic in enumerate(["own", "client", "reference", "licensed"]):
        p = root / f"p{i}.jpg"
        Image.new("RGB", (40, 60), (i * 40, 10, 10)).save(p)
        rows.append({"id": f"p{i}", "path": str(p), "kind": "poster", "license": lic, "format": "x"})
    data.save_manifest(rows)
    data.add_label("p1", "bad")
    from contentkit.learn import use
    n = use.export(root / "out", log=lambda *_: None)
    caps = [json.loads(l) for l in (root / "out" / "captions.jsonl").read_text().splitlines()]
    assert n == 2 and {c["license"] for c in caps} == {"own", "licensed"}   # reference never, judged-bad never


def test_ingest_folder_reads_format_and_verdict(lab):
    root, data, *_ = lab
    d = root / "drop" / "kinetic-gift" / "good"
    d.mkdir(parents=True)
    Image.new("RGB", (40, 60), "red").save(d / "a.jpg")
    Image.new("RGB", (40, 60), "red").save(d / "a-copy.jpg")      # same bytes: one item
    data.ingest_folder(root / "drop", license="own", log=lambda *_: None)
    rows = data.manifest()
    assert len(rows) == 1 and rows[0]["format"] == "kinetic-gift" and rows[0]["license"] == "own"
    assert data.labels()[rows[0]["id"]]["verdict"] == "good"
