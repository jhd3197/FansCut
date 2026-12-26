# Virtual movies

A virtual movie plays several films as one: all of a series back to back, with a
short intermission between them. A [whole show](#a-whole-show) can be one too.
Nothing is rendered and nothing is copied. A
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
does not guess where a film's credits start: a wrong guess would cut off an ending.
Scenes after the credits are not shown once you pick a point.

Order, films, the seconds of credits and the intermission can change at any
time. FansCut prepares the movie again in a few seconds, and the last version
keeps playing meanwhile.

## A whole show

On a show's page choose **Join into one movie** and pick the seasons. The
episodes follow each other without an intermission, and each is a chapter. At
first they play in full.

FansCut then looks for where each episode's story starts and ends. It listens for
the openings and credits that a season's episodes share, and looks at the picture
around them for the fade most shows have there. This takes a few minutes for a
long show, and runs in the background. The result is a suggestion:

1. Choose **Leave out openings and credits**. You see the first and the last
   picture that would play of every episode. The ones worth checking come first,
   with the reason.
2. Click a picture to choose another point, from one frame every 10 seconds and
   then one every second.
3. Choose **Use these points**. It fills in what is still empty; a point you
   picked stays as it is.

The first episode keeps its opening and the last its credits. An opening that
comes after a first scene is left in, because leaving it out would skip the
scene. Openings and credits you corrected on a season's page are used as they are.

A player can only begin at certain pictures, so an episode can start a few
seconds earlier than the point and stop a few seconds later. It never starts
later or stops earlier. When a start has to be more than 6 seconds early, the
episode's row says so.

Episodes that don't fit the others are named, and **Leave them out** makes the
movie without them. When an episode's file is replaced, FansCut prepares the
movie again by itself the next time you play it. If the new file has another
length, that episode plays in full until you check its points again.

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

Plex plays files, not web addresses, so FansCut's virtual movies are shown to it
as a read-only drive with [rclone](https://rclone.org/downloads/). On Windows
that also needs [WinFsp](https://winfsp.dev/rel/), on Linux and macOS FUSE. The
movie's page has the command for your server; it looks like this:

```bash
rclone mount :http: V: --http-url http://127.0.0.1:6464/api/virtual/drive/ --read-only --vfs-cache-mode off --dir-cache-time 1m --vfs-read-chunk-size 16M --buffer-size 32M
```

Run it on the computer that runs Plex and keep it running while you watch. Then
add a Plex library of type Other Videos with that drive. In its advanced
settings turn off video previews and credits detection, since each reads every
film from start to end. After you change a virtual movie, scan the library again.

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
- Audio and subtitle tracks are matched by language, whatever order a film has
  them in. A film without one of the languages plays its own audio on that
  track, and the page says so.
- When you have several files of a film (another edition or release), FansCut
  plays the one that fits. The film's menu lets you choose.
- HDR films, and audio that is not AC3, E-AC3, DTS, AAC or MP3, join only with
  the intermission off.
- When a film's file is replaced, the movie stops until you choose **Check
  again**. A show does that by itself.
- One movie has at most 500 films or episodes.

## API

| Request | What it does |
| --- | --- |
| `GET /api/virtual` | List them |
| `POST /api/virtual` | Make one: `{"collection": "tmdb-1241"}` or `{"title": "…", "movies": ["…"]}`, or a show with `{"series": "…", "seasons": [1, 2]}` |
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
| `POST /api/virtual/{id}/points` | Look for where a show's episodes start and end; the result is each film's `suggested` |
| `DELETE /api/virtual/{id}` | Forget it; the films stay |
| `GET /api/virtual/drive/` | The folder that `rclone` mounts |
