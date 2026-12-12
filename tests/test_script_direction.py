from contentkit.script_direction import check, parse, plain

SCRIPT = """# opening
[warm] नमस्ते साथीहरू, म माया हुँ।
[excited 1.3] आज एउटा *खास* कुरा ल्याएको छु!
[sad slow] तर यो कथा सजिलो थिएन... धेरै रात जाग्राम बसेँ।
(pause 0.8)

[inspiring] अनि आज? हामी यहाँ छौँ, तपाईंहरूको मायाले।
"""


def test_emotions_are_sticky_and_per_line():
    s = parse(SCRIPT)
    assert [x["emotion"] for x in s] == ["warm", "excited", "sad", "sad", "inspiring"]
    assert s[1]["intensity"] == 1.3 and s[2]["pace"] == 0.9 and s[0]["intensity"] == 1.0


def test_emphasis_beats_and_pauses():
    s = parse(SCRIPT)
    assert s[1]["emphasis"] == ["खास"] and "*" not in s[1]["text"]
    assert s[2]["text"] == "तर यो कथा सजिलो थिएन" and s[2]["pause"] == 0.55
    assert s[3]["pause"] == 0.8
    assert s[4]["para"] == 1 and s[3]["para"] == 0


def test_short_fragment_joins_next_of_same_direction():
    s = parse(SCRIPT)
    assert s[-1]["text"].startswith("अनि आज? हामी यहाँ")


def test_inline_tag_switches_mid_line_and_aliases():
    s = parse("[happy] वाह, कस्तो राम्रो दिन भयो आज! [grief] तर उहाँ हुनुहुन्न अब यहाँ।")
    assert [x["emotion"] for x in s] == ["happy", "sad"]


def test_plain_script_keeps_default_style():
    s = parse("पहिलो वाक्य यहाँ लेखिएको छ है। दोस्रो वाक्य पनि यहीँ लेखिएको छ।", emotion="calm")
    assert {x["emotion"] for x in s} == {"calm"} and len(s) == 2
    assert plain("[warm] *नमस्ते* साथीहरू") == "नमस्ते साथीहरू"


def test_check_flags_monotone_unknown_and_long():
    flat = "\n".join(["यो एउटा सामान्य वाक्य हो जुन यहाँ छ।"] * 5)
    assert any("all 5 sentences" in w for w in check(flat))
    assert any("unknown direction" in w for w in check("[blah] नमस्ते साथीहरू सबैलाई"))
    assert any("words in one sentence" in w for w in check(" ".join(["शब्द"] * 25) + "।"))
    assert check(SCRIPT) == []


def test_urls_and_decimals_do_not_end_sentences():
    s = parse("Order now at kkkhane.com today, it takes 2.5 seconds. Then relax and enjoy it.")
    assert s[0]["text"] == "Order now at kkkhane.com today, it takes 2.5 seconds."


def test_auto_direct_builds_an_arc_and_respects_tags():
    from contentkit.script_direction import auto_direct, has_direction
    d = auto_direct("Tired of long queues at lunch? We fixed it for you. Order from your table in ten seconds! "
                    "Thank you for trusting us all year. Visit kkkhane.com today.", "excited")
    emos = [x["emotion"] for x in parse(d)]
    assert emos[0] == "surprised" and emos[-1] == "inspiring" and "warm" in emos
    assert has_direction(d) and not has_direction("plain words, nothing else.")
    assert auto_direct("[sad] already directed here.", "happy") == "[sad] already directed here."
    sombre = parse(auto_direct("उहाँ अब हुनुहुन्न यहाँ। हामी सधैँ सम्झिरहनेछौँ उहाँलाई। धन्यवाद सबैलाई आज।", "sad"))
    assert {x["emotion"] for x in sombre} == {"sad"}
