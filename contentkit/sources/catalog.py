"""Every free resource we researched (2026-12-11), with how we use it and what its licence allows.

status   built     wired into contentkit (search / fetch / render)
         key       built, switches on when its free key is in ~/.contentkit/keys.env
         manual    no API: download by hand, then import (sfx import, fonts, LUTs ...)
         library   code we can depend on (local, no network)
         reference knowledge / tool to read, not an asset source
         excluded  looked at and ruled out (reason in notes)
client   yes | credit (allowed with a credit line) | no (meme/personal only) | check (per item)
"""

C = []


def add(id, kind, name, url, status, license, client, notes="", env=""):
    C.append({"id": id, "kind": kind, "name": name, "url": url, "status": status, "license": license,
              "client": client, "notes": notes, "env": env})


# media search hubs
add("openverse", "images+audio", "Openverse (WordPress)", "https://api.openverse.org/v1/", "built",
    "CC0 / PD / CC BY / BY-SA (per item)", "credit", "800M+ CC works from Flickr, Wikimedia, museums, Freesound, "
    "Jamendo; anonymous access is rate-limited; filters license_type=commercial,modification")
add("wikimedia", "images", "Wikimedia Commons", "https://commons.wikimedia.org/w/api.php", "built",
    "per file (CC BY-SA, CC BY, PD, CC0)", "credit", "100M+ files; strong on Nepal places and culture")
add("pexels", "images+video", "Pexels API", "https://www.pexels.com/api/", "key", "Pexels License", "yes",
    "200 req/h, 20k/month; best free vertical stock video; no attribution required (appreciated)", "PEXELS_API_KEY")
add("pixabay", "images+video", "Pixabay API", "https://pixabay.com/api/docs/", "key", "Pixabay Content License",
    "yes", "100 req/min; cache 24 h; no mass downloads; people/brands in shot may need releases", "PIXABAY_API_KEY")
add("unsplash", "images", "Unsplash API", "https://unsplash.com/developers", "key", "Unsplash License", "credit",
    "50 req/h in demo; credit photographer + Unsplash; ping download_location when used", "UNSPLASH_ACCESS_KEY")
add("nasa", "images", "NASA Image and Video Library", "https://images.nasa.gov/docs/images.nasa.gov_api_docs.pdf",
    "built", "public domain (mostly)", "yes", "no NASA logos or implied endorsement; some items credit third parties")
add("smithsonian", "images", "Smithsonian Open Access", "https://edan.si.edu/openaccess/apidocs/", "reference",
    "CC0", "yes", "needs an api.data.gov key; 4.5M+ CC0 items (not wired yet)", "SI_API_KEY")
# art (CC0 museums)
add("met", "art", "The Met Collection API", "https://metmuseum.github.io/", "built", "CC0 (Open Access)", "yes",
    "search moved to /v1.1/search (paged) on 2026-10-01")
add("artic", "art", "Art Institute of Chicago API", "https://api.artic.edu/docs/", "reference", "CC0 images", "yes",
    "search API works, but its IIIF image server refuses non-browser clients (HTTP 403, 2026-12): open the artwork "
    "page and download by hand; contentkit does not work around the block")
add("cleveland", "art", "Cleveland Museum of Art Open Access", "https://openaccess-api.clevelandart.org/", "built",
    "CC0", "yes", "64k+ records, cc0=1 filter")
add("rijksmuseum", "art", "Rijksmuseum API", "https://data.rijksmuseum.nl/", "reference", "CC0 (public domain works)",
    "yes", "free key; not wired yet")
# memes and gifs
add("memegen", "memes", "memegen.link", "https://api.memegen.link/docs/", "built", "service MIT; frames: third-party",
    "no", "200+ templates rendered by URL; template frames are film/TV/web images: meme use only")
add("imgflip", "memes", "Imgflip get_memes", "https://imgflip.com/api", "built", "frames: third-party", "no",
    "top 100 templates, no key; caption_image needs an Imgflip login (not used)")
add("giphy", "gifs", "GIPHY API", "https://developers.giphy.com/", "key", "GIPHY terms; content third-party", "no",
    "GIFs + transparent stickers; show 'Powered by GIPHY'; pricing changed in 2025-26: check your plan", "GIPHY_API_KEY")
add("klipy", "gifs", "KLIPY API", "https://partner.klipy.com/", "reference", "KLIPY terms", "no",
    "free GIF/sticker/meme API that replaced Tenor for Discord and Ghost; ads in results; not wired yet", "KLIPY_API_KEY")
add("tenor", "gifs", "Tenor API", "https://tenor.com/gifapi", "excluded", "-", "no",
    "Google shut the public API down on 2026-06-30")
add("knowyourmeme", "memes", "Know Your Meme", "https://knowyourmeme.com/", "reference", "editorial", "no",
    "meme origins and context for scripts; no API")
add("reddit", "memes", "Reddit API", "https://www.reddit.com/dev/api/", "excluded", "Reddit Data API terms", "no",
    "commercial use needs an agreement; posts are third-party content")
# emoji, icons, stickers, illustrations
add("fluent-3d", "emoji", "Microsoft Fluent Emoji 3D", "https://github.com/microsoft/fluentui-emoji", "built", "MIT",
    "yes", "default emoji set; served by code point from @lobehub/fluent-emoji-3d@1.1.0 (MIT)")
add("noto", "emoji", "Google Noto Emoji", "https://github.com/googlefonts/noto-emoji", "built", "Apache 2.0", "yes", "")
add("noto-animated", "emoji", "Noto Animated Emoji", "https://googlefonts.github.io/noto-emoji-animation/", "built",
    "CC BY 4.0", "credit", "GIF / WebP / Lottie per emoji: moving stickers")
add("twemoji", "emoji", "Twemoji (jdecked fork)", "https://github.com/jdecked/twemoji", "built", "CC BY 4.0", "credit", "")
add("openmoji", "emoji", "OpenMoji", "https://openmoji.org/", "built", "CC BY-SA 4.0", "credit", "")
add("iconify", "icons", "Iconify API", "https://iconify.design/docs/api/", "built", "per set (MIT, Apache, OFL, CC BY ...)",
    "check", "200k+ icons from 150+ sets; contentkit keeps client-safe monochrome sets and renders SVG itself")
add("mdi", "icons", "Material Design Icons", "https://pictogrammers.com/library/mdi/", "built", "Apache 2.0", "yes", "via Iconify")
add("tabler", "icons", "Tabler Icons", "https://tabler.io/icons", "built", "MIT", "yes", "via Iconify")
add("lucide", "icons", "Lucide", "https://lucide.dev/", "built", "ISC", "yes", "via Iconify")
add("phosphor", "icons", "Phosphor Icons", "https://phosphoricons.com/", "built", "MIT", "yes", "via Iconify (ph:)")
add("simple-icons", "icons", "Simple Icons (brand logos)", "https://simpleicons.org/", "reference", "CC0 (logos are trademarks)",
    "check", "brand marks: only to say 'find us on X', never to imply endorsement")
add("svgl", "logos", "svgl brand logos", "https://svgl.app/api", "built",
    "trademark (logo belongs to its company)", "check",
    "~700 SVG marks + wordmarks; `contentkit find logo <name>`; strict mode: download only with --nominative "
    "(the piece refers to that company); testing mode: usable, trademark recorded")
add("pureadmin", "icons", "icons.pureadmin.io", "https://icons.pureadmin.io/", "built",
    "per set (MIT, Apache, ISC, CC BY 4.0 for Font Awesome / Solar)", "check",
    "secondary icon search after Iconify: `contentkit icon search <q> --source pureadmin`; licence from "
    "contentkit's SET_LICENCE table; strict mode drops sets not in it (e.g. remix)")
add("zenora-ui", "ui code", "Zenora UI components", "https://zenora-ui.vercel.app/", "built",
    "none stated (all rights reserved by default)", "no",
    "42 animated React/TSX components; `contentkit ui list|get`; reference only in strict mode (REFERENCE-ONLY.md)")
add("dicebear", "avatars", "DiceBear avatars", "https://www.dicebear.com/", "built", "per style (several CC0)", "check",
    "placeholder people for mockups; contentkit marks CC0 styles")
add("undraw", "illustrations", "unDraw", "https://undraw.co/license", "manual", "unDraw license (free, no credit)", "yes",
    "colourable SVG scenes; no bulk scraping or competing library")
add("open-peeps", "illustrations", "Open Peeps / Humaaans", "https://www.openpeeps.com/", "manual", "CC0", "yes", "")
add("lottiefiles", "lottie", "LottieFiles free animations", "https://lottiefiles.com/free-animations", "manual",
    "Lottie Simple License", "yes", "free animations allow commercial use; API goes through IconScout credits")
add("hero-patterns", "backgrounds", "Hero Patterns", "https://heropatterns.com/", "manual", "CC BY 4.0", "credit", "SVG patterns")
# sound and music
add("freesound", "sfx", "Freesound APIv2", "https://freesound.org/docs/api/", "key", "per sound (CC0 / BY / BY-NC)", "check",
    "contentkit keeps CC0 only; previews need just a token; originals need OAuth", "FREESOUND_API_KEY")
add("openverse-audio", "sfx", "Openverse audio (CC0 filter)", "https://api.openverse.org/v1/audio/", "built", "CC0", "yes",
    "keyless route to Freesound's CC0 sounds: `contentkit sfx openverse`")
add("kenney", "sfx", "Kenney audio packs", "https://kenney.nl/assets/category:Audio", "manual", "CC0", "yes",
    "interface, impact, UI, digital, casino packs: `contentkit sfx get kenney-impact`")
add("sonniss", "sfx", "Sonniss GDC bundles", "https://gdc.sonniss.com/", "manual", "royalty-free, no credit", "yes",
    "tens of GB of pro sound effects each year")
add("jamendo", "music", "Jamendo API", "https://developers.jamendo.com/v3.0", "key", "per track (CC BY ... BY-NC-ND)",
    "check", "contentkit keeps BY / BY-SA tracks for client work", "JAMENDO_CLIENT_ID")
add("ccmixter", "music", "ccMixter", "https://ccmixter.org/", "reference", "per track CC", "check", "")
add("incompetech", "music", "Incompetech (Kevin MacLeod)", "https://incompetech.com/music/", "manual", "CC BY 4.0",
    "credit", "")
add("youtube-audio-library", "music", "YouTube Audio Library", "https://studio.youtube.com/", "manual", "YouTube terms",
    "check", "free inside YouTube; some tracks need credit")
add("pixabay-music", "music", "Pixabay music + sound effects", "https://pixabay.com/music/", "manual",
    "Pixabay Content License", "yes", "no API for audio; pick by hand")
add("mixkit", "sfx", "Mixkit", "https://mixkit.co/free-sound-effects/", "manual", "Mixkit licence", "yes",
    "free in videos; no redistribution or bulk download")
add("zapsplat", "sfx", "Zapsplat", "https://www.zapsplat.com/", "excluded", "free tier needs credit", "credit",
    "credit on every use and download limits: ruled out for automation")
add("bbc-sfx", "sfx", "BBC Sound Effects", "https://sound-effects.bbcrewind.co.uk/", "excluded", "RemArc (non-commercial)",
    "no", "personal / educational only")
# fonts and type
add("fontsource", "fonts", "Fontsource API", "https://fontsource.org/docs/api/fonts", "built", "mostly SIL OFL 1.1",
    "yes", "1,900+ families by name, no key; contentkit fetches missing brand fonts automatically; "
    "`contentkit font search --subset devanagari`; fonts.pairings() for Devanagari + Latin")
add("google-fonts", "fonts", "Google Fonts (google/fonts)", "https://github.com/google/fonts", "library", "OFL / Apache",
    "yes", "lts-studio brand_system pulls full families from GitHub")
add("bunny-fonts", "fonts", "Bunny Fonts", "https://fonts.bunny.net/", "reference", "same files as Google Fonts", "yes",
    "GDPR-friendly CSS host for websites")
add("typescale", "type", "Modular type scales", "https://typescale.com/", "built", "-", "yes", "designkit.type_scale()")
add("utopia", "type", "Utopia fluid type", "https://utopia.fyi/", "reference", "-", "yes", "fluid scale for responsive pages")
# colour
add("oklch", "color", "OKLCH palettes + APCA/WCAG contrast", "https://oklch.com/", "built", "-", "yes",
    "designkit: harmony, scale, from_image, apca, fix (local maths, no network)")
add("colormind", "color", "Colormind API", "http://colormind.io/api-access/", "excluded", "non-commercial", "no",
    "commercial apps must ask first; local OKLCH harmonies replace it")
add("thecolorapi", "color", "The Color API", "https://www.thecolorapi.com/", "reference", "free", "yes",
    "colour names and schemes; not needed with designkit")
add("coolors", "color", "Coolors / Adobe Color / Color Hunt", "https://coolors.co/", "reference", "-", "yes",
    "palette inspiration; no public API")
# motion, transitions, video
add("gl-transitions", "transitions", "GL Transitions", "https://gl-transitions.com/", "reference", "MIT (each shader)",
    "yes", "100+ GLSL transitions; needs a GL renderer (custom ffmpeg or Node); motionfx covers the common ones")
add("remotion", "video", "Remotion", "https://www.remotion.dev/", "reference",
    "free for individuals and companies up to 3 people; company licence above",
    "check", "React video framework; official agent skills: npx skills add remotion-dev/skills")
add("motion-canvas", "video", "Motion Canvas", "https://motioncanvas.io/", "reference", "MIT", "yes",
    "TypeScript animation library: an MIT alternative to Remotion")
add("hyperframes", "video", "HyperFrames (HeyGen)", "https://github.com/heygen-com/hyperframes", "library", "Apache 2.0",
    "yes", "HTML + GSAP -> MP4; already used by lts-studio motion cards")
add("lottie-render", "video", "rlottie / python-lottie", "https://github.com/Samsung/rlottie", "reference",
    "MIT / AGPL (python-lottie)", "check", "render Lottie JSON to frames")
# words, dates, misc
add("datamuse", "words", "Datamuse API", "https://www.datamuse.com/api/", "built", "free, no key", "yes",
    "synonyms, rhymes, related words for hooks; 100k req/day")
add("nager", "dates", "Nager.Date", "https://date.nager.at/", "built", "MIT", "yes",
    "public holidays, no key; does not cover Nepal (falls back to Calendarific)")
add("calendarific", "dates", "Calendarific", "https://calendarific.com/", "key", "free tier needs attribution", "credit",
    "Nepal holidays and festivals; 500 calls/month free", "CALENDARIFIC_API_KEY")
add("python-holidays", "dates", "python-holidays", "https://github.com/vacanza/holidays", "library", "MIT", "yes",
    "offline holiday tables incl. Nepal")
add("rembg", "tools", "rembg background removal", "https://github.com/danielgatis/rembg", "library", "MIT", "yes",
    "local cut-outs for stickers and product shots")
add("libretranslate", "tools", "LibreTranslate", "https://libretranslate.com/", "reference", "AGPL (self-host)", "yes",
    "translation if self-hosted")
add("openstreetmap", "maps", "OpenStreetMap tiles", "https://operations.osmfoundation.org/policies/tiles/",
    "reference", "ODbL (credit)", "credit", "location cards; heavy use needs your own tile server")


def by_status(*statuses):
    return [c for c in C if c["status"] in statuses]


def table():
    rows = ["| Resource | Kind | Status | Licence | Client work | Notes |", "|---|---|---|---|---|---|"]
    for c in C:
        rows.append(f"| [{c['name']}]({c['url']}) | {c['kind']} | {c['status']}"
                    f"{' (`' + c['env'] + '`)' if c['env'] else ''} | {c['license']} | {c['client']} | {c['notes']} |")
    return "\n".join(rows)
