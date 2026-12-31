# Virtual movies

If you already have a finished film and want an episode for each chapter,
see [Chapters as episodes](chapter-shows.md).

A virtual movie plays several films as one: all of a series back to back, with a
short intermission between them. A [whole show](#a-whole-show) can be one too.
Nothing is rendered and nothing is copied. A
player sees one long file, and FansCut fills it from your own films while it
plays. Seven films of 67 GB take about 9 MB, which is the intermissions.

## Make one

1. Under **My cuts**, open **Join a series**. FansCut looks for film series in your
   library and shows which ones can be joined. Choose **Join**. A collection's
   page and a joined series under **Ideas** have the same thing as **Join into one
   movie**. A series with films that don't fit the others says so: tick **With a
   copy that fits**, or find it under **With a copy**, and FansCut
   [converts those first](#a-copy-that-fits).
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

## Ready-made

Some joined movies are already made and checked, such as a series of films with an
intermission before each one. FansCut has none of its own. It reads them from the
[community list](https://github.com/jhd3197/fanscut-community#joined-movies), where anybody
can add one, and keeps what it read last for when you are offline. Each goes by a name of its own.

A cut knows what it plays by id: a film by its TMDB id, a show by its TVDB id. **Ideas**
and **Join a series** show the ones your library has films or episodes for, and say
which of yours they play. Sonarr and Plex know the ids. In a plain folder FansCut goes by
the title and year, and asks TVmaze what the show with that number is called. If it doesn't find
a show there, put the id in the folder's name, like `{tvdb-555}`.

**Add to Plex** makes one and puts it there; **Make it** only makes it. FansCut
finds where each film or episode starts and ends in your own files, so your
release can be another one. Places it isn't sure of are marked, and what you
don't have is left out and named. You can change everything after that, like in
any virtual movie.

A film or episode that doesn't fit the others gets [a copy that does](#a-copy-that-fits)
by itself, before the movie is prepared and added to Plex. The page says first how
many need one and how much room they take at most, once FansCut has looked at your
files. When a copy fails, for example because the disk is full, the movie's page says
which one and why; **Check again** tries it once more. A movie you put together
yourself always asks before it makes copies.

The first time takes a while, because FansCut reads where everything is in the
films. On a network drive the eight films of Stag (75 GB) took 7 minutes, and the
three of Hike in 4K (180 GB) 42. After that, changes take seconds.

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

Once an episode's end is saved, the next one is
[joined](#how-one-leads-into-the-next) to it without the fade between them. Everywhere
else a player can only begin at certain pictures, so an episode can start a few
seconds earlier than the point and stop a few seconds later. It never starts
later or stops earlier. When a start has to be more than 6 seconds early, the
episode's row says so.

Episodes that don't fit the others are named. FansCut can [make a copy that
fits](#a-copy-that-fits), or **Leave them out** makes the movie without them.
When an episode's file is replaced, FansCut prepares the
movie again by itself the next time you play it. If the new file has another
length, that episode plays in full until you check its points again.

## How one leads into the next

Most episodes end on a fade to white or black, hold it, and the next one fades
in from it. In one long movie that is a hole in the story, so FansCut makes a
short clip for each join, 5 to 15 seconds long, and plays it instead of that part
of both files. **Joins** on the movie's page shows them all in order, each with
a preview. **Play them all** runs through them. For each one you can choose:

- **Best**: a blend when the ending fades to one colour, else a cut. This is
  what a show gets by itself.
- **Blend**: the colour is taken out of both fades, and the next scene comes in
  where the fade was.
- **Cut**: straight to the next scene, at the last clean picture.
- **As they are**: one file after the other, fades and all.
- **Intermission**: a pause, like between films.

In a blend and a cut the music of the ending rings out over the next scene, and
you hear that scene just before you see it. **1 s earlier** and **1 s later**
move the end of one episode or the start of the next. Only that join is made
again.

A clip is checked before it is used: the right number of pictures, the right
colours, no hole in the sound. When a blend does not come out, FansCut makes a
cut, and else leaves the two as they are; the join says why. Films can have joins
too, once you picked where the credits start. HDR films can't.

## A copy that fits

One episode in another size, frame rate or format would stop the whole show.
**Make a copy that fits** converts just that one to what the others have, and
says first how much room it takes at most. **Join a series** does the same
for a film series, in one go with joining it and adding it to Plex, and a
[ready-made](#ready-made) movie gets its copies without asking. What already
matches is copied as it is: a file with the right picture and sound is only packed another way. An
episode of 25 minutes takes about two minutes on a fast processor, less with
`ffmpeg.nvenc` on.

Your own file stays as it is. The copies are in `virtual/copies` in FansCut's
data folder, and every virtual movie can use them. A copy is deleted when no
virtual movie has that film any more, or when its file is replaced. HDR pictures
can't be converted.

## A better picture

Your graphics card can make a better copy of every film or episode. **Make it look
better** on the movie's page opens a page with three steps. Turn on what you want:

- **Clean up** takes away noise and the blocks of a small file.
- **Sharper** draws the picture again, larger and cleaner.
- **HDR colours** makes bright parts brighter and colours richer, for a TV with HDR.

They run in that order and make one copy. The page shows one picture before and after;
drag across it to compare. With more than one step on, you can also look at each of them
alone. HDR only shows on a screen with HDR.

### The tools

The steps are done by tools that FansCut doesn't come with. The page has a button for
each one that works on your computer, and says how large it is. FansCut checks that the
file is the right one before it uses it, and keeps it in `sharpen` in its data folder.

| Tool | Steps | Works on |
| --- | --- | --- |
| [Real-ESRGAN](https://github.com/xinntao/Real-ESRGAN/releases/tag/v0.2.5.0) | Sharper | Graphics cards with Vulkan. The button is for Windows; for Linux and macOS the page shows how to do it by hand |
| [NVIDIA's video effects](https://pypi.org/project/nvidia-vfx/) | All three | Windows with an NVIDIA RTX card and driver 570.65 or newer. It belongs to NVIDIA and has NVIDIA's licence |

Neither works in the Docker image.

For drawn shows, **Animation** has the cleanest lines. **Animation, bolder** is stronger
and slower. For films with actors, **Real people, fast** looks natural, **Real people,
crisp** has harder edges, and **Real people** shows the most detail but takes many times
longer.

You can add models for Real-ESRGAN. Each is a `.param` and a `.bin` file with the same
name; put both anywhere in the `sharpen` folder. FansCut takes how many times larger a
model draws from its name, such as `x2`, and else expects 4 times.

### How large it gets

Many files were stretched from a smaller one, a DVD for example. FansCut measures how
much detail there really is and draws from that, which looks cleaner. You can choose
another size. With **Sharper** on, files with up to 720 lines of detail become 1440 lines
high, larger ones 2160. Without it, the picture keeps its size.

### Making the copies

FansCut makes one copy after the other. On a fast graphics card each step takes about as
long as the films run, so one step takes a day for a long show and three take three. You
can close FansCut: it goes on the next time it starts, with the film it was at. Until
every copy is made, the movie plays from the films' own files, because one movie has one
kind of picture. Then it changes over by itself. **Originals** and **Better copies** on
the page change between the two, and the copies stay.

The films' own files stay as they are. The sound is copied as it is, and so are the
subtitles. Without HDR the colours stay those of the film: models shift them a little,
and FansCut puts them back. Each copy is compared with its film before it is used.
Blended joins and intermissions work with HDR copies too.

The page says how much room the copies need. They are in `virtual/sharper` in FansCut's
data folder, or in another folder you pick on the page. A copy is deleted when no virtual
movie has that film any more, or when its file is replaced. Copies made with other steps
stay until you delete them on the page.

Films that are HDR already can't get a better copy, and films larger than 1080p can't be
drawn sharper.

## When the sound is in another format

One 4K film has E-AC3 sound, the next DTS, the third TrueHD, or one has AAC in 5.1
and the next in stereo: a player can't switch between them inside one file. FansCut first looks for a format that most of the
films have on any track, such as the AC3 track most discs carry next to a better
one. For a film without it, FansCut makes that one track from the film's own
sound, in AC3, E-AC3, DTS or AAC. The picture is not copied, so a four-hour film
takes about 1 GB and not 50.

This happens by itself while the movie is prepared. The movie's page says for
each film which track plays. The film's own sound stays as a track you can pick, but
only that film has it: the others are silent there. The tracks are in
`virtual/sounds` in FansCut's data folder, and go when no virtual movie has
that film any more.

Commentary is never taken for a film's sound, and surround sound never becomes
stereo.

## Share it

**Share with the community** puts the movie on the list other people see in their
FansCut. See [Sharing with the community](community.md).

**Save as a cut file** writes down which episodes or films play, from where to
where and how they are joined. It has no video or sound in it, and no names of
your files. Someone else opens **Join a series** and chooses **More**, then **Open a cut file**,
and gets the same movie from their own files. Their release can be another one:
each place has a [fingerprint](timelines.md) that FansCut looks for in the file.
Places it isn't sure of are marked under **Starts and ends**.

With two versions of a film, FansCut takes the one as long as theirs: an extended
version has its scenes in other places than the one from cinemas.

What the other library doesn't have is left out and named. A cut file that
reorders scenes or changes the picture is for [timelines](timelines.md), and is
refused here. FansCut 0.1.6 and older can't read the joins in these files.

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
[WinFsp](https://winfsp.dev/rel/). The page has a button for each that is missing, and so has
[Settings, under Programs](configuration.md#programs). On
Linux and macOS it takes rclone and FUSE. The button gets rclone; FUSE you install yourself. On a
Mac, don't use the rclone from Homebrew, since that one can't make drives. FansCut turns the
drive on when it starts and off when it stops, so the movie plays while FansCut is running.
**Turn the drive off** is on the movie's page.

- The new library has video previews, credits detection and loudness analysis turned
  off, since each reads every film from start to end. If you already have a library for that
  drive, FansCut uses it, leaves its settings alone and tells you when one of
  those is on.
- Every virtual movie goes in that one library. When the drive gets another letter,
  or a second FansCut uses the same Plex, its folder is added to FansCut movies
  instead of making another library. Movies on a new letter are new to Plex, so it
  forgets how far you had watched them.
- After you change a movie, FansCut shows Plex the new version by itself. After
  you only changed its cover, choose **Update in Plex**.
- On Windows a drive is only there for the user who started it. Run FansCut and
  Plex as the same user, and neither as administrator.
- Plex converts the video for some players and lower qualities. On a graphics card
  that stops where a film with black bars meets one without them. Play it in
  original quality, or turn off hardware acceleration in Plex. Episodes that
  differ by a few pixels are fine.
- On Linux Plex has a user of its own, who may not open the drive until
  `/etc/fuse.conf` has the line `user_allow_other`. The page has the command. When
  your home folder is closed to other users, as on Ubuntu, FansCut puts the
  drive in `/var/tmp`, where Plex can reach it.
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

- Every film must be an MKV or MP4 with H.264 or HEVC video, in any mix. A player
  sees an MP4 as an MKV; the file stays as it is. For an AVI, or an MP4 made for
  streaming, FansCut can [make a copy](#a-copy-that-fits), without encoding it
  again when it matches.
- Codec, bit depth, frame rate, HDR and picture size must match. The page names the
  film that is different and why. You can leave it out or make a copy that fits.
  23.98 and 24 frames a second count as the same: each film keeps its own speed.
- Sound can be in different formats when one of the films has AC3, E-AC3, DTS or AAC:
  FansCut [makes the track that is missing](#when-the-sound-is-in-another-format).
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
  the intermission off, and without blends and cuts.
- When a film's file is replaced, the movie stops until you choose **Check
  again**. A show does that by itself.
- One movie has at most 500 films or episodes.

## API

| Request | What it does |
| --- | --- |
| `GET /api/virtual` | List them. `served`: it can be played; `going`: it is being made |
| `POST /api/virtual` | Make one: `{"collection": "tmdb-1241"}` or `{"title": "…", "movies": ["…"]}`, or a show with `{"series": "…", "seasons": [1, 2]}`. `"copies": true` first makes copies of the films that don't fit |
| `GET /api/virtual/{id}` | Films, settings, state and problems |
| `PUT /api/virtual/{id}` | Change `title`, `films`, `credits_seconds`, `intermission`, `intermission_seconds`, `style` or `cover` |
| `GET /api/virtual/{id}/cover` | The cover; `?style=` shows another one |
| `PUT /api/virtual/{id}/cover` | Use a picture as the cover; it is the body |
| `GET /api/virtual/intermissions` | The drawn intermissions |
| `GET /api/virtual/{id}/undrawn` | The films whose intermission is not drawn yet |
| `PUT /api/virtual/intermissions/{style}?title=` | Keep a drawn one: 288 JPEGs of 1920 x 816, one after the other |
| `GET /api/virtual/sets` | Film series in your library and which can be joined. `copies`: the films that need a copy for all of them to fit, and the bytes these take at most |
| `POST /api/virtual/sets/look` | Look again |
| `POST /api/virtual/{id}/prepare` | Check the films again |
| `GET /api/virtual/{id}/joins/{n}/preview` | The seconds around where film `n` follows the one before it, as an MP4 |
| `POST /api/virtual/{id}/copies` | Make copies of the films that don't fit; `{"films": ["…"]}` for some of them. Each film's `fix` has the size |
| `GET /api/virtual/{id}/sharper` | Its better copies: the steps and what can do them, how many are made, and how large they get. `?way=` (once for each step) and `?detail=` ask about another choice |
| `PUT /api/virtual/{id}/sharper` | `{"on": true, "ways": ["…"], "detail": 480}` makes the copies that are missing and then plays them; `{"on": false}` stops that and plays the films' own files |
| `GET /api/virtual/{id}/sharper/look?way=&stage=` | One picture after so many steps; `stage=0` is the film's own. `&film=` counts from 0 and `&t=` is in seconds |
| `DELETE /api/virtual/{id}/sharper` | Delete the better copies that no virtual movie uses |
| `POST /api/picture-tools/{id}` | Download one of the tools for a better picture |
| `GET /api/programs` | FFmpeg, rclone and WinFsp or FUSE: which are there, and how far a download is |
| `POST /api/programs/{id}` | Get one of them. For WinFsp, Windows asks on the computer that runs FansCut |
| `GET /api/virtual/{id}/cut` | It as a cut file |
| `POST /api/virtual/from-cut` | Make one from a cut file: `{"cut": {…}}`, or a ready-made one by its `id`: `{"ready": "…"}` |
| `GET /api/virtual/ready` | The ready-made cuts that your library has something for. `of`: what your library calls the films or the show. `copies`: as for the film series, once they were `checked` |
| `POST /api/virtual/{id}/points` | Look for where a show's episodes start and end; the result is each film's `suggested` |
| `DELETE /api/virtual/{id}` | Forget it; the films stay |
| `GET /api/virtual/drive/` | The folder that `rclone` mounts |
| `POST /api/virtual/{id}/plex` | Add it to Plex, or show Plex the newest version; `{"folder": "…"}` when Plex runs elsewhere |
| `GET /api/virtual/{id}/plex` | Whether it is in Plex, and what is still needed |
| `GET /api/virtual/plex` | What Add to Plex needs, whether the drive is on, and how far the `movies` on their way are |
| `POST /api/virtual/plex` | Add every ready-made movie you have all of; `{"folder": "…"}` as above. `added` and `failed` say which |
| `DELETE /api/virtual/plex/drive` | Turn the drive off |
