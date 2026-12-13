"""SFX restraint (contentkit/sfx_policy.py): the rules, the render hook, the lint and the bus level cap."""
import json
import random
import re
import subprocess

import pytest
import yaml

from contentkit import cli, ff, sfx, sfx_policy, video

N_SCENES, LENGTH = 18, 58.0
STARTS = [round(k * LENGTH / N_SCENES, 3) for k in range(N_SCENES)]


def v5_like():
    """A cue list shaped like the v5 promo's: 86 cues in 58 s (20 tick, 13 pop, 7 whip, 7 whoosh, 6 shutter,
    impacts at 0 s and 2.08 s, and 31 others), volumes 0.22-0.45."""
    r = random.Random(5)
    cues = [{"name": "impact", "at": 0.0, "volume": 0.45, "kind": "scene", "scene": 0},
            {"name": "impact", "at": 2.08, "volume": 0.45, "kind": "scene", "scene": 0}]
    edges = ["whip"] * 7 + ["whoosh"] * 7 + ["swish"] * 3
    for i, name in zip(range(1, N_SCENES), edges):               # every cut: a whip/whoosh ...
        cues.append({"name": name, "at": STARTS[i] - 0.2, "volume": 0.4, "kind": "transition", "scene": i})
    for i in range(1, 7):                                         # ... six of them doubled with a shutter
        cues.append({"name": "shutter", "at": STARTS[i] - 0.05, "volume": 0.3, "kind": "transition", "scene": i})
    fill = ["tick"] * 20 + ["pop"] * 13 + ["click"] * 8 + ["ding"] * 5 + ["sparkle"] * 4 + ["riser"] * 3 \
        + ["typewriter"] * 3 + ["coin"] * 2 + ["swoosh-up"] * 3
    for name in fill:
        at = round(r.uniform(0.2, LENGTH - 0.5), 2)
        i = max(k for k, s in enumerate(STARTS) if s <= at)
        cues.append({"name": name, "at": at, "volume": round(r.uniform(0.22, 0.45), 2), "kind": "scene", "scene": i})
    assert len(cues) == 86
    return cues


def run(cues, recipe=None, manifest=None, blocked=()):
    return sfx_policy.apply(cues, recipe or {}, N_SCENES, manifest=manifest or {}, blocked=blocked)


def test_v5_list_is_trimmed_to_the_rules():
    kept, dropped = run(v5_like())
    assert len(kept) + len(dropped) == 86
    assert len(kept) <= sfx_policy.budget({}, N_SCENES) == N_SCENES
    trans = [c for c in kept if c["kind"] == "transition"]
    assert len(trans) <= N_SCENES - 1                              # at most one per scene change
    assert len({c["scene"] for c in trans}) == len(trans)
    times = [c["at"] for c in kept]
    assert times == sorted(times)
    assert all(b - a >= sfx_policy.MIN_GAP for a, b in zip(times, times[1:]))
    names = [c["name"] for c in kept]
    assert all(a != b for a, b in zip(names, names[1:]))           # never the same sound twice in a row
    assert not any(sfx_policy.harsh_reason(c["name"]) for c in kept)
    assert {c["at"] for c, why in dropped if c["name"] == "impact"} == {0.0, 2.08}
    assert all(why for _, why in dropped)


def test_scene_changes_and_hook_come_first():
    kept, dropped = run(v5_like())
    hook = [c for c in kept if c["scene"] == 0 and c["kind"] == "scene"]
    assert hook and hook[0]["at"] == min(c["at"] for c in kept), "the first scene keeps a (non-harsh) hook cue"
    # a transition cue is never pushed out by the budget: only by the per-change, gap or repeat rules
    assert not [c for c, why in dropped if c["kind"] == "transition" and "budget" in why]
    assert any(c["kind"] == "transition" for c in kept)


def test_deterministic_whatever_the_input_order():
    cues = v5_like()
    a, _ = run(cues)
    shuffled = cues[:]
    random.Random(1).shuffle(shuffled)
    b, _ = run(shuffled)
    assert a == b


def test_one_transition_cue_per_change_keeps_the_first():
    cues = [{"name": "whoosh", "at": 2.7, "volume": 0.4, "kind": "transition", "scene": 1},
            {"name": "shutter", "at": 2.9, "volume": 0.4, "kind": "transition", "scene": 1}]
    kept, dropped = run(cues)
    assert [c["name"] for c in kept] == ["whoosh"]
    assert "extra transition" in dropped[0][1]


def test_gap_repeat_and_budget():
    cues = [{"name": "pop", "at": t, "volume": 0.5, "kind": "scene", "scene": 1} for t in (1.0, 1.3, 2.0)]
    kept, dropped = run(cues)
    assert [c["at"] for c in kept] == [1.0]                        # 1.3: too close; 2.0: pop right after pop
    assert {why.split(" ")[0] for _, why in dropped} == {"closer", "same"}
    many = [{"name": n, "at": float(k), "volume": 0.5, "kind": "scene", "scene": 1}
            for k, n in enumerate(["pop", "tick"] * 5)]
    kept, dropped = run(many, {"sfx_budget": 4})
    assert len(kept) == 4 and "budget" in dropped[0][1]


def test_harsh_sounds_blocked_by_name_flag_tag_role_and_blocklist(tmp_path, monkeypatch):
    for name in ("impact", "vine-boom", "bass-drop", "kenney-impact/impact-metal-1", "big_thud", "Dhung", "slam-2"):
        assert sfx_policy.harsh_reason(name), name
    for name in ("whoosh", "pop", "tick", "whip", "white-noise-swell", "ding"):
        assert sfx_policy.harsh_reason(name) is None, name
    man = {"door-a": {"harsh": True}, "door-b": {"tags": ["harsh"]}, "pack/x1": {"role": "impact"}}
    for name in man:
        assert sfx_policy.harsh_reason(name, man)
    monkeypatch.setattr(sfx, "LIBRARY", tmp_path)
    (tmp_path / "blocklist.json").write_text(json.dumps({"names": ["record-scratch", "meme/*"]}))
    blocked = sfx_policy.blocklist()
    assert sfx_policy.harsh_reason("meme/bruh", {}, blocked) and sfx_policy.harsh_reason("record-scratch", {}, blocked)
    cues = [{"name": "impact", "at": 0.0, "volume": 0.4, "kind": "scene", "scene": 0}]
    assert run(cues)[0] == []
    assert [c["name"] for c in run(cues, {"sfx_allow_harsh": True})[0]] == ["impact"]


WHOOSH_LIB = {n: {"file": f"{n}.wav"} for n in ("whoosh", "swish", "swoosh-up", "reverse-whoosh", "pop", "ding")}


def _changes(names, start=1.0, step=2.0):
    return [{"name": n, "at": start + k * step, "volume": 0.4, "kind": "transition", "scene": k + 1}
            for k, n in enumerate(names)]


def test_same_transition_sound_rotates_within_its_family():
    kept, dropped = run(_changes(["whoosh"] * 5), manifest=WHOOSH_LIB)
    assert dropped == [] and len(kept) == 5                         # one cue per scene change survives
    names = [c["name"] for c in kept]
    assert names[0] == "whoosh" and all(a != b for a, b in zip(names, names[1:]))
    assert set(names) <= {"whoosh", "swish", "swoosh-up", "reverse-whoosh"}
    assert [c.get("rotated_from") for c in kept][1::2] == ["whoosh", "whoosh"]
    assert "rotated whoosh->" in sfx_policy.summary(kept, dropped)


def test_rotation_never_repeats_a_file_and_prefers_real_recordings():
    lib = {"whoosh": {"file": "whoosh.wav"}, "swish": {"file": "swish.wav"},
           "earshot/whoosh-1": {"file": "packs/earshot/whoosh-1.wav", "role": "whoosh"},
           "earshot/whoosh-2": {"file": "packs/earshot/whoosh-2.wav", "role": "whoosh"}}
    # with real takes, whoosh and swish both resolve through the role: the same sound, so neither is a rotation
    assert sfx_policy._same_sound("whoosh", "swish", lib)
    kept, dropped = run(_changes(["whoosh"] * 3), manifest=lib)
    names = [c["name"] for c in kept]
    assert dropped == [] and names == ["whoosh", "earshot/whoosh-1", "whoosh"]
    keys = [sfx_policy._key(n, lib) for n in names]
    assert all(a != b for a, b in zip(keys, keys[1:]))


def test_no_alternative_in_the_library_drops_and_says_so():
    kept, dropped = run(_changes(["whoosh"] * 3), manifest={"whoosh": {"file": "whoosh.wav"}})
    assert [c["name"] for c in kept] == ["whoosh"]               # nothing to rotate to: the repeats go
    assert len(dropped) == 2 and all("no alternative" in why for _, why in dropped)
    kept, dropped = run(_changes(["boom", "boom"]), {"sfx_allow_harsh": True},
                        manifest={"boom": {"file": "boom.wav"}, "vine-boom": {"file": "vb.wav"}})
    assert [c["name"] for c in kept] == ["boom", "vine-boom"]
    kept, _ = run(_changes(["whoosh", "whoosh"]), manifest=dict(WHOOSH_LIB, swish={"file": "s.wav", "harsh": True},
                                                               **{"swoosh-up": {"file": "u.wav", "harsh": True},
                                                                  "reverse-whoosh": {"file": "r.wav", "harsh": True}}))
    assert len(kept) == 1                                           # harsh alternatives are not rotation targets


def test_subscription_launch_keeps_one_cue_per_scene_change(monkeypatch, tmp_path):
    from pathlib import Path
    monkeypatch.setattr(sfx, "LIBRARY", tmp_path)
    monkeypatch.setattr(sfx, "list_sfx", lambda: dict(WHOOSH_LIB, boom={"file": "boom.wav"}))
    recipe = yaml.safe_load((Path(__file__).parent.parent / "examples/video/subscription-launch.yaml").read_text())
    res = sfx_policy.lint(recipe)
    scenes, trans, starts, _ = video.plan(recipe, 0)
    changes = sum(1 for c in res["cues"] if c["kind"] == "transition")
    assert changes == len(scenes) - 1
    kept_t = [c for c in res["kept"] if c["kind"] == "transition"]
    assert len(kept_t) == changes and not [d for d in res["dropped"] if d[0]["kind"] == "transition"]
    names = [c["name"] for c in res["kept"]]
    assert all(a != b for a, b in zip(names, names[1:]))


def test_policy_off_keeps_everything():
    cues = v5_like()
    for off in (False, "off"):
        kept, dropped = run(cues, {"sfx_policy": off})
        assert len(kept) == 86 and dropped == []


def _recipe(**kw):
    sc = [{"card": {"title": f"S{k}"}, "duration": 2.0,
           "sfx": [{"name": "impact", "at": 0.0, "volume": 0.4}, {"name": "tick", "at": 0.5, "volume": 0.3},
                   {"name": "tick", "at": 0.7, "volume": 0.3}, {"name": "pop", "at": 1.4, "volume": 0.3}]}
          for k in range(4)]
    return {"title": "t", "scenes": sc, **kw}


def test_render_hook_in_cues(capsys):
    r = _recipe()
    scenes, trans, starts, _ = video.plan(r, 0)
    out = video._cues(r, scenes, trans, starts)
    assert out and all(isinstance(c, tuple) and len(c) == 3 for c in out)
    assert len(out) <= 4 and "impact" not in [c[0] for c in out]
    assert "sfx policy: kept" in capsys.readouterr().out
    off = video._cues(dict(r, sfx_policy="off"), scenes, trans, starts)      # the old path: tidy only
    assert len(off) > len(out) and "impact" in [c[0] for c in off]


def test_lint_cli(tmp_path, capsys):
    path = tmp_path / "r.yaml"
    path.write_text(yaml.safe_dump(_recipe()))
    with pytest.raises(SystemExit) as e:
        cli.main(["sfx", "lint", str(path)])
    assert e.value.code == 1
    text = capsys.readouterr().out
    assert "violations:" in text and "harsh name (impact)" in text and "trimmed plan (" in text
    n = int(re.search(r"trimmed plan \((\d+) cues\)", text).group(1))
    assert 1 <= n <= 4
    clean = {"title": "t", "transition_sfx": None,
             "scenes": [{"card": {"title": "a"}, "duration": 2, "sfx": [{"name": "pop", "at": 0.2}]},
                        {"card": {"title": "b"}, "duration": 2, "sfx": [{"name": "ding", "at": 0.5}]}]}
    path.write_text(yaml.safe_dump(clean))
    cli.main(["sfx", "lint", str(path)])
    assert "no violations" in capsys.readouterr().out


def _peak(path):
    return ff.peak_db(path)


def test_sfx_bus_peaks_at_minus_18_dbfs(tmp_path):
    hot = tmp_path / "hot.wav"           # a full-scale click: the kind of file that made the "Dhung"
    ff.run(["-f", "lavfi", "-i", "aevalsrc='0.99*sin(2*PI*900*t)*exp(-t*8)':s=48000:d=0.4", hot])
    ff.run(["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-t", "2", tmp_path / "j.wav"])
    cues = [(str(hot), 0.2, 2.0), (str(hot), 0.25, 2.0), (str(hot), 1.2, 1.0)]   # overlapping + overdriven
    raw = video._mix({"sfx_variation": False}, tmp_path / "j.wav", None, 0, cues, 2.0, tmp_path)
    assert _peak(raw) <= sfx_policy.PEAK_DBFS + 0.1
    raw.rename(tmp_path / "capped.wav")
    loud = video._mix({"sfx_variation": False, "sfx_policy": "off"}, tmp_path / "j.wav", None, 0, cues, 2.0, tmp_path)
    assert _peak(loud) > -3
