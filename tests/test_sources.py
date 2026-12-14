"""Free sources, licences, the SVG rasteriser and design maths (offline: HTTP is stubbed)."""
import json

import pytest
from PIL import Image

from contentkit import designkit as D, svgraster
from contentkit.sources import base, catalog, providers, icons, emoji


@pytest.fixture
def cache(tmp_path, monkeypatch):
    monkeypatch.setattr(base, "CACHE", tmp_path)
    monkeypatch.setattr(icons, "CACHE", tmp_path)
    return tmp_path


@pytest.fixture
def strict(monkeypatch):
    monkeypatch.setenv("CONTENTKIT_LICENSE_MODE", "strict")


def test_testing_mode_allows_everything_but_records_strict_verdict(cache, monkeypatch):
    monkeypatch.delenv("CONTENTKIT_LICENSE_MODE", raising=False)
    assert base.license_mode() == "testing" and base.allowed("by-nc", "client") and base.allowed("unknown", "client")
    assert not base.allowed("by-nc", "client", mode="strict")
    monkeypatch.setattr(base, "get_bytes", lambda *a, **k: b"x")
    p = base.fetch(base.Asset("openverse", "image", "https://x/nc.jpg", title="NC", license="by-nc"))
    meta = json.loads(open(str(p) + ".license.json").read())
    assert meta["license"] == "by-nc" and meta["client_ok"] is False and meta["license_mode"] == "testing"
    monkeypatch.setenv("CONTENTKIT_LICENSE_MODE", "strict")
    assert not base.allowed("by-nc", "client")


def test_license_normalising_and_policy(strict):
    n = base.norm_license
    assert [n("cc0"), n("pdm"), n("by"), n("BY-SA"), n("CC BY-NC 4.0"), n("by-nc-nd"), n("Apache 2.0"), n("OFL-1.1"),
            n("Pexels License"), n("")] == ["cc0", "pdm", "by", "by-sa", "by-nc", "by-nc-nd", "apache-2.0", "ofl",
                                           "pexels", "unknown"]
    assert base.allowed("by", "client") and not base.allowed("by-nc", "client") and not base.allowed("template", "client")
    assert base.allowed("template", "meme") and base.allowed("by-nc", "personal") and not base.allowed("unknown", "personal")


def test_openverse_parsing_and_filters(monkeypatch, strict):
    seen = {}

    def fake(url, headers=None, ttl=0, data=None):
        seen["url"] = url
        return {"results": [{"id": "1", "title": "Whoosh", "url": "https://x/a.mp3", "creator": "me", "license": "cc0",
                             "license_url": "u", "foreign_landing_url": "p", "duration": 1800, "filetype": "mp3"},
                            {"id": "2", "title": "Long", "url": "https://x/b.mp3", "license": "by", "duration": 90000}]}
    monkeypatch.setattr(providers, "get_json", fake)
    hits = providers.openverse("whoosh", "audio", 10, license="cc0", max_seconds=5)
    assert "license_type=commercial%2Cmodification" in seen["url"] and "license=cc0" in seen["url"]
    assert [h.title for h in hits] == ["Whoosh"] and hits[0].duration == 1.8 and hits[0].license == "cc0"


def test_fetch_writes_sidecar_and_credits(cache, monkeypatch):
    monkeypatch.setattr(base, "get_bytes", lambda *a, **k: b"jpegbytes")
    a = base.Asset("wikimedia", "image", "https://x/y.jpg", title="Temple", author="Ram", license="by-sa", page="https://p")
    p = base.fetch(a)
    meta = json.loads(open(str(p) + ".license.json").read())
    assert meta["license"] == "by-sa" and meta["needs_credit"] and "Ram" in meta["credit"]
    assert base.credits_for([p, p]) == [meta["credit"]]
    b = base.Asset("pexels", "image", "https://x/z.jpg", license="pexels")
    assert base.credits_for([base.fetch(b)]) == []


def test_memegen_escaping(strict):
    a = providers.memegen_render("drake", ["Cooking at home?", "Momo_House 50% off"])
    assert a.url == "https://api.memegen.link/images/drake/Cooking_at_home~q/Momo__House_50~p_off.png"
    assert a.license == "template" and not a.ok("client") and a.ok("meme")


def test_emoji_urls():
    assert emoji._urls("❤️", "noto")[0].endswith("/2764_fe0f/512.png")
    assert emoji._urls("❤️", "fluent-3d")[0].endswith("/2764-fe0f.webp")
    assert emoji._urls("🔥", "openmoji")[0].endswith("/1F525.png")
    with pytest.raises(base.SourceError):
        emoji._urls("🔥", "nope")


def test_icon_search_keeps_client_safe_monochrome(cache, monkeypatch, strict):
    cols = {"mdi": {"license": {"spdx": "Apache-2.0"}}, "noto": {"license": {"spdx": "Apache-2.0"}, "palette": True},
            "foo": {"license": {"spdx": "CC-BY-NC-4.0"}}, "iconamoon": {"license": {"spdx": "CC-BY-4.0"}}}

    def fake(url, headers=None, ttl=0, data=None):
        return cols if url.endswith("/collections") else {"icons": ["iconamoon:truck", "foo:truck", "noto:truck", "mdi:truck"]}
    monkeypatch.setattr(icons, "get_json", fake)
    assert icons.search("truck") == [("mdi:truck", "apache-2.0"), ("iconamoon:truck", "by")]


def test_svg_raster_fill_holes_stroke_and_arcs():
    ring = ('<svg viewBox="0 0 24 24"><path fill="currentColor" d="M12 2a10 10 0 1 0 0 20a10 10 0 1 0 0-20zm0 4a6 6 0 1 1 '
            '0 12a6 6 0 1 1 0-12zm0 3a3 3 0 1 0 0 6a3 3 0 1 0 0-6z"/></svg>')
    im = svgraster.render(ring, 96, "#ff0000")
    px = lambda x, y: im.getpixel((x, y))[3]
    assert px(48, 48) > 200          # island inside the hole is filled
    assert px(48, 48 - 20) < 40      # the hole stays empty
    assert px(48, 48 - 38) > 200     # outer ring
    stroke = '<svg viewBox="0 0 24 24"><g fill="none" stroke="currentColor" stroke-width="2"><line x1="2" y1="12" x2="22" y2="12"/></g></svg>'
    s = svgraster.render(stroke, 48)
    assert s.getpixel((24, 24))[3] > 200 and s.getpixel((24, 4))[3] == 0


def test_designkit():
    assert D.from_oklch(*D.to_oklch("#ff5e3a")) == "#ff5e3a"
    assert abs(D.contrast("#777777", "#ffffff") - 4.48) < 0.01
    assert D.apca("#ffffff", "#000000") < -100 and D.apca("#000000", "#ffffff") > 100
    assert D.readable(D.fix("#ffc0b0", "#ffffff", 24), "#ffffff", 24)
    sc = D.scale("#2563eb")
    assert D.to_oklch(sc[50])[0] > D.to_oklch(sc[500])[0] > D.to_oklch(sc[950])[0]
    assert len(D.harmony("#e4572e", "triadic")) == 3 and D.type_scale(32)["body"] == 32
    issues = D.check_hierarchy([{"role": "headline", "size": 120, "color": "#111"}, {"role": "sub", "size": 110, "color": "#111"}])
    assert issues and "too close" in issues[0]


def test_palette_from_image(tmp_path):
    im = Image.new("RGB", (100, 100), "#1e88e5")
    im.paste(Image.new("RGB", (100, 30), "#ffb300"), (0, 0))
    im.save(tmp_path / "p.png")
    cols = D.from_image(tmp_path / "p.png", 2)
    assert D.contrast(cols[0], "#1e88e5") < 1.1 and D.contrast(cols[1], "#ffb300") < 1.1


def test_catalog_is_complete_and_honest():
    ids = [c["id"] for c in catalog.C]
    assert len(ids) == len(set(ids)) and len(ids) >= 50
    for c in catalog.C:
        assert c["status"] in ("built", "key", "manual", "library", "reference", "excluded")
        assert c["client"] in ("yes", "credit", "no", "check") and c["url"].startswith("http")
        if c["status"] == "key":
            assert c["env"]
    built = {c["id"] for c in catalog.C if c["status"] in ("built", "key")}
    assert {"openverse", "wikimedia", "iconify", "fontsource", "memegen", "fluent-3d", "pexels"} <= built
    assert "| Resource |" in catalog.table()


def test_recipe_search_resolves_to_files(monkeypatch, tmp_path):
    from contentkit import video, sources
    a = base.Asset("openverse", "image", "https://x/t.jpg", title="t", license="cc0", width=1000, height=1600)
    monkeypatch.setattr(sources, "find", lambda kind, q, **k: [a])
    monkeypatch.setattr(sources, "get", lambda asset, folder=None: tmp_path / "t.jpg")
    r = {"format": "reel", "scenes": [{"image": {"search": "temple at dawn"}, "duration": 2}]}
    used = video.resolve_sources(r, log=lambda *_: None)
    assert r["scenes"][0]["image"] == str(tmp_path / "t.jpg") and used == [str(tmp_path / "t.jpg")]


def test_find_says_which_key_is_missing_and_reads_secrets_env(tmp_path, monkeypatch):
    from contentkit import sources
    monkeypatch.setenv("HOME", str(tmp_path))
    for env in ("PEXELS_API_KEY", "PIXABAY_API_KEY"):
        monkeypatch.delenv(env, raising=False)
    with pytest.raises(sources.SourceError, match="PEXELS_API_KEY or PIXABAY_API_KEY"):
        sources.find("video", "ocean")
    (tmp_path / ".contentkit").mkdir()
    (tmp_path / ".contentkit" / "secrets.env").write_text("PEXELS_API_KEY=abc\n")
    assert base.key("PEXELS_API_KEY") == "abc"
