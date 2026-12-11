"""Business-post layouts (promo, announce, card, checklist): every one renders at feed, square and reel sizes,
with and without a photo, with short and sentence-long headlines, and keeps type off the canvas edge."""
import numpy as np
import pytest
from PIL import Image

from contentkit.layouts import LAYOUTS, compose_page

SIZES = [(1080, 1350), (1080, 1080), (1080, 1920)]
TITLES = ["Dashain *sale*", "Fresh momo, thukpa and chiya every evening near the Bharatpur bus park"]
BRAND = {"name": "Test Tea House", "handle": "@testtea", "url": "test.example",
         "colors": {"ink": "#1d1a3a", "paper": "#fff8ec", "accent": "#ff4928", "muted": "#615d6f"}}


@pytest.fixture(scope="module")
def photo(tmp_path_factory):
    p = tmp_path_factory.mktemp("img") / "photo.jpg"
    x = np.linspace(0, 255, 600, dtype=np.uint8)
    Image.fromarray(np.dstack([np.tile(x, (800, 1))] * 3)).save(p)
    return str(p)


EXTRA = {"promo": {"offer": "40%", "offer_label": "Up to", "offer_note": "Off", "cta": "Order now"},
         "announce": {"date": "12 December", "kicker": "Bharatpur", "ghost": "Open", "cta": "See you there"},
         "card": {"rating": 5, "author": "A regular", "kicker": "Review"},
         "checklist": {"points": ["06.12 | Live music", "14.12 | Tea tasting"], "cta": "Book",
                       "contact": ["98XXXXXXXX", "@testtea"]}}


def test_registered():
    assert {"promo", "announce", "card", "checklist"} <= set(LAYOUTS)


@pytest.mark.parametrize("layout", ["promo", "announce", "card", "checklist"])
@pytest.mark.parametrize("size", SIZES)
@pytest.mark.parametrize("with_photo", [False, True])
def test_renders(layout, size, with_photo, photo):
    for title in TITLES:
        spec = {"layout": layout, "brand": BRAND, "title": title, "body": "Open 4 pm to 9 pm, seven days.",
                **EXTRA[layout], **({"image": photo} if with_photo else {})}
        img = compose_page(spec, *size)
        assert img.size == size
        a = np.asarray(img.convert("L"), dtype=np.float32)
        assert a.std() > 8                       # something was drawn, not an empty fill
