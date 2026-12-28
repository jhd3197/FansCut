# Scene tagging and X-Ray

Tag the scenes of your films ("christmas", "snow", "castle") and turn the
tagged scenes of a collection into a cut, such as every Christmas scene of a
film series in film order. Tagging can be done by hand, by FansCut's
own AI job, or by an AI client such as Claude Code through the MCP server.
Every AI suggestion arrives as a proposal that you accept or reject.

## Marcarr does the analysis

The analysis runs in [Marcarr](https://github.com/jhd3197/marcarr), a server of
its own that FansCut calls over HTTP. Marcarr finds the shots, subtitle lines,
scenes, measured signals, cast, faces and tags. It also keeps the tag list and
every tag, FansCut's cut tags (`fc:filler`, `fc:recap`) included; FansCut cuts
the frames and clips its players show.

Without a Marcarr, FansCut still reads one film at a time by itself: **Index** finds the
camera cuts, the subtitle lines and the scenes, which is what an
[AI agent](ask-ai.md) and the editor's check for cut-off lines need. Tags, faces and the
cast come from Marcarr only.

Cut tags made before Marcarr kept them are still in FansCut's database and are
still shown. Copy them to Marcarr once with `POST /api/scenes/tags/move`
(`{"dry_run": true}` only counts). Rows copied are marked, not deleted; a film
Marcarr does not have yet is skipped and can be moved by running it again.

```yaml
marcarr:
  url: http://127.0.0.1:7470   # or FANSCUT_MARCARR_URL; in Compose: http://marcarr:7470
  api_key: ""                  # or FANSCUT_MARCARR_API_KEY
  register_app: true           # tell Marcarr which analysis FansCut needs (below)
  register_key: ""             # or FANSCUT_MARCARR_REGISTER_KEY: a key with only apps:register
  app_url: ""                  # where Marcarr can reach FansCut; shown there, optional
```

From Marcarr 0.2.0, every client that is not on the same machine needs a key:
add one under Marcarr's Settings > Connected apps (scopes below). Set it as
`marcarr.api_key` or `FANSCUT_MARCARR_API_KEY`. FansCut sends it in the
`X-Api-Key` header (or you could use `Authorization: Bearer`); do not put it on
the URL as `?apikey=` — Marcarr refuses that with HTTP 400. In Docker, FansCut is
another container, so it always needs a key; see [Running in Docker](docker.md)
for the Compose overlay. The AI model, tag families and which tags to search
closely are Marcarr's settings.

### The key and its scopes

FansCut never uses Marcarr's admin key. Its app key needs:

| Scope | What FansCut does with it |
| --- | --- |
| `read` | the film's analysis, scenes, signals, faces, jobs and the tag list |
| `propose` | adds tags, the cut tags (`fc:`) included, as proposals |
| `review` | keeps, drops and edits tags for the person using FansCut |
| `run` | asks Marcarr to analyse a film, and cancels a job |
| `apps:register` | tells Marcarr which analysis FansCut needs (below) |

`apps:register` allows that one call and nothing else, not even reading, so it can
sit on a second key: set that one as `marcarr.register_key` (or
`FANSCUT_MARCARR_REGISTER_KEY`) and FansCut registers with it and reads with
`marcarr.api_key`.

**Adding a custom tag.** Asking FansCut to look for a tag outside the shared list
adds it to Marcarr's "My tags" first. In Marcarr up to this release that list is the
person's own, so an app key gets HTTP 403 and FansCut says so (add the tag in
Marcarr's Settings > My tags, then ask again). Marcarr is adding a propose scope
for it; FansCut uses that scope when it lands, never the admin key.

### Registering with Marcarr

At start, FansCut tells Marcarr who it is and which modules it needs (shots,
subtitles, scenes, signals, cast, faces and tags), then repeats it every few hours.
Marcarr lists FansCut under Settings > Connected apps and turns those modules on
for the whole library. Free, local modules turn on at once. **Tags cost AI money**,
so Marcarr holds them until you press *Allow for fanscut* there (or set
`apps.auto_approve_costly`); until then the film page's **Tags** step reads
"Needs your OK: requested by fanscut" instead of "Not tagged". Other modules Marcarr
does not run (switched off in its settings, or its optional extra is not installed)
show their reason the same way. After you allow tags, the page learns it within
half a minute.

Registering happens in the background, so FansCut starts whether or not Marcarr
answers. If it can't (Marcarr is down, the key lacks `apps:register`, the name
belongs to another key, Marcarr is older than 0.3), the log says so once, the film
page's `GET /api/scenes/analysis` carries the reason under `marcarr`, Health shows
a `marcarr` check, and FansCut tries again every few minutes. Only a refusal you
can fix (a key problem) turns the Health check red; a Marcarr that is down or too
old does not. Set `marcarr.register_app: false` to turn it off.

A film is the Marcarr title `movie:tmdb:<id>`, so Marcarr has it once it has
scanned it from Plex. A film Marcarr doesn't have yet shows as not indexed, and
**Index** says so. When Marcarr can't be reached, lists show FansCut's own cut
tags; analysis and content tags wait until it is back. Tag names come from the
last list Marcarr sent (kept as `tags.json` in the data folder) or, before it
ever answered, from the list the installed `marcarr` package ships. Analysis
jobs show on the film's steps and through `/api/jobs/{id}`.

## Index a film

Open a film and choose **Scenes and tags**, then **Index scenes**. Indexing:

- reads the subtitles: a sidecar `.srt` next to the file (`Film.en.srt`), or a
  text track inside it (SRT, ASS, mov_text). Image subtitles (PGS, VobSub)
  can't be read; for those films choose **transcribed** to transcribe the
  audio instead (needs a Prompture speech-to-text key, such as `GROQ_API_KEY`);
- finds every camera cut with the ffmpeg scene score (PySceneDetect when it
  is installed). This reads the whole file once: a few minutes for a 4K film.
  It runs in the heavy job lane, next to renders;
- groups shots into scenes: a scene ends at a cut nobody is talking across.

The index holds times and text only, never images or video, and indexing again
keeps your tags. Measuring signals and matching faces follow the index.

## The tagger

The scenes page shows a frame (or **Play range** for a 480p clip), a strip of
the whole film with lanes for scenes, tags and dialogue, a grid of frames
across the selected range, and its dialogue. Click the strip to pick a scene.

The side panel has:

- **Proposals**: what the AI suggested. Keys: `J`/`K` next and previous, `A`
  accept, `R` reject, `[` and `]` widen the start or end to the neighbouring
  camera cut, `Shift+[` and `Shift+]` narrow them, `Space` play the range.
- **Tags**: accepted and rejected tags.
- **Add**: tag the selected range yourself (your tags are accepted straight
  away), or run the AI on this film.
- **X-Ray**: who is on screen at the playhead, from Marcarr's face matches and
  the tags covering it, with photos from the cast, and the full cast list.

Tags are short slugs (`great-hall`); people are matched to the film's cast,
so a first name in the dialogue becomes the character and the actor.

## The AI job

The tag list, cues and the tags step itself live in Marcarr. FansCut does
not keep a copy of the labelling code. A proposal read back may include
`found_by` (`dialogue`, `look-add`, `hear-hit`, `search-closely-dialogue`
or `search-closely-scene`) when Marcarr includes the occasion-cue fixes
(from [Marcarr #77](https://github.com/jhd3197/marcarr/pull/77), included
in Marcarr 0.3.6). The documented list in [`tags-v1.json`](tags-v1.json)
matches that catalog: snow is not a Christmas cue, and bats or a pumpkin
patch are not Halloween cues.

**Tag** runs Marcarr's tags step over the whole tag list. **Add → Find with
AI** asks for one tag and what it means ("Christmas at the castle: snow,
presents, the feast"): a tag from the list is searched closely, and one that
is not becomes a Marcarr custom tag of this film, with what it means as its
hint. Either way, Marcarr:

1. sends the dialogue, a few minutes at a time, to `ai.model`, which names the
   stretches where the tag applies (a whole film is about 25k tokens);
2. shows each stretch to `ai.vision_model` (or `ai.model`) as a labelled grid
   of frames, about one every 10-15 seconds (3x2 under a minute, 3x3 up to
   three minutes, 4x3 beyond), which confirms it, narrows it to the matching
   tiles and names who is on screen;
3. checks each edge on a second grid of frames 5 seconds apart around it, so
   the start and end land within a few seconds;
4. optionally (**Also look at scenes with no dialogue**) shows every
   near-silent scene too, one grid each, for scenes the dialogue can't reveal;
5. puts each edge on a camera cut nobody is talking across (an end may move up
   to 20 seconds later, a start 20 seconds earlier) so no line is cut off; when
   people talk straight through every cut, it stops in the first pause between
   lines instead. Then it leaves proposals. A stretch already tagged with the same tag is skipped, so
   running it again is safe.

Any [Prompture](https://github.com/jhd3197/prompture) model works:
`claude/...`, `google/...`, `openai/...`, `ollama/...`. A local vision model
such as `ollama/qwen3-vl:8b` is a good, free `vision_model`.

## Collections and cuts

**Tagged scenes** on a collection page lists every tagged scene of its films,
with a filter per tag. Pick a tag and **Make the cut**: the accepted scenes
become a [timeline](timelines.md) with one segment per scene, in film (source)
order, ready to sync and render. Proposals don't count until you accept them.

`POST /api/scenes/to-timeline` still accepts a single `tag`. It also takes
`tags_any` or `tags_all` for a themed cut (for example Christmas or snow),
an optional `found_by` filter, and `min_segment` / `max_segment` in seconds.
Accepted scenes only, unless you set `status`. Overlapping or touching moments
on the same film become one segment. Find uses the same idea: an Any/All
toggle next to Tags, so `christmas` OR `snow` is one search (`?match=any`).

A tag read back from Marcarr can carry `found_by` (dialogue, look, a heard
cue, or a close search). On a film's Scenes page and on a Library Tags
detail page you can filter and sort by that and by status, so a leftover
false Christmas tag is easy to find and reject.

The built-in **Winter edition** template (`winter-edition`) is that cut of the
films you pick: accepted `christmas` or `snow` scenes, at least two seconds,
in source order. Preview and create it from New cut, like the other templates.

## Cast

Films in Plex use the cast Plex already has. Other films use TMDB credits when
`catalogues.tmdb_api_key` (or `FANSCUT_TMDB_API_KEY`) is set; a v3 key or a v4
read token both work.

## MCP server: let Claude Code tag films

To have an agent make a cut you don't need this: [copy a prompt](ask-ai.md) instead. The MCP
server is for agents that should tag films as well.

```bash
pip install "prompture[mcp]"
fanscut mcp                      # stdio; talks to http://127.0.0.1:6464
fanscut mcp --url http://nas:6464
```

Add it to Claude Code (or any MCP client), for example in `.mcp.json`:

```json
{"mcpServers": {"fanscut": {"command": "fanscut", "args": ["mcp"]}}}
```

The tools go through the running FansCut's API: `list_films`,
`film_overview`, `index_film`, `job_status`, `read_dialogue`, `look` (a
labelled frame grid as an image), `frame`, `camera_cuts`, `cast`,
`propose_scene`, `list_tags`, `update_scene`, `run_ai_tagging`,
`collection_tags` and `make_timeline`. A typical session: index the films of a
collection, read the dialogue in 10-20 minute chunks, `look` at the stretches
that matter, `propose_scene` for each hit, then accept them in the tagger and
`make_timeline`.

## API

Everything is under `/api/scenes` (see `/docs`): `films`, `film`, `index`,
`transcript`, `shots`, `sheet`, `frame`, `clip`, `cast`, `xray`, `tags`
(`GET`/`POST`, `PATCH`/`DELETE /tags/{id}`), `tag-counts`, `ai`,
`collection` and `to-timeline`. Film keys contain `:` and spaces, so they
travel as a `key` query parameter.

## Limits

- Face matching is Marcarr's (it needs `opencv-python-headless` there) and looks
  at a few frames per scene, so the face boxes at the playhead are from the
  nearest frame Marcarr looked at.
- HDR frames come out without tone mapping: flat colours, still readable.
- Clips for **Play range** are capped at 5 minutes and cached under
  `<data_dir>/scenes`.
