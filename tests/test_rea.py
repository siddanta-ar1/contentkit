"""contentkit reverse: routing, palette and report, without the network or REA itself."""
import json
import zipfile

import pytest

from contentkit import rea, rea_design, rea_report


@pytest.mark.parametrize("url,kind", [
    ("https://www.youtube.com/watch?v=abc", "video"),
    ("https://youtu.be/abc", "video"),
    ("https://www.instagram.com/reel/xyz/", "video"),
    ("https://vm.tiktok.com/abc", "video"),
    ("https://gsap.com/", "web"),
    ("https://notyoutube.com/x", "web"),
])
def test_classify_links(url, kind):
    assert rea.classify(url) == kind


def test_classify_files(tmp_path):
    (tmp_path / "a.mp4").write_bytes(b"")
    (tmp_path / "net.har").write_text("{}")
    with zipfile.ZipFile(tmp_path / "trace.zip", "w") as z:
        z.writestr("trace.trace", "")
    with zipfile.ZipFile(tmp_path / "other.zip", "w") as z:
        z.writestr("a.txt", "")
    app = tmp_path / "app"
    app.mkdir()
    (app / "package.json").write_text("{}")
    (tmp_path / "model.glb").write_bytes(b"glTF")
    assert rea.classify(str(tmp_path / "a.mp4")) == "video"
    assert rea.classify(str(tmp_path / "net.har")) == "capture"
    assert rea.classify(str(tmp_path / "trace.zip")) == "trace"
    assert rea.classify(str(tmp_path / "other.zip")) == "artifact"
    assert rea.classify(str(app)) == "js-app"
    assert rea.classify(str(tmp_path / "model.glb")) == "artifact"
    with pytest.raises(rea.ReaError):
        rea.classify(str(tmp_path / "missing.bin"))


def test_slug():
    assert rea._slug("https://www.gsap.com/docs/v3/") == "gsap.com-docs-v3"


DESIGN = {
    "url": "https://example.test/", "title": "Example | Studio",
    "bgs": {"rgb(14, 16, 15)": 900000, "rgb(254, 197, 251)": 4000, "rgba(0, 0, 0, 0.1)": 99999999},
    "colors": {"rgb(255, 252, 225)": 5000, "rgb(124, 124, 111)": 800, "rgb(254, 197, 251)": 300},
    "typo": {"h1": {"family": "\"Mori\", sans-serif", "size": "64px", "weight": "600"},
             "p": {"family": "Georgia, serif", "size": "16px"}},
}


def test_palette_roles():
    colors, swatches = rea_design.palette(DESIGN)
    assert colors["paper"] == "#0e100f"           # the biggest painted area, translucent fills ignored
    assert colors["ink"] == "#fffce1"             # most text, contrasting with paper
    assert colors["accent"] == "#fec5fb"          # saturated, neither ink nor paper
    assert colors["muted"] == "#7c7c6f"
    assert "#0e100f" in swatches


def test_brand_draft_falls_back_to_bundled_fonts():
    colors, _ = rea_design.palette(DESIGN)
    y = rea_design.brand_draft(DESIGN, colors)
    assert 'display: "Inter"' in y and "site: Mori" in y      # unknown sans -> bundled sans
    assert 'text: "Instrument Serif"' in y                    # serif stays serif
    assert 'name: "Example"' in y


def test_ease_advice():
    tips = " ".join(rea_report._ease_advice([
        {"ease": "back.out(1.7)", "duration": 0.6, "stagger": None},
        {"ease": "expo.out", "duration": 1.2, "stagger": "0.1"},
    ]))
    assert "bounce" in tips and "slide" in tips and "Stagger" in tips


def test_web_report(tmp_path):
    d = dict(DESIGN, palette=rea_design.palette(DESIGN)[0], swatches=[], libraries={"gsap": "3.15.0"},
             animations=[{"type": "CSSAnimation", "name": "spin", "duration": 150, "easing": "linear",
                          "iterations": "Infinity"}],
             motion={"tweens": [{"ease": "power3.out", "duration": 0.6, "props": ["yPercent"], "stagger": None,
                                 "repeat": 0, "target": "svg", "scroll": True}],
                     "scroll_triggers": [{"trigger": "section", "start": "top top", "end": "+=3000px",
                                          "scrub": 1, "pin": True}], "anime": []},
             resources=[{"url": "https://x/a.woff2", "type": "css"}, {"url": "https://x/hero.json", "type": "fetch"}],
             videos=["https://x/reel.mp4"])
    (tmp_path / "design.json").write_text(json.dumps(d))
    (tmp_path / "web-bundle.json").write_text(json.dumps({"normalized_result": {
        "observations": {"endpoints": [{"value": "subscribe", "mechanism": "graphql:mutation"}], "routes": []},
        "completeness": {"parsed_scripts": 3, "status": "partial"}, "inferences": [], "unknowns": []}}))
    meta = {"target": "https://example.test/", "kind": "web", "at": "now", "rea": "7.0.0", "title": "Example"}
    text = rea_report.write_report(tmp_path, meta).read_text()
    for want in ("gsap", "3.15.0", "#0e100f", "power3.out", "+=3000px", "hero.json",
                 "https://x/reel.mp4", "`subscribe` (graphql:mutation)", "Median animation 150 ms"):
        assert want in text, want
