"""Transitions, scene effects, elements, kits and sound roles (no rendering)."""
import numpy as np
import pytest
from PIL import Image

from contentkit import elements, kits, motionfx, sfx
from contentkit.brand import load_brand
from contentkit.video import _transition


def test_edge_transitions_are_cuts_with_an_edge():
    t = _transition({"transition": "whip-left"}, {})
    assert t["type"] == "cut" and t["edge"] == "whip-left"
    assert _transition({}, {"transition": "fade"})["type"] == "fade"
    with pytest.raises(SystemExit):
        _transition({"transition": "spin-360"}, {})


@pytest.mark.parametrize("name", sorted(motionfx.EDGE))
def test_every_edge_builds_a_graph(name):
    graph = []
    scene = {"_fx_in": name, "_fx_out": name}
    label = motionfx.edges(graph, "[base]", scene, 1080, 1920, 30, 2.0, "x1")
    assert label == "[x1e]" and graph[-1].endswith("[x1e]")
    assert "__" not in ";".join(graph)                      # private labels were made unique


def test_short_scene_shrinks_edges():
    graph = []
    motionfx.edges(graph, "[b]", {"_fx_in": "light-leak", "_fx_out": "light-leak"}, 1080, 1920, 30, 0.5, "x2")
    trims = [g for g in graph if "trim=" in g]
    assert trims                                           # still renders, within 0.5 s


def test_scene_fx_and_sounds():
    sc = {"fx": ["bw", {"name": "flash", "at": 1.0}, {"name": "shake", "at": 0.2, "sfx": None}]}
    chain = motionfx.scene_fx(sc, 1080, 1920, 30, 2.0)
    assert "hue=s=0" in chain and "between(t,1.000,1.100)" in chain
    assert motionfx.fx_cues(sc) == [("flash", 1.0, 0.7)]
    with pytest.raises(SystemExit):
        motionfx.scene_fx({"fx": ["sparkle-storm"]}, 1080, 1920, 30, 2.0)


def test_kits_merge_and_keep_user_values():
    s = kits.expand({"video": "a.mp4", "duration": 2.4, "kit": {"name": "fail", "text": "me"},
                     "fx": ["vignette"], "freeze": {"at": 0.5, "hold": 1.0}})
    assert s["freeze"] == {"at": 0.5, "hold": 1.0}           # the scene's own value wins
    assert [f if isinstance(f, str) else f["name"] for f in s["fx"]] == ["bw", "vignette"]
    assert s["elements"][0]["type"] == "cross"
    t = kits.expand({"video": "a.mp4", "duration": 2.4, "kit": "to-be-continued"})
    assert t["freeze"]["at"] + 1e-6 < 2.4 - t["freeze"]["hold"]   # freeze frame exists in the source read
    for name in kits.NAMES:
        kits.expand({"video": "a.mp4", "duration": 2.0, "kit": name})


@pytest.mark.parametrize("etype", ["sticker", "price", "check", "cross", "pin", "follow", "subscribe", "like",
                                   "speech", "stars", "arrow", "countdown", "sparkles", "confetti", "rec"])
def test_elements_draw(etype):
    brand = load_brand({"preset": "fresh"})
    img = elements.draw({"type": etype, "text": "Rs 1,999", "was": "Rs 2,499", "rating": 4.5}, 1080, 1920, brand)
    assert isinstance(img, Image.Image) and img.mode == "RGBA" and img.getbbox()


def test_countdown_expands_and_sounds():
    sc = {"elements": [{"type": "countdown", "from": 3, "at": 0.2, "step": 0.5}, {"type": "rec"}]}
    assert [e["text"] for e in elements._expand(sc["elements"], 2.0) if e["type"] == "countdown"] == ["3", "2", "1"]
    assert [c[0] for c in elements.cues(sc, 2.0)] == ["tick", "tick", "tick"]


def test_roles_prefer_recordings_and_vary(tmp_path, monkeypatch):
    monkeypatch.setattr(sfx, "LIBRARY", tmp_path)
    (tmp_path / "packs").mkdir()
    for n in ("a", "b"):
        (tmp_path / "packs" / f"pop_{n}.wav").write_bytes(b"x")
    sfx._save_manifest({"pop": {"file": "pop.wav", "license": "CC0"},
                        "k/pop_a": {"file": "packs/pop_a.wav", "role": "pop", "license": "CC0"},
                        "k/pop_b": {"file": "packs/pop_b.wav", "role": "pop", "license": "CC0"}})
    assert {sfx.sfx_path("pop", variant=v).name for v in range(4)} == {"pop_a.wav", "pop_b.wav"}
    monkeypatch.setenv("CONTENTKIT_SFX", "synth")
    assert sfx.sfx_path("pop").name == "pop.wav"
    assert sfx._role("impactMetal_heavy_002") == "impact" and sfx._role("click_003") == "click"


# --- smart: edit styles, footage reading, sound tidying -------------------------------------

from contentkit import smart
from contentkit.video import plan


def test_style_sequence_rules():
    for style in smart.STYLES:
        seq = smart.sequence(style, 9, seed="x")
        pool, accents, last = smart.STYLES[style]
        allowed = set(pool) | set(accents) | {last}
        assert len(seq) == 9 and all(p in allowed or p.startswith("whip-") for p in seq)
        assert seq[0] in smart.STYLES[style][1]                       # strongest hit after the hook
        for a, b in zip(seq, seq[1:]):
            assert a != b or a == "cut" or a.startswith("whip")
    assert smart.sequence("energetic", 6, seed="a") == smart.sequence("energetic", 6, seed="a")   # repeatable


def test_style_in_a_recipe_plans_edges():
    r = {"title": "t", "transition": "energetic",
         "scenes": [{"card": {"title": str(i)}, "duration": 1.5} for i in range(6)] + [
             {"card": {"title": "own"}, "duration": 1.5, "transition": "dip"}]}
    scenes, trans, starts, total = plan(r, 0)
    assert all(t["type"] == "cut" for t in trans[1:]) and abs(total - 10.5) < 1e-6   # styles never change timing
    assert trans[-1]["edge"] == "dip"                                                  # a scene's own choice wins
    assert trans[1]["edge"] in ("flash", "zoom-punch")
    with pytest.raises(SystemExit):
        plan({"scenes": [{"card": {"title": "a"}, "duration": 1}, {"card": {"title": "b"}, "duration": 1,
                                                                    "transition": "smooth"}]}, 0)


def test_phase_shift_reads_direction():
    rng = np.random.default_rng(1)
    base = rng.random((120, 200)).astype(np.float32) * 255
    moved = np.roll(base, -6, axis=1)                      # content moves left by 6 px
    dx, dy, peak = smart.phase_shift(base, moved)
    assert dx == -6 and dy == 0 and peak > 8


def test_quiet_spot_avoids_detail_faces_and_captions():
    rgb = np.zeros((640, 360, 3), np.uint8)
    rng = np.random.default_rng(2)
    rgb[:, 180:] = rng.integers(0, 255, (640, 180, 3))     # busy right half
    x, y = smart.quiet_spot(rgb, faces=[])
    assert x < 0.5 and y < 0.78
    x2, _ = smart.quiet_spot(rgb, faces=[(0.28, 0.2, 0.3, 0.2), (0.26, 0.42, 0.3, 0.2), (0.28, 0.6, 0.3, 0.2)])
    assert (x2, _) not in [(0.28, 0.2), (0.26, 0.42), (0.28, 0.6)]


def test_to_frame_maps_through_cover_crop():
    # 1920x1080 source into a 1080x1920 frame, centre crop: the source centre stays the centre
    assert smart.to_frame(0.5, 0.5, 1920, 1080, 1080, 1920) == pytest.approx((0.5, 0.5))


def test_tidy_cues():
    cues = [("whip", 1.0, 0.5), ("pop", 1.05, 0.8), ("pop", 1.06, 0.6), ("tick", 2.0, 0.4), ("tick", 2.2, 0.4),
            ("tick", 2.4, 0.4), ("tick", 2.6, 0.4), ("tick", 2.8, 0.4)]
    out = smart.tidy_cues(cues)
    at1 = [c for c in out if c[1] < 1.5]
    assert ("pop", 1.05, 0.8) in at1 and ("whip", 1.0, 0.5 * 0.35) in at1 and len(at1) == 2
    assert sum(1 for c in out if 2.0 <= c[1] <= 2.8) <= 4
