# Chapters as episodes

If a finished volume already has chapters, FansCut can turn each chapter into a
separate episode in Plex. A show with three volumes gets up to three numbered
seasons. **Full Volumes** holds the uninterrupted files. Use the playlist to
play those files in order without repeating the chapter episodes. Plex may pause
briefly between volumes.

The chapter drive serves the original picture and audio packets as seekable
MKV files. It keeps indexes in memory. Full Volumes uses ordinary hard links,
so the two views share the same video storage. Players may report the apparent
size of each virtual episode. Only the artwork, metadata and indexes take
additional space in FansCut. Plex maintains its own cache.

## Register a folder

Use a local Plex server and a folder with one finished file per volume.
Keep the folder on the same file system as FansCut's output so hard links
work. On Linux and macOS, give Plex access to the media group if it runs
as a separate user. Artwork and NFO files allow group reads when the
umask permits them. On the FansCut computer, from the normal working directory, run

```sh
fanscut chapters add "Harbor Lights"
```

For a source checkout, use `python -m fanscut` in the project's virtual
environment in place of `fanscut`. Use the same configuration as the server.

FansCut takes the folder name for the show title. It orders files by name,
with 2 before 10. To set the order explicitly, put `Harbor Lights.m3u8`
in that folder. List one local file name per line. A name can reserve a
position for a missing volume. No web links or paths outside the folder
are accepted in this playlist.

Optional JPEGs include `poster.jpg`, `background.jpg`, `volume-1.jpg`,
`volume-2.jpg`, and `stills/S01E01.jpg` for individual episodes. A JPEG with
the video's base name can stand in for the volume poster.

Open **Settings → All → Add to Plex → Chapters as episodes**. Review the
plan, then use **Add to Plex**. Registration alone never publishes. The
publisher uses a dedicated **FansCut shows** TV library with the Plex NFO
agent. It leaves unrelated shows and conflicting playlists alone.

## When something is missing

- **Chapters.** Each chapter starts on an independent video frame close to
  its marker. This works with supported H.264 or HEVC MP4 or MOV files with
  sound. FansCut checks every boundary and rejects unsafe cuts.
- **Full volume only.** The file is present but has fewer than two chapters,
  an unsupported layout, or no suitable frame at a boundary. A missing
  [drive prerequisite](virtual-movies.md) also leaves full playback available.
  FansCut does not re-encode the file. MKV inputs use full playback.
- **Missing.** First publication skips that file and keeps the other volume
  numbers. When the file arrives, use **Check again** and **Update in Plex**.
  If the file was never listed, register the folder again with new volumes
  appended. Existing published volume paths must keep their positions.
- **Offline.** Keep FansCut running for chapter playback. It brings its
  read-only chapter drive back on startup. The full files and playlist still
  work with FansCut closed. If Plex scanned while the drive was unavailable,
  start FansCut and use **Update in Plex**. If a previously published season
  cannot be rebuilt, FansCut preserves the old layout and reports the issue.

## Choose titles and artwork

Use a trusted local JSON file to list files in several directories, choose
a custom playlist or Recommended row, or keep a particular volume whole.
Paths are relative to the JSON file unless absolute. Run
`fanscut chapters add harbor.json` and review the plan as above.

```json
{
  "id": "harbor",
  "title": "Harbor Lights",
  "summary": "Two journeys across the bay.",
  "playlist": "Harbor Lights · Both volumes",
  "shelf": "Harbor Lights · Volumes",
  "poster": "poster.jpg",
  "background": "background.jpg",
  "full_poster": "complete.jpg",
  "stills": "stills",
  "volumes": [
    {"title": "First Light", "file": "first.mp4", "poster": "first.jpg", "still": "pier.jpg"},
    {"title": "The Tide", "file": "second.mp4", "chapters": false}
  ]
}
```

Only `id`, `title` and `volumes` are required. Each volume needs a title and
file. A volume's `still` is the thumbnail in Full Volumes. `shelf` adds a
season row in this library's Recommended tab. Local manifests belong in your
own library and can contain private paths. Do not publish them as community
cut recipes.
