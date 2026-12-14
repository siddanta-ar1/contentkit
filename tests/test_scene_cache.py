"""Scene cache: unchanged scenes are reused, a changed one is rendered, output stays identical."""
import shutil
import subprocess

import pytest

from contentkit import video

pytestmark = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")


def _recipe(texts, **extra):
    return {"format": {"w": 96, "h": 160, "fps": 10}, "captions": False, "transition_sfx": None,
            "scenes": [{"id": f"s{k}", "title": t, "duration": 1} for k, t in enumerate(texts, 1)], **extra}


def _md5(path):
    return subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(path), "-map", "0:v", "-f", "md5", "-"],
                          capture_output=True, text=True, check=True).stdout.strip()


@pytest.fixture
def cache(tmp_path, monkeypatch):
    d = tmp_path / "cache"
    monkeypatch.setattr(video, "CACHE_DIR", d)
    monkeypatch.delenv("CONTENTKIT_NO_CACHE", raising=False)
    return d


def test_one_word_change_rerenders_one_scene(tmp_path, cache):
    logs = []
    video.render_video(_recipe(["One", "Two", "Three", "Four"]), tmp_path / "a.mp4", log=logs.append)
    assert video.LAST_SCENES == {"rendered": 4, "cached": 0}
    assert len(list(cache.glob("*.mkv"))) == 4
    logs.clear()
    video.render_video(_recipe(["One", "Two", "Tres", "Four"]), tmp_path / "b.mp4", log=logs.append)
    assert video.LAST_SCENES == {"rendered": 1, "cached": 3}
    assert any("scene 1/4" in ln and ln.endswith("cached") for ln in logs)
    assert not any("scene 3/4" in ln and ln.endswith("cached") for ln in logs)
    # the cached build is the same picture as a full render
    video.render_video(_recipe(["One", "Two", "Tres", "Four"], cache=False), tmp_path / "c.mp4")
    assert video.LAST_SCENES == {"rendered": 4, "cached": 0}
    assert _md5(tmp_path / "b.mp4") == _md5(tmp_path / "c.mp4")


def test_key_follows_inputs_and_ignores_ids(tmp_path, cache):
    from contentkit.brand import load_brand
    fmt, brand = {"w": 96, "h": 160, "fps": 10}, load_brand()
    img = tmp_path / "a.png"
    img.write_bytes(b"x")
    base = {"image": str(img), "duration": 1}
    k1 = video.scene_key(base, fmt, brand, None, "universal", "natural")
    assert k1 == video.scene_key({**base, "id": "s9"}, fmt, brand, None, "universal", "natural")
    assert k1 != video.scene_key({**base, "_fx_in": "whip-left"}, fmt, brand, None, "universal", "natural")
    assert k1 != video.scene_key(base, {**fmt, "fps": 30}, brand, None, "universal", "natural")
    assert k1 != video.scene_key(base, fmt, brand, None, "universal", "warm")
    img.write_bytes(b"xy")                          # same path, new file
    assert k1 != video.scene_key(base, fmt, brand, None, "universal", "natural")


def test_no_cache_env_and_trim(tmp_path, cache, monkeypatch):
    monkeypatch.setenv("CONTENTKIT_NO_CACHE", "1")
    video.render_video(_recipe(["A", "B"]), tmp_path / "a.mp4")
    assert not cache.exists() or not list(cache.glob("*.mkv"))
    monkeypatch.delenv("CONTENTKIT_NO_CACHE")
    video.render_video(_recipe(["A", "B"]), tmp_path / "a.mp4")
    assert len(list(cache.glob("*.mkv"))) == 2
    monkeypatch.setattr(video, "CACHE_MB", 0)
    video._cache_trim()
    assert not list(cache.glob("*.mkv"))


def test_output_without_extension_becomes_mp4(tmp_path, cache):
    got = video.render_video(_recipe(["A"]), tmp_path / "out" / "name", log=lambda *_: None)
    assert got == (tmp_path / "out" / "name.mp4").resolve() and got.stat().st_size > 0


def test_premium_caption_elements_turn_auto_captions_off():
    brand = video.load_brand(None)
    scenes = [{"elements": [{"type": "caption", "text": "a *b c*"}]}]
    assert video._caption_cfg({}, brand, scenes)["enabled"] is False
    assert video._caption_cfg({"captions": True}, brand, scenes)["enabled"] is True
    assert video._caption_cfg({}, brand, [{"elements": [{"type": "pill", "text": "x"}]}])["enabled"] is True
