# Transitions, elements, meme kits and sound effects

All of this is set in an ordinary video recipe. Every effect comes with its own sound, which you can turn off with `sfx: null`.

## Transitions

Set a transition on a scene (`transition: whip-left`), or once for the whole recipe.

| Name | Looks like | Sound | Good for |
|---|---|---|---|
| `whip-left` / `whip-right` / `whip-up` / `whip-down` | fast pan with motion blur | whip | travel, sport, energy |
| `zoom-punch` | zooms in on the outgoing shot, lands on the next one | zoom-in | product reveals, playful brands |
| `flash` | white flash on the cut | flash | beat drops, bold or youth brands |
| `glitch` | RGB split, jitter, noise | glitch | tech, gaming |
| `shake` | the next shot lands shaking | impact | punchlines, impacts |
| `blur` | defocus, then refocus | swish | beauty, food, elegant brands |
| `light-leak` / `film-burn` | warm light washes over the cut | swish / film-burn | lifestyle, weddings, heritage |
| `dip` | quick dip through black | none | calm brands |

How they work:
- The effect is drawn into the edge frames of the two shots on either side of the cut. The cut itself stays a hard cut, so beat-synced edits stay on the beat.
- The existing crossfades (`fade`, `slideleft`, ...) still work as before.

## Edit styles

Set one style for the whole recipe and contentkit picks a transition for each cut:

```yaml
transition: energetic      # punchy, playful, glitchy, smooth, cinematic, clean (auto = energetic)
match_motion: true         # default: whips follow the camera's own motion
```

| Style | Ordinary cuts | Strong cuts (after the hook, every 4th) | Into the last shot |
|---|---|---|---|
| `energetic` | whip, zoom-punch, flash, shake, glitch | flash, zoom-punch | zoom-punch |
| `punchy` | whip, shake, flash, hard cut | shake, flash | flash |
| `playful` | zoom-punch, whip, shake, hard cut | zoom-punch | zoom-punch |
| `glitchy` | glitch, whip, flash, shake | glitch, flash | glitch |
| `smooth` | blur, dip, hard cut | light-leak | blur |
| `cinematic` | light-leak, dip, blur, hard cut | film-burn, light-leak | dip |
| `clean` | mostly hard cuts, some dip or blur | hard cut | hard cut |

The rules:
- The same effect never lands on two cuts in a row (runs of hard cuts are fine).
- The choice is repeatable: the same recipe title gives the same edit.
- A scene's own `transition:` always wins over the style.
- Styles only use cuts with drawn edges, so the timing is identical to a plain cut edit.
- `transition: whip` on its own reads which way the picture moves at the end of the outgoing clip and whips the
  same way, so the camera move carries through the cut. Without readable motion, whips swing left, then right.

## Footage-aware placement

- A `zoom_to` (and the `dramatic-zoom` / `reaction` kits) without a `focus` aims at the biggest face in the
  shot at that moment. Faces smaller than 6 % of the frame width are ignored as background.
- An element with `pos: auto` goes to the emptiest of eight safe spots: the least detail, never on a face,
  above the caption band, and away from other elements in the same scene.

## Scene effects

```yaml
fx: [deep-fry, {name: shake, at: 1.2, until: 1.6}, {name: flash, at: 2.0}]
```

The effects are:
- `bw`, `sepia`, `warm`, `cool`
- `deep-fry`, `vhs`, `glitch`, `rgb-split`
- `blur`, `vignette`, `bars` (cinema bars)
- `flash` and `shake`, which add a sound

## Elements

```yaml
elements:
  - {type: price, text: "Rs 1,999", was: "Rs 2,499", at: 0.3}
  - {type: emoji, char: "🔥", at: 0.8, pos: [0.78, 0.3]}
```

| Type | Sound |
|---|---|
| `sticker` | pop |
| `emoji` | pop |
| `price` (with an optional struck-out old price) | cha-ching |
| `check` | ding |
| `cross` | buzzer |
| `stars` (rating) | sparkle |
| `pin` (place) | pop |
| `follow` / `subscribe` | click |
| `like` | pop |
| `speech` (bubble) | pop |
| `arrow` | swish |
| `countdown` (3-2-1) | tick |
| `sparkles` | sparkle |
| `confetti` | confetti |
| `rec` (viewfinder frame) | none |

Each element also takes:
- `at` and `until`: when it shows, in seconds into the scene
- `pos`: its centre, as `[x, y]` from 0 to 1
- `size`: its width as a share of the frame
- `anim`: `pop`, `slide`, `bounce`, `shake`, `float`, `fade` or `none`
- `color`: overrides the brand colour (accent, ink and paper are used otherwise)

## Meme kits

```yaml
kit: fail                  # or: kit: {name: pov, text: "you finally found parking"}
```

| Kit | What it does |
|---|---|
| `dramatic-zoom` | zoom in, vignette, "dun dun dunnn" |
| `reaction` | zoom, shake, vine boom |
| `to-be-continued` | freeze, sepia, sticker, record scratch |
| `fail` | freeze, black and white, red cross, sad trombone |
| `win` | confetti, "W", airhorn |
| `deep-fry` | deep-fried colour, shake, boom |
| `glitch-hit` | two glitch hits |
| `slowmo` | half speed, cinema bars, boom |
| `plot-twist` | flash, shake, sticker, boom |
| `pov` | "POV:" header bar |
| `nobody-me` | "Nobody: / Me:" header bar |
| `time-skip` | "… later" card with ticking |

Kits are built from the features above. Values you set on the scene override the kit's, and lists (`fx`, `elements`, `sfx`, `texts`) are combined.

## Sound effects

`contentkit sfx init` builds 40 synthesized sounds. They need no licence and are safe in monetised content.

You can add real recordings on top:

```bash
contentkit sfx get kenney-impact        # where to download a CC0 pack, and the import line
contentkit sfx import ~/Downloads/kenney_impact-sounds.zip --name kenney-impact --license "CC0 1.0" --source https://kenney.nl/assets/impact-sounds
contentkit sfx freesound "whoosh" --name whoosh      # CC0-only Freesound search (needs FREESOUND_API_KEY)
contentkit sfx roles                    # what each role has
```

How imported sounds are handled:
- Each imported file is peak-normalised to −1 dBFS.
- It's sorted into a role from its file name: `whoosh`, `whip`, `pop`, `click`, `impact`, `ding`, `error`, `coin`, `glitch`, `riser`, `camera`, `tick` or `boom`.
- When a recipe asks for `pop`, it gets a different real take on every cue, and the synth sound when none is installed.
- Every cue also varies by ±4 % in pitch and ±12 % in level, so nothing sounds copy-pasted. Turn that off with `sfx_variation: false` in the recipe.
- `CONTENTKIT_SFX=synth` uses only the synth pack.
- Sounds are tidied before mixing: cues closer than 0.15 s collapse into the strongest (a different sound
  stays at a third of its level), and no more than 3 sounds play in any second. `sfx_tidy: false` turns this
  off, and `sfx_per_second: 4` changes the cap.

Recommended free sources:
- Kenney: CC0, no credit needed
- Sonniss GDC bundles: royalty-free, no credit needed
- Freesound, CC0 sounds only

Ruled out for automatic use:
- BBC Sound Effects: non-commercial licence
- Freesound CC-BY and CC-BY-NC sounds: need credit, or ban commercial use
- Zapsplat's free tier: needs credit
- Mixkit and Pixabay: free to use in videos, but no bulk download or redistribution, so pick sounds by hand
- Copyrighted meme audio (the original vine boom, "Roundabout"): contentkit's synth versions stand in for these
