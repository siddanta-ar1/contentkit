# Free sources: media, icons, emoji, fonts, memes, sound, colour

contentkit pulls from 67 researched free resources (checked 2026-12-11), so a recipe doesn't
need everything made by hand. Status: 24 built in, 7 built and switched on by a free key,
10 manual downloads, 4 libraries, 17 reference only, and 5 ruled out (with the reason).

Every file a source hands back is cached in `~/.contentkit/sources` with a `.license.json` beside it: source,
author, licence, licence URL, landing page and a ready credit line. A render that used anything needing credit
writes `<video>.credits.txt`. Put those lines in the caption.

## Licence policy (`use:` in a recipe, `--use` on the command line)

| Use | Allowed | For |
|---|---|---|
| `client` (default) | CC0, public domain, CC BY, CC BY-SA, MIT, Apache, OFL, Pexels, Pixabay, Unsplash, Lottie Simple | paid work for a business |
| `meme` | client + meme template frames + GIF platform content | our own posts and commentary, never ads |
| `personal` | anything with a known licence (incl. NC / ND) | private edits and study |

CC BY and BY-SA always produce a credit line. NC and ND are never used for client work, because editing
counts as a derivative work. Meme templates are frames from films, TV and the web, so they stay out of client ads.

## In a recipe

```yaml
use: client
emoji_set: fluent-3d            # fluent-3d (MIT), noto (Apache), twemoji / noto-animated (CC BY), openmoji (BY-SA), system
scenes:
  - image: {search: "Bhaktapur Durbar Square", source: wikimedia}
  - video: {search: "steam rising from food"}            # Pexels, then Pixabay (free keys)
  - image: {search: "mountain landscape", source: cleveland}   # CC0 museum art
    elements:
      - {type: icon, icon: "mdi:truck-delivery", text: "Home delivery", pos: auto}
      - {type: emoji, char: "🔥", set: noto-animated}       # a moving sticker
      - {type: gif, file: {search: "mind blown"}}           # GIPHY, meme use only
music: {search: "upbeat acoustic"}                         # Openverse / Jamendo, licence-checked
```

## Commands

```bash
contentkit sources status                  # what is ready and which free keys would switch more on
contentkit sources table                   # the whole catalog with licences and notes
contentkit find image "momo dumplings" --get 0         # search + download (licence-checked for --use)
contentkit find sfx "whoosh" --source openverse        # CC0 sound effects, no key
contentkit icon "delivery truck"           # Iconify icon names from client-safe sets
contentkit icon mdi:truck-delivery --color "#ff5e3a" -o truck.png
contentkit meme templates drake            # memegen.link templates
contentkit meme make drake "Cooking at home" "Ordering momo" -o meme.png
contentkit font "Young Serif"              # any open font by name (Fontsource); brands get missing fonts automatically
contentkit palette "#e4572e" --harmony split          # OKLCH harmony, 50-950 scale, readable text colour
contentkit palette photo.jpg               # the photo's colours first
contentkit sfx openverse                   # fill every sound role with real CC0 recordings (no key)
```

## Free keys (each one switches on more sources)

Put them in `~/.contentkit/keys.env` as `NAME=value`:

| Key | Where | Switches on |
|---|---|---|
| `PEXELS_API_KEY` | pexels.com/api | stock photos and vertical video (lts-studio already uses it) |
| `PIXABAY_API_KEY` | pixabay.com/api/docs | stock photos and video |
| `UNSPLASH_ACCESS_KEY` | unsplash.com/developers | photos (credit + download ping handled) |
| `FREESOUND_API_KEY` | freesound.org/apiv2/apply | CC0 sound search with ratings |
| `GIPHY_API_KEY` | developers.giphy.com | GIFs and transparent stickers (meme use) |
| `JAMENDO_CLIENT_ID` | devportal.jamendo.com | music, CC BY / BY-SA only for clients |
| `CALENDARIFIC_API_KEY` | calendarific.com | Nepal holidays and festivals (Nager.Date has no Nepal) |

## Design tools (`contentkit/designkit.py`, no network)

- OKLCH colour: `harmony`, `scale` (50-950 ramp), `from_image`.
- Contrast: WCAG 2 `contrast`, APCA `apca`, `readable(fg, bg, size)`, and `fix` to nudge a colour until it reads.
- Type: `type_scale(base, ratio)` and 16 tested open font `PAIRINGS`.
- Hierarchy: `check_hierarchy(blocks)` checks for one lead element, at least 1.33x between sizes, at most 3–4 levels, and readable contrast.

## Notes from testing

- The Met moved search to `/v1.1/search` (paged) on 2026-10-01. contentkit uses the new endpoint.
- The Art Institute of Chicago's image server refuses non-browser clients. Its search works, but images have to be
  downloaded by hand, and contentkit does not work around the block.
- Tenor's public API shut down on 2026-06-30. KLIPY and GIPHY are the alternatives.
- Nager.Date does not cover Nepal, so `holidays("NP")` uses Calendarific.
- Remotion is free only for individuals and companies of up to 3 people; larger companies need a paid licence.
  Motion Canvas (MIT) and HyperFrames (Apache 2.0, already in lts-studio) are the open alternatives.

## The catalog

| Resource | Kind | Status | Licence | Client work | Notes |
|---|---|---|---|---|---|
| [Openverse (WordPress)](https://api.openverse.org/v1/) | images+audio | built | CC0 / PD / CC BY / BY-SA (per item) | credit | 800M+ CC works from Flickr, Wikimedia, museums, Freesound, Jamendo; anonymous access is rate-limited; filters license_type=commercial,modification |
| [Wikimedia Commons](https://commons.wikimedia.org/w/api.php) | images | built | per file (CC BY-SA, CC BY, PD, CC0) | credit | 100M+ files; strong on Nepal places and culture |
| [Pexels API](https://www.pexels.com/api/) | images+video | key (`PEXELS_API_KEY`) | Pexels License | yes | 200 req/h, 20k/month; best free vertical stock video; no attribution required (appreciated) |
| [Pixabay API](https://pixabay.com/api/docs/) | images+video | key (`PIXABAY_API_KEY`) | Pixabay Content License | yes | 100 req/min; cache 24 h; no mass downloads; people/brands in shot may need releases |
| [Unsplash API](https://unsplash.com/developers) | images | key (`UNSPLASH_ACCESS_KEY`) | Unsplash License | credit | 50 req/h in demo; credit photographer + Unsplash; ping download_location when used |
| [NASA Image and Video Library](https://images.nasa.gov/docs/images.nasa.gov_api_docs.pdf) | images | built | public domain (mostly) | yes | no NASA logos or implied endorsement; some items credit third parties |
| [Smithsonian Open Access](https://edan.si.edu/openaccess/apidocs/) | images | reference (`SI_API_KEY`) | CC0 | yes | needs an api.data.gov key; 4.5M+ CC0 items (not wired yet) |
| [The Met Collection API](https://metmuseum.github.io/) | art | built | CC0 (Open Access) | yes | search moved to /v1.1/search (paged) on 2026-10-01 |
| [Art Institute of Chicago API](https://api.artic.edu/docs/) | art | reference | CC0 images | yes | search API works, but its IIIF image server refuses non-browser clients (HTTP 403, 2026-12): open the artwork page and download by hand; contentkit does not work around the block |
| [Cleveland Museum of Art Open Access](https://openaccess-api.clevelandart.org/) | art | built | CC0 | yes | 64k+ records, cc0=1 filter |
| [Rijksmuseum API](https://data.rijksmuseum.nl/) | art | reference | CC0 (public domain works) | yes | free key; not wired yet |
| [memegen.link](https://api.memegen.link/docs/) | memes | built | service MIT; frames: third-party | no | 200+ templates rendered by URL; template frames are film/TV/web images: meme use only |
| [Imgflip get_memes](https://imgflip.com/api) | memes | built | frames: third-party | no | top 100 templates, no key; caption_image needs an Imgflip login (not used) |
| [GIPHY API](https://developers.giphy.com/) | gifs | key (`GIPHY_API_KEY`) | GIPHY terms; content third-party | no | GIFs + transparent stickers; show 'Powered by GIPHY'; pricing changed in 2025-26: check your plan |
| [KLIPY API](https://partner.klipy.com/) | gifs | reference (`KLIPY_API_KEY`) | KLIPY terms | no | free GIF/sticker/meme API that replaced Tenor for Discord and Ghost; ads in results; not wired yet |
| [Tenor API](https://tenor.com/gifapi) | gifs | excluded | - | no | Google shut the public API down on 2026-06-30 |
| [Know Your Meme](https://knowyourmeme.com/) | memes | reference | editorial | no | meme origins and context for scripts; no API |
| [Reddit API](https://www.reddit.com/dev/api/) | memes | excluded | Reddit Data API terms | no | commercial use needs an agreement; posts are third-party content |
| [Microsoft Fluent Emoji 3D](https://github.com/microsoft/fluentui-emoji) | emoji | built | MIT | yes | default emoji set; served by code point from @lobehub/fluent-emoji-3d@1.1.0 (MIT) |
| [Google Noto Emoji](https://github.com/googlefonts/noto-emoji) | emoji | built | Apache 2.0 | yes |  |
| [Noto Animated Emoji](https://googlefonts.github.io/noto-emoji-animation/) | emoji | built | CC BY 4.0 | credit | GIF / WebP / Lottie per emoji: moving stickers |
| [Twemoji (jdecked fork)](https://github.com/jdecked/twemoji) | emoji | built | CC BY 4.0 | credit |  |
| [OpenMoji](https://openmoji.org/) | emoji | built | CC BY-SA 4.0 | credit |  |
| [Iconify API](https://iconify.design/docs/api/) | icons | built | per set (MIT, Apache, OFL, CC BY ...) | check | 200k+ icons from 150+ sets; contentkit keeps client-safe monochrome sets and renders SVG itself |
| [Material Design Icons](https://pictogrammers.com/library/mdi/) | icons | built | Apache 2.0 | yes | via Iconify |
| [Tabler Icons](https://tabler.io/icons) | icons | built | MIT | yes | via Iconify |
| [Lucide](https://lucide.dev/) | icons | built | ISC | yes | via Iconify |
| [Phosphor Icons](https://phosphoricons.com/) | icons | built | MIT | yes | via Iconify (ph:) |
| [Simple Icons (brand logos)](https://simpleicons.org/) | icons | reference | CC0 (logos are trademarks) | check | brand marks: only to say 'find us on X', never to imply endorsement |
| [svgl brand logos](https://svgl.app/api) | logos | built | trademark (logo belongs to its company) | check | ~700 SVG marks + wordmarks; `contentkit find logo <name>`; strict mode: download only with --nominative (the piece refers to that company); testing mode: usable, trademark recorded |
| [icons.pureadmin.io](https://icons.pureadmin.io/) | icons | built | per set (MIT, Apache, ISC, CC BY 4.0 for Font Awesome / Solar) | check | secondary icon search after Iconify: `contentkit icon search <q> --source pureadmin`; licence from contentkit's SET_LICENCE table; strict mode drops sets not in it (e.g. remix) |
| [Zenora UI components](https://zenora-ui.vercel.app/) | ui code | built | none stated (all rights reserved by default) | no | 42 animated React/TSX components; `contentkit ui list|get`; reference only in strict mode (REFERENCE-ONLY.md) |
| [DiceBear avatars](https://www.dicebear.com/) | avatars | built | per style (several CC0) | check | placeholder people for mockups; contentkit marks CC0 styles |
| [unDraw](https://undraw.co/license) | illustrations | manual | unDraw license (free, no credit) | yes | colourable SVG scenes; no bulk scraping or competing library |
| [Open Peeps / Humaaans](https://www.openpeeps.com/) | illustrations | manual | CC0 | yes |  |
| [LottieFiles free animations](https://lottiefiles.com/free-animations) | lottie | manual | Lottie Simple License | yes | free animations allow commercial use; API goes through IconScout credits |
| [Hero Patterns](https://heropatterns.com/) | backgrounds | manual | CC BY 4.0 | credit | SVG patterns |
| [Freesound APIv2](https://freesound.org/docs/api/) | sfx | key (`FREESOUND_API_KEY`) | per sound (CC0 / BY / BY-NC) | check | contentkit keeps CC0 only; previews need just a token; originals need OAuth |
| [Openverse audio (CC0 filter)](https://api.openverse.org/v1/audio/) | sfx | built | CC0 | yes | keyless route to Freesound's CC0 sounds: `contentkit sfx openverse` |
| [Kenney audio packs](https://kenney.nl/assets/category:Audio) | sfx | manual | CC0 | yes | interface, impact, UI, digital, casino packs: `contentkit sfx get kenney-impact` |
| [Sonniss GDC bundles](https://gdc.sonniss.com/) | sfx | manual | royalty-free, no credit | yes | tens of GB of pro sound effects each year |
| [Jamendo API](https://developers.jamendo.com/v3.0) | music | key (`JAMENDO_CLIENT_ID`) | per track (CC BY ... BY-NC-ND) | check | contentkit keeps BY / BY-SA tracks for client work |
| [ccMixter](https://ccmixter.org/) | music | reference | per track CC | check |  |
| [Incompetech (Kevin MacLeod)](https://incompetech.com/music/) | music | manual | CC BY 4.0 | credit |  |
| [YouTube Audio Library](https://studio.youtube.com/) | music | manual | YouTube terms | check | free inside YouTube; some tracks need credit |
| [Pixabay music + sound effects](https://pixabay.com/music/) | music | manual | Pixabay Content License | yes | no API for audio; pick by hand |
| [Mixkit](https://mixkit.co/free-sound-effects/) | sfx | manual | Mixkit licence | yes | free in videos; no redistribution or bulk download |
| [Zapsplat](https://www.zapsplat.com/) | sfx | excluded | free tier needs credit | credit | credit on every use and download limits: ruled out for automation |
| [BBC Sound Effects](https://sound-effects.bbcrewind.co.uk/) | sfx | excluded | RemArc (non-commercial) | no | personal / educational only |
| [Fontsource API](https://fontsource.org/docs/api/fonts) | fonts | built | mostly SIL OFL 1.1 | yes | 1,900+ families by name, no key; contentkit fetches missing brand fonts automatically; `contentkit font search --subset devanagari`; fonts.pairings() for Devanagari + Latin |
| [Google Fonts (google/fonts)](https://github.com/google/fonts) | fonts | library | OFL / Apache | yes | lts-studio brand_system pulls full families from GitHub |
| [Bunny Fonts](https://fonts.bunny.net/) | fonts | reference | same files as Google Fonts | yes | GDPR-friendly CSS host for websites |
| [Modular type scales](https://typescale.com/) | type | built | - | yes | designkit.type_scale() |
| [Utopia fluid type](https://utopia.fyi/) | type | reference | - | yes | fluid scale for responsive pages |
| [OKLCH palettes + APCA/WCAG contrast](https://oklch.com/) | color | built | - | yes | designkit: harmony, scale, from_image, apca, fix (local maths, no network) |
| [Colormind API](http://colormind.io/api-access/) | color | excluded | non-commercial | no | commercial apps must ask first; local OKLCH harmonies replace it |
| [The Color API](https://www.thecolorapi.com/) | color | reference | free | yes | colour names and schemes; not needed with designkit |
| [Coolors / Adobe Color / Color Hunt](https://coolors.co/) | color | reference | - | yes | palette inspiration; no public API |
| [GL Transitions](https://gl-transitions.com/) | transitions | reference | MIT (each shader) | yes | 100+ GLSL transitions; needs a GL renderer (custom ffmpeg or Node); motionfx covers the common ones |
| [Remotion](https://www.remotion.dev/) | video | reference | free for individuals and companies up to 3 people; company licence above | check | React video framework; official agent skills: npx skills add remotion-dev/skills |
| [Motion Canvas](https://motioncanvas.io/) | video | reference | MIT | yes | TypeScript animation library: an MIT alternative to Remotion |
| [HyperFrames (HeyGen)](https://github.com/heygen-com/hyperframes) | video | library | Apache 2.0 | yes | HTML + GSAP -> MP4; already used by lts-studio motion cards |
| [rlottie / python-lottie](https://github.com/Samsung/rlottie) | video | reference | MIT / AGPL (python-lottie) | check | render Lottie JSON to frames |
| [Datamuse API](https://www.datamuse.com/api/) | words | built | free, no key | yes | synonyms, rhymes, related words for hooks; 100k req/day |
| [Nager.Date](https://date.nager.at/) | dates | built | MIT | yes | public holidays, no key; does not cover Nepal (falls back to Calendarific) |
| [Calendarific](https://calendarific.com/) | dates | key (`CALENDARIFIC_API_KEY`) | free tier needs attribution | credit | Nepal holidays and festivals; 500 calls/month free |
| [python-holidays](https://github.com/vacanza/holidays) | dates | library | MIT | yes | offline holiday tables incl. Nepal |
| [rembg background removal](https://github.com/danielgatis/rembg) | tools | library | MIT | yes | local cut-outs for stickers and product shots |
| [LibreTranslate](https://libretranslate.com/) | tools | reference | AGPL (self-host) | yes | translation if self-hosted |
| [OpenStreetMap tiles](https://operations.osmfoundation.org/policies/tiles/) | maps | reference | ODbL (credit) | credit | location cards; heavy use needs your own tile server |
