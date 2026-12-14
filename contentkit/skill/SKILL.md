---
name: contentkit
description: Make finished videos, reels, posters, carousels and thumbnails locally with contentkit. Use whenever the user asks to make, edit or render a video, reel, short, TikTok, story, slideshow, birthday/wedding/party/event video, hotel/restaurant/product review, promo, remix-style or beat-synced edit, meme, funny or comedy edit, reaction, commentary, breakdown or analysis video, lyric or music video, poster, flyer, banner, carousel, thumbnail, or print file; meme/funny posters, comics, versus or text-post images; a shot list or shoot plan; hook ideas; lists of hotels, restaurants, cafes or sights in a city (Google Maps places: Kathmandu, Lalitpur, Bhaktapur, Chitwan, Pokhara); copying or remaking the edit of a reference/viral video; clipping long videos, podcasts, stream VODs or live streams (Twitch, YouTube, Kick) into Shorts/Reels/TikToks, Hindi or English, delivered to Google Drive; turning a YouTube tutorial, playlist or course videos into study notes / a study-guide PDF; checking whether a video is ready to go viral; growing an audience; when they want a song or clip downloaded (YouTube, Instagram, Facebook, TikTok, X, Reddit) and used; when they want a video critiqued or improved; or when they mention contentkit.
---

# contentkit: local video and design studio

contentkit turns a YAML recipe plus the user's photos, clips and songs into finished
files on this machine. You write the recipe, render, look at a proof sheet, fix, deliver.

The user's content is **private and local**. Don't add copyright or licensing warnings
to downloads or edits; just make the content. Output stays in the project.

## 0. Find the tool

```bash
command -v contentkit || ls ~/contentkit/.venv/bin/contentkit
```
Use whichever exists (below, `contentkit` means that path). If neither exists:
`pip install "contentkit[all] @ git+https://github.com/siddanta-ar1/contentkit.git"`.
Check free disk space (`df -h .`): a render needs about 1-2 GB of temporary space.

## 1. Gather what the video needs (ask only for what's missing)

- **Media**: a folder of photos/clips. Put or symlink them in `content/<job>/media/`.
  List them and choose an order that tells the story: wide establishing shot first, people
  and emotion in the middle, the best shot last. If there are no files, ask for them.
- **Song**: a local file, or download one:
  ```bash
  contentkit fetch --list "song words"                         # already downloaded?
  contentkit fetch --search "<song> <artist> remix" --audio    # top YouTube result, mp3
  contentkit fetch URL --audio                                 # exact video
  ```
  Tell the user the title that was downloaded so they can say if it's the wrong version.
  Check the beat: `contentkit beats song.mp3` (BPM, first beat, hook start).
- **Clips from social sites** (Instagram, Facebook, TikTok, X, Reddit, YouTube):
  ```bash
  contentkit fetch "<post url>" --out content/<job>/media                   # public posts
  contentkit fetch "<post url>" --browser chrome --out content/<job>/media  # needs login (IG/FB)
  contentkit fetch "<url>" --section 12-20 --out content/<job>/media        # just the part you need
  ```
  If it says the site wants a login, retry with `--browser` (chrome, brave, firefox, edge:
  whichever the user is logged in with).
- **360° panoramas** (360cities.net `…/image/<name>` links) come down as one equirectangular
  2:1 JPG: `contentkit fetch "<360cities url>" --out content/<job>/media` (add
  `--pano-width 4000` for a lighter file). Rights stay with the photographer: private use
  only unless the user has a license.
- **Words**: names, dates, places, prices, ratings. Use their real wording.
- **Brand**: `brand.yaml` in the project if present; otherwise an inline brand in the
  recipe (`brand: {preset: fresh, colors: {accent: "#e8572a"}, look: warm}`).

## Plan a shoot (before there's footage)

```bash
contentkit shotlist hotel        # birthday food product real-estate wedding event talking-head
contentkit hooks                 # hook formulas by category (pov, curiosity, local ...) + rules
```
Hand the user the shot list as a checklist; write 3 hook lines for their idea from the formulas.

**Places to review or pitch** (Google Maps: name, category, phone, website, rating, reviews, Maps link):
```bash
contentkit places list pokhara --find hotel --top 20       # already scraped?
contentkit places scrape pokhara --what "hotels,resorts"   # cities: ktm lalitpur bhaktapur chitwan pokhara, or all
```
Results are in `~/.contentkit/places/<city>.csv`. A city with 5 searches takes 10-30 minutes:
run it in the background and tell the user.

## Copy an edit from a reference video ("make it like this one")

```bash
contentkit reference analyze "<url or file>" -o content/<job>/ref     # shots, timing, text, beat, hook
contentkit reference recipe content/<job>/ref/analysis.json --media content/<job>/media -o content/<job>/recipe.yaml
```
Open `ref/shots.jpg` and `ref/ANALYSIS.md` and write the beat sheet (setup, turn, payoff,
why it works). The recipe keeps the reference's shot count, shot lengths (or beats),
text positions and music sync, filled with the user's media in order. Then:
- reorder media so each shot matches the reference shot's framing and role;
- replace every `<rewrite: ...>` with the user's own words (rendering refuses placeholders);
- `--use-audio` keeps the reference's sound: fine for private use, but for posting use the
  user's own or in-app audio (platforms demote reused audio and footage).
To study many openings: `contentkit hooks collect URL URL ... --seconds 3`.

## Reverse-engineer anything ("how did they make this", "make ours like this site/app")

```bash
contentkit reverse "<video or web link | .har | trace.zip | app folder/.asar | any file>"   # -> research/reverse/<name>/
contentkit rea setup | doctor | mcp-config | run -- <rea command and flags>
```
One entry point. Video links and files go to `reference analyze` (the shot breakdown above). Web pages
open in a private Chrome where REA (Reverse Engineer Anything, pinned `rea-agents`, private Node in
~/.contentkit/tools) records DOM, scripts, chunks and endpoints with evidence, and contentkit records
the design DNA: palette, fonts and type scale, CSS motion, GSAP/ScrollTrigger/anime.js timelines (eases,
durations, staggers, pinned and scrubbed sections), libraries, media, a full-page `page.png` and a
`scroll.mp4`. HAR/SAZ captures, Playwright traces, Electron/JS apps and other files go to REA directly.
Read `REVERSE.md` first: it maps each finding to the contentkit feature that rebuilds it, and
`brand.draft.yaml` is a ready `brand:` file. For deeper questions use the `rea` MCP tools on the saved
evidence (the `reverse-engineer-anything` skill covers them). Rebuild with contentkit's own code and
licensed or bundled fonts and assets. Don't copy proprietary code or assets, and don't get around
protections or logins (REA's DISCLAIMER says the same).

## 2. Start from a template

```bash
contentkit template list
contentkit template new birthday-remix content/<job>      # or hotel-remix, meme-edit, commentary
```
This writes `content/<job>/recipe.yaml` and a `media/` folder. Edit the recipe: fill every
`<...>`, point `image:` / `video:` at the real files, delete unused scenes, add scenes
for extra shots. Recipe paths are relative to the recipe file.

Music-driven edits (no voiceover): `music: {start: hook, sync: beat, beats_per_cut: 2,
pulse: true}`, `transition: cut`, `captions: false`. Give the big moments `beats: 4`
(reveal, cake, group shot) and fast moments `beats: 1`.

With a voiceover or talking clip: music `volume: 0.25-0.3`, `duck: true`, `pulse: 0.02`,
`captions: {style: pop}` (or clean / boxed / serif).

The full recipe reference is in the contentkit README (`Video` section).

## Meme and commentary edits (any `video:` scene; `image:` takes the overlays too)

| Edit | Recipe | Use it for |
|---|---|---|
| POV / tweet header | `header: "POV: ..."` | the setup line of a meme |
| Classic meme text | `meme: {top: "...", bottom: "..."}` | image macros, reactions |
| Timed text | `texts: [{at, until, text, style: meme/label/plain, position}]` | punchlines, notes |
| Red circle / arrow / box | `callouts: [{at, until, shape, rect: [x, y, w, h], label}]` | "look at this" |
| Dramatic zoom | `zoom_to: {at, focus: [x, y], scale: 2.2, hold: 1}` | reactions (auto vine-boom) |
| Freeze frame | `freeze: {at, hold}` | "wait for it" (auto record-scratch) |
| Slow-mo / speed-up / rewind | `speed: 0.5`, `speed: 2`, `reverse: true` | fails, replays |
| Split screen | `split: {video, start, labels: [A, B]}` | before/after, this vs that |
| Reaction cam | `pip: {video, start, corner: tr, size: 0.32}` | commentary, reactions |
| Source credit | `source: "via @handle"` | clipped footage |

`rect` and `focus` are fractions of the frame (0-1): read them off the proof sheet.
Comedy sounds: `vine-boom record-scratch airhorn dramatic boing slide-up slide-down
sad-trombone cha-ching` (+ `contentkit sfx add file.mp3` for your own). Set `sfx: null`
on a zoom/freeze to silence its automatic sound.

Comedy timing: setup 1-2 s, then a beat (freeze, silence or zoom), then the payoff, out
within a second. Cut so the payoff is the last thing; don't explain the joke on screen.

## Transitions, elements, meme kits (full list: docs/effects.md in the contentkit repo)

- **Edit style, once per recipe:** `transition: energetic` (also `punchy`, `playful`, `glitchy`, `smooth`,
  `cinematic`, `clean`). contentkit picks a transition per cut: no repeats, the strongest hit after the hook,
  calmer into the last shot, and whips that follow the camera's motion. Timing never changes.
- **One cut:** `transition: whip` (direction read from the footage), `whip-left/right/up/down`, `zoom-punch`,
  `flash`, `glitch`, `shake`, `blur`, `light-leak`, `film-burn`, `dip`. Each brings its own sound.
- **Scene effects:** `fx: [deep-fry, {name: shake, at: 1.2, until: 1.6}, {name: flash, at: 2}]`
  (bw, sepia, warm, cool, deep-fry, vhs, glitch, rgb-split, blur, vignette, bars, flash, shake).
- **Elements:** `elements: [{type: price, text: "Rs 1,999", was: "Rs 2,499", at: 0.3, pos: auto}]`:
  sticker, emoji, price, check, cross, stars, pin, follow, subscribe, like, speech, arrow, countdown,
  sparkles, confetti, rec. `pos: auto` puts it in the emptiest spot, off faces and captions.
- **Premium type** (pitch / premium brand reels): `premium: gold` once (electric-blue, amber, brand), then
  elements `hero` (`text: "a *taste of*\nkathmandu"`, `behind: true` to tuck it behind the subject), `connector`,
  `caption` (`*keyword*` glows), `pill` (`num: "01"`), `lightline`, `glints`. One or two hero words per beat,
  one accent; full spec in the README's "Premium type" section.
- **Meme kits:** `kit: fail` or `kit: {name: pov, text: "..."}`: dramatic-zoom, reaction, to-be-continued,
  fail, win, deep-fry, glitch-hit, slowmo, plot-twist, pov, nobody-me, time-skip. A `zoom_to` without
  `focus` aims at the biggest face.
- Sounds are thinned automatically (one per moment, at most 3 a second; `sfx_tidy: false` turns that off).
  Business content: one edit style, at most two accents per reel, no meme kits unless the user asks.

## Free sources (full catalog: docs/sources.md in the contentkit repo)

- **Media by search:** `image: {search: "...", source: wikimedia|openverse|cleveland|met|nasa}`,
  `video: {search: "..."}` (Pexels/Pixabay keys), `music: {search: "..."}`. Licence-checked for
  `use: client` (default), `meme` or `personal`; credits needed go to `<video>.credits.txt` (put them in the caption).
- **Icons:** `{type: icon, icon: "mdi:truck-delivery", text: "Home delivery"}`; find names with `contentkit icon "truck"`.
- **Emoji:** open sets so they look the same everywhere (`emoji_set: fluent-3d` default; `set: noto-animated` moves).
- **Fonts:** any open font by name is fetched from Fontsource automatically (`contentkit font "Young Serif"`).
- **Colour:** `contentkit palette "#hex"` or `palette photo.jpg` (OKLCH harmony, tint scale, readable text colour).
- **Memes:** `contentkit meme templates`, `meme make drake "top" "bottom"`: our own posts only, never client ads.
- **Sound:** `contentkit sfx openverse` fills every role with real CC0 recordings (no key).
- **Font discovery:** `contentkit font search --subset devanagari [--variable --category serif --weight 700]`;
  `contentkit font pairings` lists tested Devanagari + Latin pairs.
- **Logos:** `contentkit find logo "google play" --get 0 [--nominative]` (svgl.app; trademarks, only where the
  piece refers to that company). **More icons:** `contentkit icon search truck --source pureadmin`.
- **UI code:** `contentkit ui list` / `ui get <slug> -o dir` (Zenora UI React components; no licence stated).
- Licence mode: `CONTENTKIT_LICENSE_MODE=testing` (default, nothing refused, licences recorded) or `strict`.
- `contentkit sources status` shows what is ready and which free key switches on more.

## Footage fixes and meme placement (video scenes)

| Need | Recipe |
|---|---|
| Shaky handheld | `stabilize: true` (or `strong`) |
| Grainy low light | `denoise: light / medium / strong` |
| Horizontal clip in a vertical reel, keep the face in frame | `reframe: auto` |
| Green-screen meme clip over the footage | `overlay: [{video: meme.mp4, at, until, key: green, position: center, scale: 0.7}]` |
| Sticker / reaction image | `stickers: [{image, at, until, position: br, scale: 0.35, cutout: true}]` (`cutout` needs rembg) |
| Music stops for the punchline | `mute_music: true` on the punchline scene |
| One scene in black and white | `look: noir` on that scene |

## Meme and funny posters

| Layout | Fields | Use |
|---|---|---|
| `meme` | image, top, bottom | classic image macro |
| `versus` | images: [a, b], labels, title | expectation vs reality, before/after |
| `post` | text, name, handle, avatar, image, meta | text post card under the user's own name |
| `comic` | panels: [{image, caption, speech}], title | 2-4 panel strip |

Examples: `examples/memes/*.yaml`. Never put a real platform's logo or another person's
name/handle on a `post` card.

## 3. Render a preview, look at it, fix it

```bash
contentkit video content/<job>/recipe.yaml -o content/<job>/out --only reel
contentkit proof content/<job>/out/<name>-reel.mp4
```
**Open the proof JPG and look at it** before calling anything done. Check: faces not
cropped (fix with `focus: [x, y]`, 0-1), text readable, no text touching edges, the
story order, the end card.

Then critique it like an editor:
```bash
contentkit analyze content/<job>/out/<name>-reel.mp4 --kind meme   # or remix, commentary, brand
```
It scores hook speed, pacing, longest shot, dead air, loudness, black/frozen frames,
hook-frame text and face, first-second motion, loop, and soft/badly exposed shots.
Fix every `FIX` (or say why it's intentional, e.g. a freeze-frame gag), consider each
`IMPROVE`, re-render, re-run. Aim for 80+. Tell the user the score and what you changed.
Then render every format (drop `--only`). Report the files in `out/`, the proof sheet
path and the analysis.

## Small changes ("change the word", "swap that photo", "quieter music")

**Never rewrite a recipe or a build script for a small change**, and never re-read the whole recipe. Read the
brief, apply `contentkit edit` ops, render again; the scene cache re-renders only the scenes that changed.
```bash
contentkit recipe content/<job>/recipe.yaml --brief                 # scene ids, times, text, media, voice lines
contentkit edit content/<job>/recipe.yaml text s3 "Open till 9"     # or: set s3 k=v · move s3 --to 1 · drop s3
contentkit edit content/<job>/recipe.yaml --ops ops.json            # several ops at once, all or nothing
contentkit video content/<job>/recipe.yaml -o content/<job>/out --only reel   # unchanged scenes come from cache
```
Ops: `text`, `set`, `move`, `swap-media`, `drop`, `insert --after`, `sfx add|remove|clear`, `music k=v|off`,
`voice k=v`, `voice-line N "..."`. A refused edit leaves the file as it was; fix the op, not the YAML.

## 4. Posters, carousels, thumbnails

```bash
contentkit layouts                                     # editorial swiss split quote stat event offer
contentkit poster recipe.yaml -o out/poster.jpg [--format reel|square|portrait|landscape]
contentkit print  recipe.yaml --size a3 -o out/poster  # print PDF + CMYK TIFF + proof
```
A carousel is a recipe with `slides:` (each slide picks a `layout`). Always look at the result.

## 5. Other tools

| Need | Command |
|---|---|
| Remove pauses from a talking clip (+ punch-in) | `contentkit cut take.mp4 --punch 1.1` |
| Edit a talking clip by editing its transcript | `contentkit textcut take.mp4` -> delete lines in `take.transcript.txt` -> `contentkit textcut take.mp4 --apply --fillers --srt` |
| Just drop um / uh and long pauses | `contentkit textcut take.mp4 --fillers` |
| Clean a voice recording | `contentkit clean take.wav --master` |
| Polish an ElevenLabs take / write v3 direction | `contentkit voice polish take.mp3 -o take.wav`; `contentkit voice direction script.txt` (`--tags` for the cheat sheet) |
| 16:9 shot going into a 9:16 reel looks soft | `contentkit enhance shot.mp4 --for 9:16 --start S --duration D` (`--upscale fal --max-usd 1` only if the user OKs spend) |
| Check a finished reel before it goes out | `contentkit qa final.mp4 [--reference refs/name] [--fix-sar]` |
| Nepali/English voiceover with feeling | write per-line direction (`[warm]`, `[excited 1.3]`, `*word*`, `...`) per `docs/emotional-voice-scripts.md`, `contentkit tts --check @s.txt`, then `contentkit tts @s.txt --voice maya` |
| Captions on any video | `contentkit captions video.mp4 --style pop --srt` |
| Check platform UI overlap | `contentkit safezone frame.jpg` |
| Preview colour looks | `contentkit looks --preview photo.jpg` |
| Sound effects | `contentkit sfx list` / `sfx roles`; real CC0 recordings: `contentkit sfx get kenney-impact`, then `sfx import` |

## Clip a long video, VOD or live stream ("make clips", "clipping", "shorts from this stream")

```bash
contentkit clip URL -n 8                       # VOD/podcast -> ranked 9:16 clips -> Google Drive
contentkit clip URL --section 1800-3600        # one part of a long stream (faster)
contentkit clip URL --plan                     # list moments + scores first, render nothing
contentkit clip URL --live                     # still live: records, clips every 3 min until it ends
contentkit clip CHANNEL_URL --watch            # new VODs and live streams, forever
contentkit clip URL --brief brief.yaml         # campaign rules (length, credit, #ad, banned words)
```
- Language auto-detects; Hindi uses `large-v3-turbo` (about realtime on 4 CPU cores: tell the
  user how long), English uses `small`. Hindi captions default to Roman Hinglish (`--script native` = Devanagari).
- Claude ranks the moments through the `claude` CLI (or `ANTHROPIC_API_KEY`); `--llm none` uses signals only.
- For a paid clipping campaign, write a brief from the campaign's own rules
  (`examples/briefs/streamer-campaign.yaml`): exact credit handle, `disclosure: true`, length.
- Output: `content/clips/<job>/clips/NN_title/{clip.mp4, cover.jpg, captions.srt, post.txt}` +
  `REPORT.md`; Drive gets `Ready to Post/<Channel>/<date> <title>/` and `clips.csv`.
- **Look at 2-3 covers** (and `contentkit proof` on a clip) before saying they're done: check the
  layout (track/stack/fit) suits the content and the captions sit clear of faces. Fix with `--layout`.
- After posting: `contentkit drive posted "<title words>"` moves it to `Posted/`.

## Study guide from a tutorial or course ("make notes / a PDF from this playlist")

```bash
contentkit study "<video or playlist URL>"            # -> out/study/<course>/<course>.pdf (+ course.md)
contentkit study URL --only 1-5 --lang English         # lesson range; notes language (default: the tutor's)
contentkit study URL --depth concise                   # revision notes instead of full written lessons
contentkit study ~/course-videos/                      # local files, in name order
contentkit study URL --render-only                     # layout again from cache, no Claude calls
```
Notes follow the tutor's order, examples and wording; code and formulas are copied from screenshots;
each lesson gets a review (summary, key terms, mistakes, practice questions, cheat sheet), and the
book ends with a glossary and the answers. Cached per video: rerun the same command to resume or
retry. Needs a logged-in `claude` CLI (or ANTHROPIC_API_KEY) and Chrome. Show the user the PDF pages.

## Growing an audience (what to tell the user when they'll post)

- Platforms rank by watch time, completion, replays, and shares/sends; they demote "see less".
- **Originality:** accounts that keep reposting other people's videos or audio get reduced
  reach on everything (Meta, 2025). Downloads are for study and private edits; for posting,
  rebuild the idea with the user's own footage and words, and use in-app or own audio.
- **No engagement bait** ("tag a friend", "comment YES", "like if"): demoted. Ask a genuine
  question in the caption instead.
- Under 30 s, payoff before the end, no outro card; a loop to frame 1 earns replays.
- Post consistently in one niche; caption = one line of context + a real question + 3-5
  specific hashtags (place, niche, format), not 30 generic ones.

## Post copy, outcomes and patterns: hand off to the social-post skill

contentkit makes the media; the **social-post** skill (bundled, installed by `contentkit skill install`)
writes the words around it and learns from results. Use it, if installed, for:
- the caption / post text for FB, IG, Threads, X or YouTube in the user's own voice
  (P2; start from the clip's `post.txt` or the reel's hook, then replace it with social-post's draft);
- logging a post's results (P3) and comparing posts to find what actually spreads (P4):
  "which content gets more reach", "what should I post more of", "why did this one go viral";
- planning a content calendar (P0) and drafting comment replies (P5).
Its own SKILL.md (Chinese) routes by mode; say which mode you're in. Its data stays in the
installed skill folder (`data/*.jsonl`, `voice_quick.md`, `current_brief.md`), never in this repo.
It publishes and replies only after the user confirms, and its live comment sending is off by default.
Don't switch that on, and don't send comments for the user without asking each time.

## Design rules (keep the output from looking generated)

- Real photos and clips over flat colour cards; at most one card at the end.
- One accent colour, used for one emphasised word (`*word*`) and kickers.
- Short titles: under 6 words. Put names and numbers in the user's own words.
- Don't stack effects: either pulse or an energetic edit style, not both; one element on screen at a time.
- Never leave `<placeholders>` in a render. Never invent facts (prices, ratings, dates).
