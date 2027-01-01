# Timeline cuts

Beyond per-episode cuts, a **timeline cut** rebuilds a show in any order:
any range of any episode, grouped into parts, rendered as a new show Plex can
serve (`<Series> (<Edit>)/Season 01/…`, with .nfo files and chapters). The
cut is media-free JSON: source keys in Plex/TVDB numbering, times in
seconds, ordering, and **anchors**: lossy audio/video fingerprints of each
cut point (8 s of binarised audio features and/or 4 fps dHash frames; neither
can be turned back into content).

## Import, sync, render

1. Import a timeline on the series page. Missing sources are reported with the
   parts that need them.
2. Run **Sync**. Each anchor is matched against your own files, so BluRay vs
   streaming vs TV offsets, mid-episode ad cuts and even PAL speedups are
   corrected. In the release the cut was made from, every time stays as it is. In a
   copy that only starts earlier or later, all cut points move together, to the frame.
3. Review the sync report, with per-cut previews.
4. Choose **Build and add to Plex** on the cut's page. The film goes into Plex by
   itself when it is done, and you can leave the page. **Only build** makes the file;
   **Add to Plex** is there afterwards.

Before it starts, the build checks that Plex can open the folder the film will be in.

Both ways are for a cut in one part, which is a film to Plex. FansCut adds
the film's own folder to its library in Plex ("FansCut movies", the one
[joined movies](virtual-movies.md) are in), or makes that library. Nothing else
in your output folder goes in. The film is a normal file, so it plays without
FansCut running. When you build the cut again, Plex gets the new file by itself.

In Plex the film has the cut's own title and tagline. A title that doesn't start with the name of
the show or the films gets that name in front, like "Harbor Lights (No Recaps)". If you change the
title or the summary in Plex, FansCut leaves yours alone.

If one of your Plex libraries already has the output folder, FansCut uses that
one. Plex must be able to open the output folder: on another computer or in a
container, [give both the same folder](docker.md#plex-and-the-output-folder).

### Trailers, songs and shorts go under their film

A trailer is no film of its own, also when it has the film's name. **Add to Plex** puts it
under the film, or the show, as its trailer. Plex takes a trailer only from the film's own
folder, so FansCut puts a copy there, in `Trailers`. It is the one thing FansCut ever writes
in your library. It never writes over a file that was there, and the copy goes away when you
delete the cut. What you built stays in the output folder.

This is for a cut with `"type": "trailer"` in its cut file: a trailer you started on a film's
page, a teaser from the community, or a cut you ticked as a teaser when you shared it. A song,
`"type": "song"`, and a short, `"type": "short"`, work the same way and go in `Shorts`. Older cut files say it with the
category "Teaser" or "Trailer", and that still counts.

- **Made from one film or one show,** it goes under that one.
- **[In the repository of a cut](community.md#shorts-songs-and-trailers-in-the-same-repository),** it goes
  under the movie you made from that cut. If that movie isn't in Plex yet, the trailer waits and is
  added with it. A small file `.plexignore` in that movie's folder keeps Plex from listing the trailer
  as a movie too.
- **Made from several films, on its own,** it is a film to Plex, like any other cut.

The film needs a folder of its own, and FansCut must be allowed to write in it. In a
container the library is often read-only; then build the trailer without Plex and copy the
file to the film's `Trailers` folder yourself. Trailers and songs always have stereo sound in AAC, which
browsers and chat apps can play too.

### A cut in several parts

A cut in several parts is a show. Add the output folder to a library of TV
shows in Plex once, and Plex finds every such cut.

### Check for repeated scenes before Plex

With Plex connected, FansCut checks finished renders before it requests a
Plex update. It also checks a built film when you choose **Add to Plex**.
The setting is on by default under **Settings → All → Add to Plex → Check
for repeated scenes** (`render.plex_review`).

**For a private review, build outside folders Plex already watches.**
Plex can scan those folders independently and an existing Plex item can
already point at a file you replace. The check controls FansCut's requests
to Plex. It does not hide files, change them or check virtual playback.

If the check finds a match, open **Plex update paused** on the cut page.
For a series render or a cut in several parts, open the build in **Activity**.
Compare the marked times in the finished file. If the repeat belongs there,
tick the review box and approve the update. Otherwise edit the timeline and
build again. A changed file, subtitle track or set of source changes needs
a fresh check. If the check fails, the file stays available locally and
FansCut holds the Plex update until you retry successfully.

FansCut looks for replays anywhere in each finished file, even hours apart
or inside a single source. A match shows both times. When several checks
identify the same passage, their labels appear together. Listen to both
versions before trimming. A repeated question can lead to a new reply.

- **Similar shots** compares moving images at four samples per second.
- **Repeated sound** compares recordings on the first audio track, even
  without subtitles. Music or sound effects can also repeat on purpose.
- **Repeated words** compares phrases from a full SRT file next to the
  film. The same words can span different numbers of subtitle cards.

FansCut also flags a nearly frozen picture lasting at least 45 seconds and
subtitle gaps of at least 30 seconds with little motion across a change of
source. Check for continuing dialogue before trimming a still. Short repeats,
paraphrases, changed edits and missing story beats can slip through. Each
part is checked independently. The check takes one extra decoding pass and
about 36 MiB of temporary space per hour with audio. FansCut keeps the report
locally and checks again when the detector changes.

To check an existing file without updating Plex, run
`fanscut replays "Harbor Lights.mkv" --join 150.5 --join 720`. Each optional
`--join` gives a change of source in seconds on the finished timeline. The
command prints JSON. Exit code 0 means no matches, 2 means review the marked
times and 1 means the check failed.

## The editor

The editor (Timelines, then Open) authors cuts from scratch: parts and
segments with drag-to-reorder, preview playback, an AI outline from pasted
chronology notes, and "Export + anchors" to share the result.
`fanscut recipe validate --file` checks a cut file offline. Cuts are listed for
everyone in the [fanscut-community](https://github.com/jhd3197/fanscut-community)
index, whose CI checks each entry.

### In EffectCraft

[EffectCraft](https://github.com/storytold/effectcraft) is a separate app for titles and effects. You don't
need it: FansCut plays and builds cuts without it. If it is on the computer FansCut runs on, **More** has
**Open in EffectCraft** on the page where you change a cut. Pick the first and the last scene. FansCut
cuts them out of your films, makes a project with every scene as a layer of its own, and opens it.

- It is meant for a teaser or a few scenes. A scene from a 4K film takes about 60 MB, and a minute of
  them about a minute to cut out.
- Pictures are copied as they are, HDR too. Sound comes along in stereo, TrueHD as well.
- Speed, volume and sounds laid over a scene are kept. Colour, crops, titles, fades, held pictures and
  transitions stay behind, and the page says which of them your scenes had.
- Your cut and your films don't change, and what you do in EffectCraft doesn't come back to FansCut.
- Projects are in `effectcraft`, in FansCut's data folder. A new one never replaces an old one. **Delete** on
  the same page removes one with your work in it. Deleting the cut leaves them there.
- FansCut must be open on that computer itself, at `localhost`. The Docker version doesn't have this.
- On macOS and Linux, EffectCraft's command-line tool, `effectcraft-cli`, has to be installed too.

### In a video editor

To go on in a real video editor, choose **More**, then **Save for a video editor** on the page where
you change a cut. The file is FCPXML, which [EffectCraft](https://github.com/storytold/effectcraft), DaVinci
Resolve and Final Cut Pro open. In EffectCraft: **File**, **Import**, **Timeline Interchange File**. It has
the scenes in order, each cut to its times in your own films, with their speed, volume and any sound
laid over them. A cut in several parts gets a chapter for each part.

- Colour, crops, titles, fades and transitions stay behind. FansCut says which of them your cut has.
- The file says where your films are on the computer that runs FansCut. An editor on another computer
  asks you to find them.
- It has the folders of your films in it, so share the cut itself, not this file.
- An editor must be able to read your films. Many can't open every MKV. EffectCraft 0.27
  plays them, but a film with TrueHD sound is silent there.
- EffectCraft reads every film to the end before it opens this file. With big films on a server that takes
  many minutes, so use **Open in EffectCraft** for those.
- What you change there doesn't come back to FansCut.

## Notes

You can write notes on the whole cut and on single scenes. They are in the cut file, next to
the times, and all of them are optional:

```json
{
  "title": "The Long Tide",
  "notes": [
    "The songs stay in.",
    "Made for the extended editions.",
    "Picture of the first film sharpened with ExampleSharp 2.1."
  ],
  "parts": [{ "title": "One", "segments": [
    { "src": "M901", "start": 312.4, "end": 498.0,
      "desc": "The harbour at night",
      "note": "Starts a minute later, so the storm comes sooner." }
  ]}]
}
```

- `notes` is a list of up to 50 notes on the cut. If you improved the picture with an AI
  model, this is the place to name it and its version.
- `desc` says what a scene is. The cut's page and the editors show it as the scene's name.
- `note` is what you have to say about that scene, such as why it is cut that way.

Each one is plain text on one line, up to 500 characters.

Write them in **Arrange**, under the preview, or in the advanced editor. The cut's page shows
them. A note doesn't touch the cut points: what **Sync** matched stays, and so do the ones you
moved by hand.

For what changed from one version of a cut to the next, use the releases of its GitHub repo.

## Movies as sources

Timeline sources can also be **movies** (Radarr, Plex movie sections, or a
[movies folder](configuration.md#library)): a source keyed `M<tmdb id>` with
`{"kind": "movie", "tmdb": 27205, "edition": "extended"}`. If a scene's
anchors don't exist in your edition (theatrical vs extended), sync marks the
segment "not in your edition" and the render skips it with a warning.

A source can also have a `title`. Leave it out to keep the names of films out of a
public file: the id is enough, and FansCut fills in the names it knows.

Segments accept `xfade_ms` for an audio crossfade that keeps sync by letting
the outgoing audio run past the video cut. A single-part timeline renders as
a Plex *movie* folder; multi-part renders as a show.

FansCut makes the picture of a cut longer than two minutes in pieces of about that
length, and joins them at the end without encoding again. With an NVIDIA card it makes
three at a time, on a processor with 16 threads or more two, and the sound next to them.
If that is too much for the PC's memory, it goes on with one at a time. The pieces sit
next to the output in a hidden folder and are deleted afterwards, so leave room on that
drive for twice the size of the finished file. FansCut looks at the free space first, and
doesn't start a build that wouldn't fit.

When you change such a cut and build it again, only the pieces that changed are encoded.
FansCut copies the others out of the film from before, without losing quality, and makes
the sound anew. The film has to be where FansCut put it, untouched, and built with the same
settings and the same version of ffmpeg. Delete the film first to make everything anew.

## Toggles and variants

Sources can be `"optional": true`. A **toggle** (`id`, `label`, `default`,
`needs`) switches segments whose `when` names it on (or off with `"!id"`); a
**variant** is a named set of toggle values. A toggle whose films aren't in
your library is disabled and says which film it needs, never an error. Each
variant shows its runtime, and its name goes into the output name.

## Edit operations

Segments take optional edit operations, all applied to your own footage:

- `speed` (0.5–2, pitch kept)
- `hold`
- `video`: `fade_in`, `fade_out`, `crop`, `mirror`, `grade`
- `transition`: `dissolve`, `dip`, `fade`, or `join` for how a
  [virtual movie](virtual-movies.md#how-one-leads-into-the-next) leads into it
  (`style`: `best`, `blend`, `cut`, `intermission`; a build plays it as a cut)
- `j_cut` / `l_cut`
- a sound from another scene (`audio.src` and `audio.start`), see
  [Scenes over a sound](#scenes-over-a-sound)
- `title`: words on the picture (bundled Inter), small in the corner as the scene starts.
  With `"place": "end"` it is an end title: the picture fades out and the words stand large
  in the middle of black for the scene's last seconds, while its sound goes on. The scene
  gets no longer, so give it a `hold` if the fade comes too early. With `"place": "caption"`
  they are large, low in the middle with a black edge, and there at once: for the jokes in a
  short, fast edit

Every field has tight bounds; no raw ffmpeg filters or paths are accepted.
Parts that only join whole files are copied, if the files match. Everything else is encoded
again, so that each scene starts and ends on the right picture. A build that takes more than
ten minutes also offers a **Quick copy** when the files match: it takes minutes and keeps the
film's own picture, but a scene can start a few seconds early.

HDR sources re-encode to HEVC 10-bit
with BT.2020, PQ/HLG and their mastering metadata. Surround sound stays surround,
in 5.1 (7.1 is mixed down to it), when any film of the cut has it. Text subtitle tracks
follow the cut as Plex sidecars (forced tracks stay forced). They go with what you hear:
a line borrowed from another scene (`audio.src`) brings its subtitle, and a J-cut or L-cut
moves it with the sound. A film without a text track in a language gets it from a file next to
it, named `Film.en.srt`, `Film.en.forced.srt` or `Film.en.sdh.srt`; picture subtitles (PGS,
VobSub) can't follow a cut. A trailer, a song or a short
that goes under its film in Plex has them in the video instead, because Plex reads no files next
to those. With `render.effectcraft_cli` set, segment grades go through
[EffectCraft](https://github.com/storytold/effectcraft) instead.

## Scenes over a sound

A song or a speech keeps playing while other scenes are shown, like a music video or a
trailer. In the full editor (**Advanced** on the Arrange page), choose **Scenes over a sound**:

1. Pick the film the sound is from, and where the sound starts and ends. **Hear the start**
   and **Hear the end** play those moments. **Use this sound** puts it in the cut.
2. Pick a scene, how far into the sound it comes and how many seconds it stays, then
   **Lay it over the sound**. The next scene goes on where this one ends. Where there is no
   scene, you see the picture that belongs to the sound.
3. **Play it** plays the sound with its scenes before anything is built. FansCut first makes
   a small copy of each scene, at most 60 a minute. **Next scene starts here** stops it and
   takes that moment for the next scene.

The sound never moves. Change where a scene starts or ends, or take it off again, and only
the picture changes. Fade in, fade out and volume are for the whole sound.

In the cut file each scene names its own sound, and the sound goes on because every
`audio.start` is where the one before it stopped:

```json
{ "src": "TIDE", "start": 66, "end": 76, "audio": { "fade_in": 1 } },
{ "src": "REEF", "start": 25.9, "end": 30.9, "audio": { "src": "TIDE", "start": 76 } },
{ "src": "TIDE", "start": 81, "end": 145, "audio": { "fade_out": 2 } }
```

A sound that goes on like this is built without a break at the cuts.
