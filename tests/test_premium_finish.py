"""Premium type, voice polish/direction, enhance and delivery QA (offline: fonts are bundled ones, fal is mocked)."""
import json
import subprocess

import numpy as np
import pytest
from PIL import Image

from contentkit import audio, elements, enhance, ff, premium, qa
from contentkit.brand import load_brand
from contentkit.script_direction import to_v3


@pytest.fixture(autouse=True)
def offline_fonts(monkeypatch):   # Poppins/Mukta come from Fontsource; tests use the bundled faces
    monkeypatch.setitem(premium.PAIRING, "hero", "Inter Display:black")
    monkeypatch.setitem(premium.PAIRING, "ui", "Inter Display:semibold")


def _clip(path, size="1920x1080", secs=2, tone=True):
    args = ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=s={size}:r=30:d={secs}"]
    if tone:
        args += ["-f", "lavfi", "-i", f"sine=f=440:d={secs}", "-shortest"]
    subprocess.run(args + ["-c:v", "libx264", "-pix_fmt", "yuv420p", str(path)], check=True)
    return path


@pytest.mark.parametrize("etype", premium.TYPES)
def test_premium_elements_draw_and_tuck(etype):
    brand = load_brand({"preset": "fresh"})
    e = {"type": etype, "text": "a *taste of*\nkathmandu" if etype == "hero" else "modern *Asian* food",
         "style": "gold", "num": "01"}
    img = elements.draw(e, 1080, 1920, brand)
    assert img.mode == "RGBA" and img.getbbox() and (img.width <= 1080)
    if etype != "hero":
        return
    # the per-letter rule: a subject over a sliver of the word tucks it, one over whole letters keeps it in front
    mask = np.zeros((1920, 1080), np.float32)
    mask[:, 300:303] = 1
    tucked = premium.tuck(img, 18, 500, mask)
    assert tucked is not None and np.asarray(tucked)[..., 3].sum() < np.asarray(img)[..., 3].sum()
    mask[:, 300:700] = 1
    assert premium.tuck(img, 18, 500, mask) is None
    assert premium.palette("brand", brand)["accent"] == brand.accent


def test_voice_polish_and_v3_direction(tmp_path):
    src = tmp_path / "take.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=f=220:d=2", str(src)], check=True)
    out = audio.polish_voice(src, tmp_path / "polished.wav")
    assert ff.duration(out) > 1.5 and "loudnorm=I=-16:TP=-1.5" in audio.POLISH_CHAIN
    v3 = to_v3("# note\n[excited 1.5] Big *sale*!\n[calm 0.5] between us (pause 0.8) [sighs] finally.\n[warm] Thanks.")
    assert v3 == "[shouting] Big SALE!\n[whispers] between us ... [sighs] finally.\n[warmly] Thanks."


def test_enhance_crops_upscales_and_guards_spend(tmp_path, monkeypatch):
    src = _clip(tmp_path / "wide.mp4")
    assert enhance.crop_factor(1920, 1080, 1080, 1920) == pytest.approx(1.78, abs=0.01)
    rep = enhance.enhance(src, tmp_path / "off.mp4", "9:16", "off", log=lambda *a: None)
    v = next(s for s in ff.probe(tmp_path / "off.mp4")["streams"] if s["codec_type"] == "video")
    assert (v["width"], v["height"], v["sample_aspect_ratio"]) == (1080, 1920, "1:1") and rep["usd"] == 0
    called, real_fal = [], enhance._fal_upscale

    def fake_fal(span, dst, video, secs, max_usd, log):   # no network: a 2x lanczos stands in for fal
        called.append(secs)
        ff.run(["-i", span, "-vf", "scale=iw*2:ih*2", "-an", dst])
        return 0.1
    monkeypatch.setattr(enhance, "_fal_upscale", fake_fal)
    enhance.enhance(src, tmp_path / "local.mp4", upscale="local", log=lambda *a: None)
    assert not called                                     # paid path only with upscale="fal"
    rep = enhance.enhance(src, tmp_path / "fal.mp4", upscale="fal", start=0.5, duration=1, log=lambda *a: None)
    assert called and rep["upscaler"] == "fal" and rep["usd"] == 0.1
    monkeypatch.setenv("FAL_KEY", "x")
    monkeypatch.setattr(enhance, "_upload", lambda *a: pytest.fail("uploaded over the cap"))
    with pytest.raises(SystemExit, match="max-usd"):
        real_fal(src, tmp_path / "x.mp4", True, 60, 0.5, print)


def test_qa_checks_sar_fix_and_reference(tmp_path):
    bad = tmp_path / "bad.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=1080x1920:r=30:d=2", "-f", "lavfi",
                    "-i", "sine=d=2", "-shortest", "-vf", "setsar=4/3", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    str(bad)], check=True)
    (tmp_path / "ref").mkdir()
    (tmp_path / "ref" / "analysis.json").write_text(json.dumps({"file": "nope.mp4", "shots": [{"start": 0}, {"start": 1.0}]}))
    rep = qa.qa(bad, tmp_path / "qa", reference=tmp_path / "ref", fix=True, log=lambda *a: None)
    c = rep["checks"]
    assert c["size"]["ok"] and not c["sar"]["ok"] and not c["loudness"]["ok"] and not rep["ok"]
    assert rep["cuts"]["reference"] == 1 and (tmp_path / "qa" / "contact.jpg").exists()
    fixed = next(s for s in ff.probe(rep["fixed"])["streams"] if s["codec_type"] == "video")
    assert fixed["sample_aspect_ratio"] == "1:1"
    assert qa.compare_cuts([1.02, 3.0], [1.0, 2.0]) == {"ours": 2, "reference": 2, "matched": 1, "mean_offset_s": 0.02,
                                                        "missed": [2.0], "extra": [3.0]}


def test_caption_keyword_span_covers_every_word_across_wrap():
    rows = premium._caption_rows("नेपालको *सबैभन्दा सुन्दर* ठाउँ", 40, 10_000)
    assert [(t, hi) for t, _, _, hi in rows[0]] == [("नेपालको", False), ("सबैभन्दा", True), ("सुन्दर", True), ("ठाउँ", False)]
    wrapped = premium._caption_rows("one two *three four five six* seven eight", 40, 50)
    assert len(wrapped) == 2
    assert [t for r in wrapped for t, _, _, hi in r if hi] == ["three", "four", "five", "six"]
