# FansCut

FansCut makes a separate edit of shows and movies you own. Skip filler, trim
repeated intros and recaps, or rearrange scenes from several films. Your
original files stay untouched. Use Plex, Sonarr, Radarr or a media folder.

Start with a [download](install.md#downloads), with [Docker](docker.md) or
[from source](install.md#from-source).

## What it does

- **Library**: reads series from Sonarr, Plex, or a plain media folder (any mix
  of the three). Path mapping handles containers that see different paths.
- **Matching**: links a series to its MAL and AniList ids (AniList and Jikan
  search, cached, rate limited) or lets you type the ids in yourself.
- **Filler labels**: every episode is `canon`, `mixed`, `filler` or `unknown`.
  You can override any of them. See [Filler data](filler-data.md).
- **Presets**: canon only, canon + mixed, everything, or custom (tick episodes
  one by one). Per-episode include/exclude beats the preset.
- **OP / ED / recap trimming**: fingerprints the audio across a season to find
  the shared opening and ending, recaps at the top, and "next time" previews at
  the end. Every range is editable in the UI. See
  [OP/ED and recap trimming](trimming.md).
- **Cut planner**: turns all of that into an ordered cut list (with padding,
  merging and a minimum segment length) and tells you how much time you saved.
- **Custom segments**: per-episode kept ranges ("my own cut") that beat the
  preset and trims, used exactly as given, for compilations of the parts you
  actually want.
- **Renderer**: ffmpeg concat. Stream copy when the files match, re-encode when
  they don't (or when you ask). Runs as a background job with progress and
  cancel. A dry run shows the exact ffmpeg command without running it.
- **Render cache**: outputs are named after a hash of their inputs, so
  re-rendering an unchanged cut replays the existing file. Each render has a
  keep flag; non-kept files are auto-deleted after `render.ephemeral_days`.
- **Automation**: point a Sonarr Webhook connection at
  `/api/webhooks/sonarr?apikey=<key>` and new episodes queue detection and a
  render automatically (off by default). Scheduled tasks and job notifications
  live on the same page. See [Automation](automation.md).
- **Make a cut with your AI agent**: copy a prompt into Claude Code or Codex and
  tell it what you want, such as a teaser. See [Make a cut with your AI agent](ask-ai.md).
- **AI cuts from notes**: paste the cut notes people publish (what they cut and why,
  never the video) and a configured LLM turns them into a cut you review
  before applying. See [AI cuts from notes](ai-cuts.md).
- **Scene tagging and X-Ray**: index a film's camera cuts and dialogue, tag
  scenes by hand or let an AI propose them (also from Claude Code through
  `fanscut mcp`), see who is on screen, and turn a tag across a collection
  into a cut. See [Scene tagging](scene-tagging.md).
- **Cut files**: export your choices for a series as a small JSON file and import
  them somewhere else. See [Cut files](cut-files.md).
- **Timeline cuts**: rebuild a show (or films) in any order, synced to your
  own files. See [Timeline cuts](timelines.md).
- **Discover**: what your library is one click away from, plus community cuts.
  See [Discover and community cuts](discover.md).
- **Library health**: finds files that would spoil a cut. See
  [Library health](library-health.md).
- **REST API** under `/api`, docs at `/docs`, health at `/healthz`.

## Screenshots

These examples use fictional library data, generated artwork and sample timings.

### Choose the episodes

The *Harbor Lights* season has two filler episodes. The **Canon + mixed**
preset skips both. Change any **Keep** checkbox to override the preset.

![Harbor Lights episode list with two filler episodes unchecked and colored bars marking openings, endings, recaps and previews](screenshots/02-episodes-filler-labels.png)

### Check the runtime

Open **Build cut** and expand **Cut list**. In this example the eight
remaining chapters run for 2 hours and 38 minutes.

![Build cut review with eight of ten episodes selected and the start and end of each chapter](screenshots/03-cut-plan-timeline.png)

### Arrange scenes

In a timeline cut, drag scenes into order and use **Play this join** to
check the transition between two clips.

![Arrange editor showing nine scenes from three films, a preview, and a warning where a cut interrupts dialogue](screenshots/08-arrange.png)

### Explore the app

- [Library](screenshots/01-library.png) and [Discover](screenshots/09-discover.png)
- [My cuts](screenshots/10-my-cuts.png) and [Dry run](screenshots/04-dry-run.png)
- [Jobs](screenshots/05-jobs.png) and [Add to Plex](screenshots/06-settings.png)

## Contributing and license

See [CONTRIBUTING.md](https://github.com/jhd3197/FansCut/blob/dev/CONTRIBUTING.md).
FansCut is MIT licensed, see
[LICENSE](https://github.com/jhd3197/FansCut/blob/dev/LICENSE).
