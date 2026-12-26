# Virtual movies

A virtual movie plays several films as one: all of a series back to back, with a
short intermission between them. Nothing is rendered and nothing is copied. A
player sees one long file, and FansCut fills it from your own films while it
plays. Seven films of 67 GB take about 9 MB, which is the intermissions.

## Make one

1. Open **Virtual movies** in the menu. FansCut looks for film series in your
   library and shows which ones can be joined. Choose **Join**. A collection's
   page has the same thing as **Join into one movie**, and a merge on Discover
   as **Join without a new file**.
2. FansCut checks that the films fit together, then reads where everything is
   in each one. That happens once per film and takes about half a minute for a
   large film on a network drive.
3. Choose **Pick where credits start** and click the first frame with credits.
   You get one frame every 30 seconds, then one every 2 seconds. The film stops
   15 seconds after that point and the intermission starts.

A film without a picked point plays in full, and so does the last film. FansCut
does not guess where credits start: a wrong guess would cut off an ending.
Scenes after the credits are not shown once you pick a point.

Order, films, the seconds of credits and the intermission can change at any
time. FansCut prepares the movie again in a few seconds, and the last version
keeps playing meanwhile.

## Between the films

There are fifty drawn intermissions, from Spellbound and Jumpgate to Hush. Each
lasts 12 seconds and names the film that comes next. A new movie starts with one
that suits its films: Spellbound for magic, Jumpgate for space, Black Sail for
pirates. Choose **Change** under Between films to see them all move with your
own titles.

Your browser draws them, one for each film, and FansCut keeps them. Eight films
take about a minute, with the page open. A plain card plays until they are
there. The plain card can also be your choice, and is the only one with a length
you can set.

## What it finds

FansCut comes with a list of over a thousand film series and the TMDB ids of
their films, taken from [Wikidata](https://www.wikidata.org/) (public domain).
Films without an id are matched by title and year. Your own Plex and Radarr
collections count too. Looking opens the films but changes nothing, and the
answers are kept: the first look takes a few minutes for a large library, later
ones only read films that are new or replaced.

A series is **ready** when every film you have fits. Under **Some films fit**
you can join the ones that do. The rest are listed with the reason.

## The cover

The cover is made from the posters FansCut already shows for your films, from
Plex, Radarr or the film's folder. Choose between four collages and any single
film's poster. **Design a poster** opens an editor with seven designs, where you
pick the artwork, the text and the color. **Upload a picture** takes one you made
elsewhere (JPEG, PNG or WebP; it is cropped to 2:3). FansCut puts it next to the movie as `poster.jpg`, with a
`fanart.jpg` for the background, so players that read local pictures pick it up
when they scan.

## Watch it in Plex

Choose **Add to Plex**, on a film series or on the movie's own page. FansCut
turns on a drive with your virtual movies, makes a Plex library for it called
FansCut movies, waits until Plex has found the movie and gives it its cover. Then
the button says **Open in Plex**. Connect Plex in Settings first.

The drive is there because Plex plays files, not web addresses. It takes two free
programs on Windows, [rclone](https://rclone.org/downloads/) and
[WinFsp](https://winfsp.dev/rel/), installed once; the page has the commands. On
Linux and macOS it takes rclone and FUSE. FansCut turns the drive on when it
starts and off when it stops, so the movie plays while FansCut is running.
**Turn the drive off** is on the movie's page.

- The new library has video previews and credits detection turned off, since each
  reads every film from start to end. If you already have a library for that
  drive, FansCut uses it, leaves its settings alone and tells you when one of
  those is on.
- After you change a movie, FansCut shows Plex the new version by itself. After
  you only changed its cover, choose **Update in Plex**.
- On Windows a drive is only there for the user who started it. Run FansCut and
  Plex as the same user, and neither as administrator.
- On Linux Plex has a user of its own. Add the line `user_allow_other` to
  `/etc/fuse.conf` so it can open the drive.
- If Plex refuses the library, add one yourself: type Other Videos, with the
  folder the page names. Then choose **Add to Plex** again.

### Plex on another computer

This is also the way when FansCut runs in Docker. The drive has to be on the
computer that runs Plex, so you turn it on there. The movie's page has the
command; it looks like this:

```bash
rclone mount :http: V: --http-url http://192.168.1.20:6464/api/virtual/drive/ --read-only --vfs-cache-mode off --dir-cache-time 1m --vfs-read-chunk-size 16M --buffer-size 32M
```

Keep it running while you watch. Tell FansCut the drive's folder as that computer
sees it, such as `V:\` or `/mnt/fanscut`, and choose **Add to Plex**. It does the
rest and remembers the folder.

With `server.auth: api_key`, the command also needs your key. Use the read-only
`server.viewer_key`.

## Watch it elsewhere

The movie's page has a direct address too. VLC opens it as a network stream, and
Jellyfin plays it from a `.strm` file. FansCut has to be running.

## What fits together

- Every film must be an MKV with H.264 or HEVC video. MP4 and AVI are refused
  for now; `mkvmerge` can put an MP4 into an MKV without re-encoding it.
- Codec, bit depth, frame rate, HDR and picture size must match, and so must the
  audio format of each track. The page names the film that is different and why.
  You can leave it out.
- Black bars in the file are the exception: a film with them fits films without,
  because FansCut tells the player to hide them. It never cuts into the picture.
- Dolby Vision is extra data on top of an HDR10 picture. When only some of the films
  have it, or they have different kinds, the movie leaves it out and plays in HDR10.
  Films with Dolby Vision and no HDR10 picture (profile 5) join only with each other.
- Audio and subtitle tracks are matched by language, whatever order a film has
  them in. A film without one of the languages plays its own audio on that
  track, and the page says so.
- When you have several files of a film (another edition or release), FansCut
  plays the one that fits. The film's menu lets you choose.
- HDR films, and audio that is not AC3, E-AC3, DTS, AAC or MP3, join only with
  the intermission off.
- When a film's file is replaced, the movie stops until you choose **Check
  again**.

## API

| Request | What it does |
| --- | --- |
| `GET /api/virtual` | List them |
| `POST /api/virtual` | Make one: `{"collection": "tmdb-1241"}` or `{"title": "…", "movies": ["…"]}` |
| `GET /api/virtual/{id}` | Films, settings, state and problems |
| `PUT /api/virtual/{id}` | Change `title`, `films`, `credits_seconds`, `intermission`, `intermission_seconds`, `style` or `cover` |
| `GET /api/virtual/{id}/cover` | The cover; `?style=` shows another one |
| `PUT /api/virtual/{id}/cover` | Use a picture as the cover; it is the body |
| `GET /api/virtual/intermissions` | The drawn intermissions |
| `GET /api/virtual/{id}/undrawn` | The films whose intermission is not drawn yet |
| `PUT /api/virtual/intermissions/{style}?title=` | Keep a drawn one: 288 JPEGs of 1920 x 816, one after the other |
| `GET /api/virtual/sets` | Film series in your library and which can be joined |
| `POST /api/virtual/sets/look` | Look again |
| `POST /api/virtual/{id}/prepare` | Check the films again |
| `DELETE /api/virtual/{id}` | Forget it; the films stay |
| `GET /api/virtual/drive/` | The folder that `rclone` mounts |
| `POST /api/virtual/{id}/plex` | Add it to Plex, or show Plex the newest version; `{"folder": "…"}` when Plex runs elsewhere |
| `GET /api/virtual/{id}/plex` | Whether it is in Plex, and what is still needed |
| `GET /api/virtual/plex` | What Add to Plex needs, and whether the drive is on |
| `DELETE /api/virtual/plex/drive` | Turn the drive off |
