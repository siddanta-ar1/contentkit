"""Study guides: Markdown -> HTML (callouts, math, timestamps, screenshots), lesson splitting,
caption-track choice and the lesson picker - everything that runs without YouTube or Claude."""
import json

import pytest

pytest.importorskip("markdown")
from contentkit import study  # noqa: E402


def test_callouts_math_and_timestamps():
    md = ("## Loops\n[▶ 1:05]\n\n> **Key idea:** a loop repeats.\n\n> **Watch out:** off by one.\n\n"
          "> just a quote\n\nArea is $a_1 * b_2$ and $$\\sum_{i=1}^n x_i$$ costs $5 and $10.\n\n"
          "```bash\necho $HOME_DIR and $x$\n```\n")
    h = study.md_to_html(md, video_url="https://www.youtube.com/watch?v=abc", video_id="abc")
    assert 'class="callout key"' in h and 'class="callout warn"' in h
    assert h.count("<blockquote>") == 1                       # plain quote left alone
    assert '\\(a_1 * b_2\\)' in h and "<em>" not in h        # math not mangled by emphasis
    assert "\\[\\sum_{i=1}^n x_i\\]" in h
    assert "$5 and $10" in h                                   # currency is not math
    assert "echo $HOME_DIR and $x$" in h                       # code untouched
    assert 'href="https://youtu.be/abc?t=65"' in h


def test_screenshots_only_when_file_exists(tmp_path):
    (tmp_path / "frame_00090.jpg").write_bytes(b"x")
    md = "![The [n*n for n in nums] version](frame_00090.jpg)\n\n![missing](frame_00777.jpg)\n"
    h = study.md_to_html(md, tmp_path, "work/v/frames")
    assert h.count("<figure>") == 1 and "work/v/frames/frame_00090.jpg" in h and "1:30" in h
    assert "frame_00777" not in h


def test_parts_follow_chapters_and_cover_everything():
    segs = [{"start": t, "end": t + 4, "text": "x"} for t in range(0, 3600, 5)]
    info = {"duration": 3600, "chapters": [{"start_time": 0, "title": "Intro"}, {"start_time": 800, "title": "A"},
                                           {"start_time": 1500, "title": "B"}, {"start_time": 2300, "title": "C"}]}
    ps = study.parts(info, segs, minutes=12)
    assert ps[0]["start"] == 0 and ps[-1]["end"] > 3600
    assert all(a["end"] == b["start"] for a, b in zip(ps, ps[1:]))
    assert all(p["end"] - p["start"] <= 12 * 60 * 1.4 + 1 for p in ps[:-1])
    assert {800.0, 1500.0} & {p["start"] for p in ps}           # cut on chapter starts
    assert study.parts({"duration": 300}, segs[:60], 12) == [{"start": 0.0, "end": 301, "chapters": []}]


def test_caption_track_prefers_manual_then_original_auto():
    assert study._caption_track({"language": "en", "subs": ["en", "fr"], "auto": ["en"]}) == ("manual", "en")
    assert study._caption_track({"language": "hi", "subs": [], "auto": ["en", "hi-orig", "hi"]}) == ("auto", "hi-orig")
    assert study._caption_track({"subs": [], "auto": []}) == (None, None)


def test_pick_ranges():
    ls = [{"id": i} for i in range(1, 11)]
    assert [l["id"] for l in study.pick(ls, "1,4,9-10")] == [1, 4, 9, 10]
    assert study.pick(ls, None) == ls


def test_json3_and_lines(tmp_path):
    f = tmp_path / "s.json3"
    f.write_text(json.dumps({"events": [{"tStartMs": 0, "dDurationMs": 2000, "segs": [{"utf8": "hello"}, {"utf8": " world"}]},
                                        {"tStartMs": 2000, "segs": [{"utf8": "\n"}]},
                                        {"tStartMs": 65000, "dDurationMs": 1000, "segs": [{"utf8": "again again"}]}]}))
    segs = study._parse_json3(f)
    assert [s["text"] for s in segs] == ["hello world", "again again"]
    assert study._lines(segs, 0, 100) == "[0:00] hello world\n[1:05] again"


def test_render_only_from_cache_writes_book(tmp_path):
    """A rerun with --render-only lays out cached notes and reviews: no yt-dlp, no Claude."""
    course_dir = tmp_path / "My Course"
    course_dir.mkdir()
    (course_dir / "01 intro.mp4").write_bytes(b"")
    _, _, (lesson,) = study.lessons_from([str(course_dir)])
    lw = tmp_path / "out" / "work" / lesson["id"]
    lw.mkdir(parents=True)
    (lw / "info.json").write_text(json.dumps({"id": lesson["id"], "title": "01 intro", "duration": 90, "chapters": []}))
    (lw / "transcript.json").write_text(json.dumps({"source": "whisper small", "segments": [{"start": 0, "end": 5, "text": "hi"}]}))
    (lw / "part_01.md").write_text("## Hello\n[▶ 0:00]\n\n> **Key idea:** start here.\n")
    (lw / "review.json").write_text(json.dumps({"overview": "Basics.", "key_terms": [{"term": "Loop", "meaning": "repeat"}],
                                                "questions": [{"q": "Why?", "options": [], "answer": "Because"}]}))
    res = study.build([str(course_dir)], out=tmp_path / "out", render_only=True, pdf=False)
    page = (tmp_path / "out" / "course.html").read_text()
    assert res["html"].endswith("course.html") and "pdf" not in res
    assert "My Course" in page and 'class="callout key"' in page and 'id="glossary"' in page and "Because" in page
    assert "# Lesson 1: 01 intro" in (tmp_path / "out" / "course.md").read_text()


def test_cli_wires_study(monkeypatch):
    from contentkit import cli
    seen = {}
    monkeypatch.setattr(study, "build", lambda sources, **kw: seen.update(sources=sources, **kw) or {"html": "x"})
    cli.main(["study", "URL", "--only", "1-3", "--depth", "concise", "--no-frames", "--no-pdf"])
    assert seen["sources"] == ["URL"] and seen["only"] == "1-3" and seen["depth"] == "concise"
    assert seen["with_frames"] is False and seen["pdf"] is False
