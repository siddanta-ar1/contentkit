"""Fontsource discovery, svgl logos, pureadmin icons, Zenora UI: offline (HTTP stubbed), both licence modes."""
import json
from pathlib import Path

import pytest

from contentkit import cli, sources
from contentkit.sources import base, fonts, pureadmin, svgl, zenora

FIX = json.loads((Path(__file__).parent / "fixtures" / "fontsource_pairings.json").read_text())


@pytest.fixture
def cache(tmp_path, monkeypatch):
    monkeypatch.setattr(base, "CACHE", tmp_path)
    monkeypatch.delenv("CONTENTKIT_LICENSE_MODE", raising=False)
    return tmp_path


@pytest.fixture
def strict(monkeypatch):
    monkeypatch.setenv("CONTENTKIT_LICENSE_MODE", "strict")


def stub(monkeypatch, module, fn):
    seen = []

    def fake(url, headers=None, ttl=0, data=None):
        seen.append(url)
        return fn(url)
    monkeypatch.setattr(module, "get_json", fake)
    return seen


# --- fonts ------------------------------------------------------------------------------------------

def test_font_search_sends_api_filters(cache, monkeypatch):
    seen = stub(monkeypatch, fonts, lambda url: [FIX["mukta"], FIX["noto-sans-devanagari"], FIX["hind"]])
    rows = fonts.search("noto", subset="devanagari", variable=True, category="sans-serif", weight=700, n=5)
    assert seen[0].startswith("https://api.fontsource.org/v1/fonts?")
    for part in ("subsets=devanagari", "variable=true", "category=sans-serif", "weights=700"):
        assert part in seen[0]
    assert [r["id"] for r in rows] == ["noto-sans-devanagari"]
    assert set(rows[0]) == {"id", "family", "subsets", "weights", "variable", "category", "license"}
    fonts.search()
    assert seen[-1] == "https://api.fontsource.org/v1/fonts?"          # no filters -> no params
    with pytest.raises(base.SourceError):
        fonts.search(category="fancy")


def test_pairings_exist_on_fontsource(cache, monkeypatch):
    """Every curated pairing is a real Fontsource family (recorded API answers in tests/fixtures)."""
    for p in fonts.pairings():
        d, l = FIX[fonts.font_id(p["devanagari"])], FIX[fonts.font_id(p["latin"])]
        assert "devanagari" in d["subsets"] and "latin" in l["subsets"]
        assert d["license"] == l["license"] == "OFL-1.1"
    assert {p["latin"] for p in fonts.pairings(devanagari=False)} == {p["latin"] for p in fonts.PAIRINGS}
    stub(monkeypatch, fonts, lambda url: FIX.get(url.rsplit("/", 1)[-1]))
    assert fonts.pick_pairing()["devanagari"] == "Mukta"
    assert fonts.pick_pairing("serif")["devanagari"] == "Tiro Devanagari Hindi"


def test_font_search_cli_json(cache, monkeypatch, capsys):
    stub(monkeypatch, fonts, lambda url: [FIX["mukta"]])
    cli.main(["font", "search", "--subset", "devanagari", "--json", "-n", "3"])
    assert json.loads(capsys.readouterr().out)[0]["family"] == "Mukta"


# --- svgl logos -------------------------------------------------------------------------------------

SVGL = [{"id": 99, "title": "Google Play", "category": ["Marketplace", "Google"],
         "route": "https://svgl.app/library/googleplay.svg",
         "wordmark": {"light": "https://svgl.app/library/gp-wl.svg", "dark": "https://svgl.app/library/gp-wd.svg"},
         "url": "https://play.google.com"},
        {"id": 170, "title": "Playwright", "category": "Framework", "route": "https://svgl.app/library/playwright.svg",
         "url": "https://playwright.dev/"}]


def test_logo_assets_are_trademarks(cache, monkeypatch):
    seen = stub(monkeypatch, svgl, lambda url: SVGL)
    hits = svgl.search("google play")
    assert "search=google+play" in seen[0] and [h.title for h in hits] == ["Google Play"]
    a = hits[0]
    assert a.trademark and a.license == "trademark" and a.kind == "logo" and a.ext == "svg"
    assert a.extra["license_text"] == "trademark (svgl.app, logo belongs to Google Play)"
    assert a.extra["wordmark_dark"].endswith("gp-wd.svg")
    assert not a.ok("client", mode="strict")
    assert svgl.search("coffee") == []                    # generic words do not match brand titles


def test_logo_download_gated_in_strict_and_recorded(cache, monkeypatch, strict):
    stub(monkeypatch, svgl, lambda url: SVGL)
    monkeypatch.setattr(base, "get_bytes", lambda *a, **k: b"<svg/>")
    hits = sources.find("logo", "google play")
    assert hits and hits[0].trademark                   # listed even though strict ok("client") is False
    assert "svgl" not in sum((v for k, v in sources.ORDER.items() if k != "logo"), [])
    with pytest.raises(base.SourceError, match="nominative"):
        sources.get(hits[0])
    meta = json.loads(Path(str(sources.get(hits[0], nominative=True)) + ".license.json").read_text())
    assert meta["extra"]["nominative_use"] is True and meta["extra"]["trademark"] and meta["client_ok"] is False


def test_logo_usable_in_testing_mode(cache, monkeypatch):
    stub(monkeypatch, svgl, lambda url: SVGL)
    monkeypatch.setattr(base, "get_bytes", lambda *a, **k: b"<svg/>")
    p = sources.get(svgl.search("google play")[0])
    meta = json.loads(Path(str(p) + ".license.json").read_text())
    assert meta["license_mode"] == "testing" and meta["extra"]["nominative_use"] is False


def test_logo_mentions():
    assert svgl.mentions("Download it on Google Play or the App Store, pay with PayPal") == \
        ["Google Play", "App Store", "PayPal"]
    assert svgl.mentions("Search on Google and follow us on Instagram") == ["Google", "Instagram"]
    assert svgl.mentions("an uberly good stripey cake") == []


# --- pureadmin icons --------------------------------------------------------------------------------

PA = {"results": [
    {"id": 1, "name": "Truck", "style": "filled", "icon_set": "fontawesome", "svg_url": "/icons/fontawesome/filled/truck.svg"},
    {"id": 2, "name": "Truck", "style": "outline", "icon_set": "remix", "svg_url": "/icons/remix/outline/truck.svg"},
    {"id": 3, "name": "Truck", "style": "outline", "icon_set": "bootstrap", "svg_url": "/icons/bootstrap/outline/truck.svg"},
]}


def test_pureadmin_set_licences_strict(cache, monkeypatch, strict):
    stub(monkeypatch, pureadmin, lambda url: PA)
    hits = pureadmin.search("truck")
    assert [h.extra["icon_set"] for h in hits] == ["bootstrap", "fontawesome"]     # remix excluded, CC BY last
    fa = hits[1]
    assert fa.url == "https://icons.pureadmin.io/icons/fontawesome/filled/truck.svg"
    assert fa.license == "by" and fa.needs_credit and "Font Awesome Free" in fa.extra["attribution"]
    assert all(lic[4] for lic in pureadmin.SET_LICENCE.values() if lic[0] == "by")  # CC BY sets carry attribution


def test_pureadmin_testing_keeps_unknown_sets_and_records(cache, monkeypatch):
    stub(monkeypatch, pureadmin, lambda url: PA)
    monkeypatch.setattr(base, "get_bytes", lambda *a, **k: b"<svg/>")
    hits = pureadmin.search("truck")
    assert [h.extra["icon_set"] for h in hits] == ["bootstrap", "fontawesome", "remix"]
    meta = json.loads(Path(str(base.fetch(hits[1])) + ".license.json").read_text())
    assert meta["needs_credit"] and meta["extra"]["attribution"].startswith("Icons: Font Awesome")
    meta = json.loads(Path(str(base.fetch(hits[2])) + ".license.json").read_text())
    assert meta["license"] == "unknown" and meta["extra"]["licence_known"] is False and meta["client_ok"] is False


# --- Zenora UI --------------------------------------------------------------------------------------

ZEN_LIST = {"count": 2, "components": [
    {"slug": "text-scramble", "name": "Text Scramble", "category": "Typography", "description": "d", "props": ["text"]},
    {"slug": "grid-infinite", "name": "Infinite Drag Grid", "category": "Galleries", "description": "d", "props": []}]}
ZEN_ONE = {"slug": "text-scramble", "name": "Text Scramble", "category": "Typography", "fileName": "TextScramble.tsx",
           "code": "export default 1", "files": [{"name": "TextScramble.tsx", "code": "export default 1", "isEntry": True}],
           "props": [{"key": "text"}], "dependencies": []}


def test_zenora_list_and_reference_only_in_strict(cache, monkeypatch, tmp_path, strict):
    stub(monkeypatch, zenora, lambda url: ZEN_LIST if url.endswith("/components") else ZEN_ONE)
    assert [c["slug"] for c in zenora.components("typography")] == ["text-scramble"]
    folder = zenora.get("text-scramble", tmp_path / "ui")
    note = (folder / "REFERENCE-ONLY.md").read_text()
    assert "licence unknown: all rights reserved by default; do not ship in client work" in note.lower()
    meta = json.loads((folder / "TextScramble.tsx.license.json").read_text())
    assert meta["client_ok"] is False and meta["license"] == "unknown" and meta["reference_only"] is True
    assert (folder / "TextScramble.tsx").read_text() == "export default 1"
    with pytest.raises(base.SourceError):
        zenora.get("../etc", tmp_path)


def test_zenora_usable_in_testing_mode(cache, monkeypatch, tmp_path):
    stub(monkeypatch, zenora, lambda url: ZEN_ONE)
    folder = zenora.get("text-scramble", tmp_path)
    assert not (folder / "REFERENCE-ONLY.md").exists()
    meta = json.loads((folder / "TextScramble.tsx.license.json").read_text())
    assert meta["client_ok"] is False and meta["reference_only"] is False   # still recorded for strict later


def test_sources_lists_new_providers(capsys, monkeypatch):
    monkeypatch.delenv("CONTENTKIT_LICENSE_MODE", raising=False)
    cli.main(["sources"])
    out = capsys.readouterr().out
    assert "licence mode: testing" in out
    for name in ("svgl", "pureadmin", "zenora-ui"):
        assert name in out


# --- rendering: logo element, local SVG icons ---------------------------------------------------------

SVG = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="#ea4335" d="M2 2h10v20H2z"/>'
       '<path fill="currentColor" d="M12 2h10v20H12z"/></svg>')


def test_logo_element_keeps_colours_and_icons_take_local_svgs(tmp_path):
    from PIL import Image
    from contentkit import elements
    from contentkit.brand import load_brand
    from contentkit.sources import icons
    f = tmp_path / "mark.svg"
    f.write_text(SVG)
    brand = load_brand({"preset": "fresh"})
    plain = elements.draw({"type": "logo", "file": str(f)}, 1080, 1920, brand)
    assert isinstance(plain, Image.Image) and plain.getbbox()
    r, g, b, a = plain.getpixel((plain.width // 4, plain.height // 2))
    assert a > 200 and r > 200 and g < 120                     # the mark's own red, not recoloured
    pill = elements.draw({"type": "logo", "file": str(f), "text": "Available on Google Play"}, 1080, 1920, brand)
    assert pill.width > pill.height * 3
    assert icons.svg(str(f)) == SVG                              # pureadmin downloads render like Iconify names
    with pytest.raises(SystemExit):
        elements.draw({"type": "logo"}, 1080, 1920, brand)
