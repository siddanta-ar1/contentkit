"""Nepali voice engine: the parts that run without the model (routing, styles, text splitting, scoring)."""
import pytest

from contentkit import swar_worker as W
from contentkit import voice


def test_routing_picks_nepali_for_devanagari_or_named_voice():
    assert voice.wants_nepali("नमस्ते", None)
    assert voice.wants_nepali("Hello there", "aarav")
    assert voice.wants_nepali("Hello there", "Female")
    assert not voice.wants_nepali("Hello there", None)
    assert not voice.wants_nepali("Hello there", "en_US-ryan-high.onnx")


def test_auto_falls_back_when_not_set_up(monkeypatch, tmp_path):
    monkeypatch.setattr(voice, "nepali_ready", lambda: False)
    called = {}

    def fake_run(cmd, **kw):
        called["cmd"] = cmd
        (tmp_path / "o.wav").write_bytes(b"x")
    monkeypatch.setattr(voice, "_piper_cmd", lambda: None)
    monkeypatch.setattr(voice.shutil, "which", lambda n: "/usr/bin/" + n)
    monkeypatch.setattr(voice.subprocess, "run", fake_run)
    _, engine = voice.synthesize("नमस्ते", tmp_path / "o.wav", voice="maya", log=lambda *a: None)
    assert engine == "espeak-ng" and called["cmd"][2] == "ne"


def test_explicit_nepali_engine_without_setup_explains(monkeypatch, tmp_path):
    monkeypatch.setattr(voice, "nepali_ready", lambda: False)
    with pytest.raises(SystemExit, match="tts --setup"):
        voice.synthesize("नमस्ते", tmp_path / "o.wav", engine="nepali")


def test_styles_and_pitch_combine_and_clamp():
    s = W.settings({"style": "excited", "pitch": "very-high"})
    assert s["pitch"] == W.MAX_SHIFT and s["range"] > 1.3 and s["speed"] > 1.1
    s = W.settings({"style": "sad", "pitch": -1, "speed": 1.1})
    assert s["pitch"] == -3.0 and s["range"] < 1 and s["speed"] == pytest.approx(W.STYLES["sad"]["speed"] * 1.1)
    assert s["tempo"] == pytest.approx(0.72) and s["quality"]["breath"] > 0      # sad: a slow, breathy reference
    assert W.settings({"voice": "aarav", "style": "sad"})["tempo"] >= 0.62           # profile x style, clamped
    assert W.settings({}) == {**W.STYLES["neutral"], "style": "neutral", "nfe": W.NFE, "trim": W.TRIM,
                              "sway": W.SWAY, "shaper": W.SHAPER, "tone": None, "tempo": 1.0, "pause": 1.0,
                              "quality": {}}
    assert W.settings({"nfe": 64, "trim": False, "shaper": "rubberband"})["nfe"] == 64
    assert set(voice.STYLES) == set(W.STYLES)
    with pytest.raises(SystemExit):
        W.settings({"style": "sarcastic"})


def test_voice_names():
    assert W.voice_name("Female") == "maya" and W.voice_name("male") == "aarav" and W.voice_name(None) == "maya"
    with pytest.raises(SystemExit):
        W.voice_name("sita")


def test_sentences_split_and_join_fragments():
    parts = W.sentences("ठिक छ? आज हाम्रो पसलमा नयाँ सामान आएको छ। Come visit us today!\nधन्यवाद, फेरि भेटौँला।")
    assert parts[0] == (0, "ठिक छ? आज हाम्रो पसलमा नयाँ सामान आएको छ।")
    assert parts[1] == (0, "Come visit us today!")
    assert parts[-1][0] == 1
    assert W.is_english("Come visit us today!") and not W.is_english("आज office मा")


def test_error_scoring_ignores_spellings_speech_cannot_tell_apart():
    assert W.char_err("दीदी", "दिदि") == 0
    assert W.char_err("नमस्ते", "नमस्ते।") == 0
    assert W.char_err("खाना", "खान") > 0
    assert W.word_err("Come visit us today", "come visit us today.") == 0
    assert W.word_err("Come visit us today", "come us today") == 0.25


def test_pick_pieces():
    ps = [{"wav": str(i), "spread": s} for i, s in enumerate([1.0, 3.0, 2.0, 2.5, 1.5])]
    assert [p["spread"] for p in W.pick_pieces(ps, "lively")] == [3.0, 2.5]
    assert [p["spread"] for p in W.pick_pieces(ps, "calm")] == [1.0, 1.5]
    assert W.pick_pieces(ps, "typical")[0]["spread"] == 2.0


def test_demo_set_covers_both_voices_every_style_and_pitch(tmp_path):
    jobs = voice.demo_jobs(tmp_path)
    assert {j["voice"] for j in jobs} == {"maya", "aarav"}
    assert {j.get("style") for j in jobs if j.get("style")} == set(voice.STYLES)
    assert all(voice.wants_nepali(j["text"], j["voice"]) for j in jobs)
    assert len({j["out"] for j in jobs}) == len(jobs)


def test_enrolled_voices_are_found_and_routed(monkeypatch, tmp_path):
    d = tmp_path / "custom" / "didi"
    d.mkdir(parents=True)
    (d / "voice.json").write_text('{"gender": "female", "prompts": []}')
    monkeypatch.setattr(voice, "CUSTOM_DIR", tmp_path / "custom")
    monkeypatch.setattr(W, "CUSTOM", tmp_path / "custom")
    assert voice.custom_voices() == ["didi"]
    assert voice.wants_nepali("Hello", "didi")
    assert W.all_voices()["didi"] == "female" and W.voice_name("didi") == "didi"
    with pytest.raises(SystemExit):
        W.enroll("maya", [], "female")


def test_male_voice_has_the_announcer_profile_and_plain_does_not():
    a = W.settings({"voice": "aarav"})
    plain = W.settings({"voice": "aarav-plain"})
    assert a["pitch"] < -3 and a["range"] > 1.3 and a["tempo"] < 0.8 and a["tone"] == "deep"
    assert plain["pitch"] == 0 and plain["tone"] is None
    assert W.settings({"voice": "male", "style": "happy"})["pitch"] == pytest.approx(1.5 - 3.4)


def test_profile_and_style_melody_is_capped():
    assert W.settings({"voice": "aarav", "style": "excited"})["range"] == W.MAX_RANGE
    assert W.settings({"voice": "maya", "style": "sad"})["range"] == pytest.approx(0.65)


def test_emotional_lines_make_every_take_so_the_judge_has_a_choice(monkeypatch, tmp_path):
    """Two perfect read-backs used to end a line; then the emotion judge chose between two takes. In the
    2026-12-12 voice lab, making all takes lifted a sad line's judged emotion from +0.04 to +0.73 at 0% error."""
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(W.__file__).parent))
    import swar_emotion as E
    seen = []

    def fake_takes(text, voice, s, takes, work, piece=None, seed0=0, explore=False):
        seen.append(explore)
        return [{"file": "a.wav", "err": 0.0}]
    monkeypatch.setattr(W, "takes_for", fake_takes)
    monkeypatch.setattr(E, "judge_ready", lambda: True)
    W.say_sentence("x", "maya", {}, 4, tmp_path, emotion="sad")
    W.say_sentence("x", "maya", {}, 4, tmp_path, emotion="neutral")
    monkeypatch.setenv("CONTENTKIT_EXPLORE", "0")
    W.say_sentence("x", "maya", {}, 4, tmp_path, emotion="sad")
    assert seen == [True, False, False]
