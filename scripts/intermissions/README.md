# FansCut intermissions

Run `node scripts/intermissions/render.mjs` from the repository root and open
`output/intermissions/index.html`. The gallery embeds the FansCut logo and fonts.
It works offline. Choose a style, edit the upcoming film title, and drag the
playhead to check the layout. The gallery only previews changes.

| Style | Renderer name | Countdown |
| --- | --- | --- |
| Slipstream | `slipstream` | Inside the FansCut mark, with a shrinking strip of ticks |
| Orbit | `orbit` | Below the next title, above a planet at sunrise |
| 35 mm | `leader` | Film leader with a rotating sweep |
| Spellbound | `spellbound` | A comet circles twelve jewels on a rotating gold dial |
| Firefly | `firefly` | A misty clearing above a lake with moving reflections |
| Dragonfire | `dragonfire` | A trail of fire beneath a dragon flying over a castle |
| Jumpgate | `jumpgate` | A rotating transit ring with a starfield rushing past |
| Neon Rain | `neon` | A rooftop countdown billboard in a rainy neon city |
| Helix | `helix` | A chrome sculpture twisting above a pale surface |
| Silhouette | `silhouette` | An agent on a rooftop at sunset |
| Brass | `brass` | A black dial with polished cartridge-shaped markers |
| Dossier | `dossier` | A stamped timer and a title revealed on a case file |
| Vespers | `vespers` | Candles flicker beneath a moonlit Gothic window |
| Cutaway | `cutaway` | A shadow passes a cabin window in a scratched slasher poster |
| Threshold | `threshold` | A chair drifts above its shadow as a door slowly opens |
| Halftone | `halftone` | A comic book courier with the countdown in a speech balloon |
| Nightwatch | `nightwatch` | A masked lookout watches over a rain-soaked skyline |
| Ascendant | `ascendant` | Light sweeps over a winged gold FansCut crest |
| Second Wind | `secondwind` | A fighter shifts focus as speed lines pass the edge of the frame |
| Ronin | `ronin` | A samurai stands among ink-wash mountains and drifting leaves |
| Skyrail | `skyrail` | A train crosses a lake at dusk, its windows reflected in the water |
| Saddle Up | `saddle` | A cowboy and horse on a weathered Western poster |
| Outlaw | `outlaw` | A gunslinger in shadow as dust drifts through town |
| Painted Sky | `paintedsky` | The sun sinks between sandstone mesas and saguaro silhouettes |
| Landfall | `landfall` | A red trail winds across an old island chart to a marked treasure |
| Black Sail | `blacksail` | A pirate ship rocks on moonlit water beneath a red pennant |
| Sun Vault | `sunvault` | A shaft of light crosses a jungle temple as its twelve carved rays dim |
| Night Run | `nightrun` | Neon reflections trail a street coupe with the countdown on its license plate |
| Apex | `apex` | An overhead view of a red open-wheel racer following a striped curb |
| Fastback | `fastback` | A copper muscle car cruises past rolling hills at sunset |
| Velvet | `velvet` | Red stage curtains part gently around gold lettering |
| Admit One | `admitone` | A printed cinema ticket counts down on its perforated stub |
| Side B | `vinyl` | A waveform shrinks beside a vinyl record |
| Paper Fold | `fold` | A paper crane drifts over layers of folded green paper |
| Split Flap | `splitflap` | Large yellow digits flip on a mechanical display |
| Marquee | `marquee` | A row of warm bulbs lights up around a theater sign |
| Daybreak | `daybreak` | Hot air balloons float above sunlit hills |
| Popcorn | `popcorn` | Kernels bob around a striped FansCut popcorn carton |
| Prism | `prism` | Bands of color drift through fluted glass |
| Low Tide | `tide` | A countdown wave recedes as surf rolls onto a sandy beach |
| House Lights | `house` | Dust drifts through projector beams over rows of empty theater seats |
| Aperture | `aperture` | The seconds appear inside a moving camera iris |
| Atrium | `atrium` | Sunlight shimmers on the sea beyond terracotta arches |
| Blue Hour | `bluehour` | Snow falls around a warmly lit chalet in the pines |
| Afterglow | `afterglow` | Warm, defocused highlights drift along the edges of the frame |
| Ribbons | `ribbons` | Fine gold threads ripple against deep navy |
| Hush | `hush` | Soft leaf shadows move across a sunlit wall |
| Northlight | `northlight` | The aurora glows above a mountain lake |
| Timepiece | `timepiece` | Amber sand flows through a glass hourglass as the seconds pass |
| Window Seat | `windowseat` | Clouds drift below an airplane wing in evening light |

The scenes are drawn by `ui/src/lib/intermissions/cards.js`, which FansCut uses
too: there you choose one for a virtual movie and no script is needed. After
adding or changing a scene, add it to `fanscut/virtual/intermissions.json` and
make its small picture again with `node scripts/intermissions/render.mjs --thumbs`.

Some scenes are also the poster of a cut that has none. `--posters` makes those again;
`ui/src/lib/intermissions/posters.js` says which genre gets which scene.

Append a renderer name as a URL fragment, such as `index.html#spellbound`,
to open the gallery on that design. The movie title is editable in every style.

## Export clips

Install the UI development dependencies in `ui/` with `npm ci`. Export uses
Playwright Chromium or Chrome (optionally set `CHROME_PATH`) and FFmpeg with
libx264 and AC-3. Pass the upcoming titles in playback order, omitting the first
film in the cut.

```sh
node scripts/intermissions/render.mjs slipstream "Second Film" "Third Film"
```

This writes `card1.mkv` and `card2.mkv` under `output/intermissions/slipstream/`.
Each run replaces the numbered clips it renders. Higher numbered files from
earlier runs stay in place.

The clips match the scope prototype at 1920 × 816, H.264, 24000/1001 fps,
288 frames (12.012 s) and two silent AC-3 5.1 tracks at 48 kHz. Other virtual
cuts need matching video and audio layouts.

For the local six-break prototype, put a complete set of six clips in
`intermissions/<style>/` beside `serve_hp.py`. It uses Slipstream by default.
Set `FANSCUT_INTERMISSION` to a renderer name or `original` before building
the virtual file. An incomplete set falls back to the six original cards.
Restarting an already mounted library is separate from rendering these assets.
