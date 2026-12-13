"""contentkit edit / recipe --brief: ids, every op, atomic failure, brief size."""
import json

import pytest
import yaml

from contentkit import recipe_edit as E
from contentkit.cli import main


@pytest.fixture
def recipe(tmp_path):
    (tmp_path / "a.jpg").write_bytes(b"jpg")
    (tmp_path / "b.mp4").write_bytes(b"mp4")
    (tmp_path / "song.mp3").write_bytes(b"mp3")
    r = {"title": "Demo", "format": "reel", "transition": "cut", "look": "natural",
         "voiceover": {"text": "First line here. Second line now! Third one?", "engine": "piper"},
         "music": {"file": "song.mp3", "volume": 0.3},
         "scenes": [{"image": "a.jpg", "title": "Hook words", "duration": 2},
                    {"layout": "swiss", "title": "Fact", "kicker": "NEW", "duration": 2, "transition": "fade"},
                    {"video": "b.mp4", "duration": 2, "sfx": ["pop", {"name": "whoosh", "at": 0.2}]},
                    {"title": "Call now", "duration": 1.5}]}
    p = tmp_path / "r.yaml"
    p.write_text(yaml.safe_dump(r, sort_keys=False))
    return p


def load(p):
    return yaml.safe_load(p.read_text())


def test_ids_written_and_order_kept(recipe):
    with pytest.raises(SystemExit) as e:
        main(["edit", str(recipe), "ids"])
    assert e.value.code == 0
    r = load(recipe)
    assert [s["id"] for s in r["scenes"]] == ["s1", "s2", "s3", "s4"]
    assert list(r) == ["title", "format", "transition", "look", "voiceover", "music", "scenes"]
    assert list(r["scenes"][1]) == ["id", "layout", "title", "kicker", "duration", "transition"]


def test_ops_round_trip(recipe, tmp_path):
    (tmp_path / "c.png").write_bytes(b"png")
    ops = [{"op": "text", "id": "s1", "text": "Hook: better"},
           {"op": "set", "id": "s2", "set": {"duration": 2.5, "kicker": None, "lower_third.name": "Ram"}},
           {"op": "move", "id": "s4", "to": 1},
           {"op": "swap-media", "id": "s3", "path": "c.png"},
           {"op": "insert", "after": "s2", "scene": {"title": "Extra", "duration": 1}},
           {"op": "sfx", "action": "remove", "id": "s3", "name": "pop"},
           {"op": "sfx", "action": "add", "id": "s1", "name": "pop", "at": 0.5},
           {"op": "music", "set": {"volume": 0.15}},
           {"op": "voice-line", "n": 2, "text": "A better second line."}]
    done = E.edit(recipe, ops)
    assert done[0].startswith("ids:") and len(done) == 10
    r = load(recipe)
    ids = [s["id"] for s in r["scenes"]]
    assert ids == ["s4", "s1", "s2", "s5", "s3"]
    s = {x["id"]: x for x in r["scenes"]}
    assert s["s1"]["title"] == "Hook: better" and s["s1"]["sfx"] == [{"name": "pop", "at": 0.5}]
    assert "kicker" not in s["s2"] and s["s2"]["duration"] == 2.5 and s["s2"]["lower_third"] == {"name": "Ram"}
    assert s["s3"]["image"] == "c.png" and "video" not in s["s3"] and s["s3"]["sfx"] == [{"name": "whoosh", "at": 0.2}]
    assert s["s5"]["title"] == "Extra"
    assert r["music"] == {"file": "song.mp3", "volume": 0.15}
    assert r["voiceover"]["text"] == "First line here. A better second line. Third one?"


def test_failure_is_atomic(recipe):
    before = recipe.read_text()
    with pytest.raises(E.EditError, match="op 2"):
        E.edit(recipe, [{"op": "text", "id": "s1", "text": "changed"}, {"op": "drop", "id": "nope"}])
    with pytest.raises(E.EditError, match="unknown move"):
        E.edit(recipe, [{"op": "text", "id": "s1", "text": "changed"}, {"op": "set", "id": "s2", "set": {"move": "spin"}}])
    with pytest.raises(E.EditError, match="file not found"):
        E.edit(recipe, [{"op": "swap-media", "id": "s1", "path": "missing.jpg"}])
    with pytest.raises(E.EditError, match="Unknown transition"):
        E.edit(recipe, [{"op": "set", "id": "s2", "set": {"transition": "spin360"}}])
    assert recipe.read_text() == before                       # nothing written, not even ids


def test_cli_forms_and_ops_file(recipe, tmp_path, capsys):
    with pytest.raises(SystemExit) as e:
        main(["edit", str(recipe), "text", "s2", "Big", "fact"])
    assert e.value.code == 0
    assert load(recipe)["scenes"][1]["title"] == "Big fact"
    with pytest.raises(SystemExit):
        main(["edit", str(recipe), "set", "s1", "title=Sale: 50% off", "duration=3"])
    sc = load(recipe)["scenes"][0]
    assert sc["title"] == "Sale: 50% off" and sc["duration"] == 3
    ops = tmp_path / "ops.json"
    ops.write_text(json.dumps({"ops": [{"op": "drop", "id": "s4"}, {"op": "music", "off": True}]}))
    with pytest.raises(SystemExit) as e:
        main(["edit", str(recipe), "--ops", str(ops)])
    assert e.value.code == 0
    r = load(recipe)
    assert len(r["scenes"]) == 3 and "music" not in r
    with pytest.raises(SystemExit) as e:
        main(["edit", str(recipe), "move", "s1", "--to", "9"])
    assert e.value.code == 1 and "refused" in capsys.readouterr().out
    assert E.parse_cli("sfx", ["add", "s1", "pop", "at=0.4"]) == {"op": "sfx", "action": "add", "id": "s1",
                                                                  "name": "pop", "at": 0.4}
    assert E.parse_cli("insert", ["--after", "s2", "title=Hi", "duration=2"])["scene"] == {"title": "Hi", "duration": 2}


def test_voice_line_drops_stale_file(recipe, tmp_path):
    (tmp_path / "vo.wav").write_bytes(b"wav")
    E.edit(recipe, [{"op": "voice", "set": {"file": "vo.wav", "exact": True}}])
    done = E.edit(recipe, [{"op": "voice-line", "n": 1, "text": "New first."}])
    vo = load(recipe)["voiceover"]
    assert "file" not in vo and "exact" not in vo and "dropped" in done[-1]


def test_brief(recipe):
    out = E.brief(recipe)
    lines = out.splitlines()
    assert len(lines) <= 40
    assert lines[0].startswith("recipe r.yaml: 4 scenes")
    assert any(ln.lstrip().startswith("s1") and '"Hook words"' in ln and "a.jpg" in ln for ln in lines)
    assert any(ln.lstrip().startswith("s2") and "[fade]" in ln for ln in lines)
    assert any("s3" in ln and "b.mp4" in ln and "sfx:pop,whoosh" in ln for ln in lines)
    assert ' 2. "Second line now!"' in out
    assert "music: song.mp3 (volume 0.3)" in out
    assert "sfx cues:" in out and "whoosh x" in out and "trimmed by the SFX policy" in out   # what will play
    assert len(out) < 2500


def test_recipe_cli_brief_and_schema(recipe, capsys):
    main(["recipe", str(recipe), "--brief", "--schema"])
    out = capsys.readouterr().out
    assert out.startswith("recipe r.yaml") and '{"op":"voice-line"' in out
    assert len(out) / 4 < 1500                                   # well under the 3k-token edit prompt budget


def test_existing_problems_do_not_block_an_edit(tmp_path):
    """A recipe without ids whose media went missing can still be edited (only new problems are refused)."""
    from contentkit.recipe_edit import edit as apply_edit
    p = tmp_path / "old.yaml"
    p.write_text("scenes:\n  - {title: A, image: /abs/missing.jpg, duration: 1}\n  - {title: B, duration: 1}\n")
    apply_edit(p, [{"op": "text", "id": "s2", "text": "Bee"}])
    import yaml
    r = yaml.safe_load(p.read_text())
    assert [s["id"] for s in r["scenes"]] == ["s1", "s2"] and r["scenes"][1]["title"] == "Bee"
