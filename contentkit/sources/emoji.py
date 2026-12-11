"""Emoji artwork by code point, from open sets, so an emoji looks the same on every machine.

  fluent-3d      Microsoft Fluent Emoji 3D (MIT), via the @lobehub/fluent-emoji-3d package    sticker look
  noto           Google Noto Emoji (Apache 2.0) 512 px                                       flat, clean
  noto-animated  Google Noto Animated Emoji (CC BY 4.0) GIF / WebP / Lottie                  moving stickers
  twemoji        Twemoji, jdecked fork (graphics CC BY 4.0) SVG                              flat
  openmoji       OpenMoji (CC BY-SA 4.0) 618 px                                              outlined
"""
from .base import Asset, SourceError, fetch

SETS = {
    "fluent-3d": ("mit", "https://github.com/microsoft/fluentui-emoji"),
    "noto": ("apache-2.0", "https://github.com/googlefonts/noto-emoji"),
    "noto-animated": ("by", "https://googlefonts.github.io/noto-emoji-animation/"),
    "twemoji": ("by", "https://github.com/jdecked/twemoji"),
    "openmoji": ("by-sa", "https://openmoji.org/"),
}


def codepoints(char, keep_fe0f=True):
    cps = [f"{ord(c):x}" for c in char]
    return cps if keep_fe0f else [c for c in cps if c != "fe0f"]


def _urls(char, emoji_set, animated_ext="gif"):
    full, bare = codepoints(char), codepoints(char, False)
    if emoji_set == "fluent-3d":
        return [f"https://cdn.jsdelivr.net/npm/@lobehub/fluent-emoji-3d@1.1.0/assets/{'-'.join(v)}.webp"
                for v in (full, bare, bare + ["fe0f"])]
    if emoji_set == "noto":
        return [f"https://fonts.gstatic.com/s/e/notoemoji/latest/{'_'.join(v)}/512.png" for v in (full, bare)]
    if emoji_set == "noto-animated":
        return [f"https://fonts.gstatic.com/s/e/notoemoji/latest/{'_'.join(v)}/512.{animated_ext}" for v in (full, bare)]
    if emoji_set == "twemoji":
        return [f"https://cdn.jsdelivr.net/gh/jdecked/twemoji@15.1.0/assets/svg/{'-'.join(v)}.svg" for v in (bare, full)]
    if emoji_set == "openmoji":
        return [f"https://cdn.jsdelivr.net/gh/hfg-gmuend/openmoji@15.1.0/color/618x618/{'-'.join(v).upper()}.png"
                for v in (full, bare)]
    raise SourceError(f"unknown emoji set '{emoji_set}': {', '.join(SETS)}")


def get(char, emoji_set="fluent-3d", animated_ext="gif"):
    """Local file for one emoji in a set (downloaded once, with its licence sidecar)."""
    lic, page = SETS[emoji_set] if emoji_set in SETS else (None, None)
    last = None
    for url in _urls(char, emoji_set, animated_ext):
        a = Asset(emoji_set, "emoji", url, title=f"emoji {'-'.join(codepoints(char, False))}",
                  author={"fluent-3d": "Microsoft", "noto": "Google", "noto-animated": "Google",
                          "twemoji": "Twitter / jdecked", "openmoji": "OpenMoji (HfG Schwäbisch Gmünd)"}[emoji_set],
                  license=lic, page=page)
        try:
            return fetch(a)
        except SourceError as e:
            last = e
    raise SourceError(f"{char!r} is not in {emoji_set}: {last}")
