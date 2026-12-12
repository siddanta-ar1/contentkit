"""Devanagari fonts from Fontsource come per script; the Devanagari file has no ASCII punctuation, so it is merged
with the Latin file ('?' ',' '+' '%' drew as boxes in Nepali headlines)."""
from pathlib import Path

from contentkit import fonts

BUNDLED = Path(fonts.__file__).parent / "assets" / "fonts"


class FakeSource:
    def __init__(self, files, fail_latin=False):
        self.files, self.fail_latin = files, fail_latin

    def get(self, family, weight, style, subset):
        if subset == "latin" and self.fail_latin:
            raise OSError("offline")
        return self.files[subset]


def test_merged_font_has_both_scripts_glyphs(tmp_path):
    from fontTools.ttLib import TTFont
    deva = tmp_path / "x-devanagari.ttf"            # stand-ins: two bundled faces with the same units per em
    TTFont(BUNDLED / "Anton-Regular.ttf").save(deva)
    out = fonts._devanagari_with_latin(FakeSource({"devanagari": deva, "latin": BUNDLED / "Anton-Regular.ttf"}),
                                       "X", 400, "normal")
    assert out.name.endswith("+latin.ttf") and out.exists()
    assert ord("?") in TTFont(out).getBestCmap()
    # cached: the second call does not fetch again
    assert fonts._devanagari_with_latin(FakeSource({"devanagari": deva}), "X", 400, "normal") == out


def test_offline_keeps_the_devanagari_file(tmp_path):
    deva = tmp_path / "y-devanagari.ttf"
    deva.write_bytes((BUNDLED / "Anton-Regular.ttf").read_bytes())
    assert fonts._devanagari_with_latin(FakeSource({"devanagari": deva}, fail_latin=True), "Y", 400, "normal") == deva
