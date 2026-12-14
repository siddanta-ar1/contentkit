"""The mix's pinned numbers, measured on a synthetic render: music ducks 12-16 dB under the voice whatever the
voice's level, and the master lands on -14 LUFS."""
import re
import subprocess

import pytest

from contentkit import audio, ff, video
from contentkit.formats import LOUDNESS


def _rms(path, a, b, band="lowpass=f=250,lowpass=f=250"):
    """RMS (dBFS) of the music band (110 Hz; the voice is a 1 kHz tone) between a and b seconds."""
    p = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-af",
                        f"atrim={a}:{b},{band},astats=metadata=0", "-f", "null", "-"], capture_output=True, text=True)
    return float(re.findall(r"RMS level dB: (-?[\d.]+)", p.stderr)[-1])


def _render(tmp_path, voice_amp):
    ff.run(["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-t", "8", tmp_path / "joined.wav"])
    # a "voice" from 2 to 5 s: a 1 kHz tone with a syllable-rate (4 Hz) envelope
    ff.run(["-f", "lavfi", "-i", f"aevalsrc='{voice_amp}*sin(2*PI*1000*t)*between(t,2,5)*(0.6+0.4*sin(2*PI*4*t))'"
                                 ":s=48000:d=8", tmp_path / "voice.wav"])
    ff.run(["-f", "lavfi", "-i", "aevalsrc='0.5*sin(2*PI*110*t)':s=48000:d=10", tmp_path / "music.wav"])
    rec = {"voiceover": {"text": "x"}, "music": {"file": str(tmp_path / "music.wav"), "volume": 0.3, "fade_in": 0.02}}
    return video._mix(rec, tmp_path / "joined.wav", tmp_path / "voice.wav", 0.0, [], 8.0, tmp_path)


@pytest.mark.parametrize("amp", [0.3, 0.04])     # a normal and a very quiet voice duck the same
def test_music_ducks_12_to_16_db_under_the_voice(tmp_path, amp):
    raw = _render(tmp_path, amp)
    depth = _rms(raw, 0.5, 1.8) - _rms(raw, 2.8, 4.8)
    lo, hi = audio.DUCK_DEPTH_DB
    assert lo <= depth <= hi, f"ducking {depth:.1f} dB"
    # and it comes back after the voice (release 350 ms)
    assert abs(_rms(raw, 0.5, 1.8) - _rms(raw, 5.7, 6.1)) < 2.0


def test_master_is_minus_14_lufs(tmp_path):
    raw = _render(tmp_path, 0.3)
    loud = audio.master(raw, tmp_path / "mix.wav")
    assert loud["integrated_lufs"] == pytest.approx(LOUDNESS["I"], abs=0.5)
    assert LOUDNESS["I"] == -14
    assert loud["true_peak_dbtp"] <= LOUDNESS["TP"] + 0.2


def test_ffmpeg_threads_bounded_and_niced(monkeypatch):
    import types
    seen = {}
    monkeypatch.setattr(ff.subprocess, "run", lambda cmd, **k: seen.update(cmd=cmd, **k) or types.SimpleNamespace(returncode=0))
    monkeypatch.setattr(ff.os, "cpu_count", lambda: 16)
    monkeypatch.delenv("CONTENTKIT_JOBS", raising=False)
    assert ff.jobs() == 14
    monkeypatch.setenv("CONTENTKIT_JOBS", "3")
    ff.run(["-i", "in.mp4", "-c:v", "libx264", "out.mp4"])
    assert seen["cmd"][-3:] == ["-threads", "3", "out.mp4"] and seen["cmd"][5:9] == ["-filter_threads", "3", "-filter_complex_threads", "3"]
    assert seen["preexec_fn"] is not None
