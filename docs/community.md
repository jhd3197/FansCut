# Sharing with the community

You can share a cut you made, and add one somebody else shared. What travels is where each
film or scene starts and stops. The video never does: everyone makes the cut from their own
files.

## Share a cut

When a virtual movie is in Plex, or a scene cut is built, FansCut asks if you want to share
it. **Not now** ends the question for that cut. You can still share it later from **My cuts**
(More, Share), from the cut's page, or under **Share it** on a virtual movie's page.

The share page has a name, a few words on what makes it good, and a name for you, which can
stay empty. A scene cut can also be a teaser, and says so in the list. The box is ticked
already for a trailer you made from a film's page. Next to it is what people get. FansCut then reads a fingerprint of each place
from your files, about a minute for a long show, and sends the cut. You get a link to pass
on.

What is sent:

- the films by TMDB id and title, or the show with its season and episode numbers
- the times, the order, and how scenes are joined
- short fingerprints of the picture and sound at those times, so the cut also fits another
  release
- the name, the note, your name if you gave one, and whether it is a teaser

What isn't: the films, the cover, file and folder names, your notes on the cut and its
scenes, links, and anything about your Plex. Links in the name or the note are refused.

**Share the changes** sends your cut again after you changed it, and the link stays the same.
**Take it down** removes it. There is no account: your FansCut keeps a key for each cut you
shared, in its database. Without that database you can't change or remove the cut any more,
so keep it in your backups.

A cut you added from the community can't be shared again as yours.

## Add a shared cut

**Community** is in the menu. Whole cuts come first, then teasers, each with a button that adds
it: to Plex if Plex is set up, otherwise to FansCut. Cuts and teasers you lack a film for are at
the end, whole cuts first, and say what is missing. **Make it with what I have** leaves those films out.

If someone sent you the GitHub address of a cut, paste it into the search at the top of
that page. The cut opens with what it takes from each film, and **Make this
movie** does the rest: it adds the cut, lines up your files, builds the movie and puts it in
Plex if Plex is set up. If FansCut finds the finished movie in the output folder
already, it doesn't build it again. If your files have sound in several languages, choose one next to
the button. FansCut keeps that for the next cut.

A film is found by its TMDB id, and a show by its number at TheTVDB. Plain folders only have names,
so FansCut asks [TVmaze](https://www.tvmaze.com) what the show with that number is called, and looks
for a folder with that name. If yours has another name, put the number in it, like
`My name for it {tvdb-12345}`. Virtual movies also find a film by title and year. Your release can be another one than the sharer's; the fingerprints find
the same places in it.

A trailer you add goes [under its film in Plex](timelines.md#trailers-songs-and-shorts-go-under-their-film)
once you built it.

If the cut comes with shorts, songs, trailers or other movies, its page lists them under **More from**
and its name. **Make it** makes that one and nothing else. **Make all** makes the ones that aren't
made yet, the shortest first, and says how long that takes. A movie of more than an hour is only made
from its own page, and the button then says **Make the 2 short ones**. In Plex, another movie stands
next to the cut, and the rest goes under it. From five on, each kind has a heading.

## TV collections

Paste the repository link into **Community** and open it. A TV collection shows
all its films together. Pick a season, search by title or episode code, or
choose a viewing order. **Main story** skips the optional stories. **Full journey**
follows the editor's order, which may skip a shorter version of the same events.

When a film has two versions, **With songs** includes opening and ending sequences
from your own files. **Standard** keeps the original edit. Choose Standard if your
files lack the credits. Select a film to check the required episodes, preview the
edit and see the estimate before you make it. Browsing doesn't start a build.
You can come back for another film at any time. Both versions can be in **My cuts**.
When you open a film through the collection, **Put it in Plex as a movie**
starts unchecked. Leave it unchecked if you want to review the file and put
it in a TV library yourself. Keep your output folder outside Plex's scan paths.

### Share a TV collection

Keep a valid timeline in `fanscut.json` for older players and existing imports.
Add `"collection": "tv/episodes.json"` to that file. FansCut opens the picker when
someone visits the repository. Existing installs still open directly from **My cuts**.

Here is a small `tv/episodes.json`. Paths in it are relative to the `tv` folder.

```json
{
  "schema": 1,
  "title": "Harbor Lights",
  "poster": "art/poster.jpg",
  "songs_default": true,
  "seasons": [{"number": 1, "title": "Spring"}],
  "episodes": [{
    "id": "A01", "code": "S01E01", "season": 1, "number": 1,
    "title": "The Crossing", "tvdb_id": 111, "main": 1, "full": 1,
    "recipe": "cuts/A01.cut.json", "seconds": 5400,
    "songs": "songs/A01.cut.json", "song_seconds": 5580,
    "poster": "art/A01.jpg"
  }]
}
```

- Give each film a unique ID and season/episode pair. Use season zero for specials.
  `main` and `full` are positions starting at 1. Omit a position or use zero to skip that film.
- Put one complete, single-part movie timeline in `tv/cuts/ID.cut.json`. Its TVDB
  number identifies the **source** show. Different films can use different shows.
- For a second edition, use a distinct title and timeline ID in `tv/songs/ID.cut.json`
  and list its path and runtime. Omit both fields for films that only have a Standard
  edit. `songs_default` is optional and defaults to false.
- Posters are optional. Use files under `tv/art/`. Share timings and artwork only.

For the API, read `collection.episodes` from `GET /api/cuts/look?url=…`. Pass the
chosen `recipe` or `songs` path exactly as returned, including `tv/`, as `extra`
on look, preview, install or make. Calling install or make without a selection
still uses the root timeline for compatibility with older clients.

## Shorts, songs and trailers in the same repository

A repository has one main cut, `fanscut.json`. It can have more next to it, each in a file of its
own in the folder `cuts`:

```
fanscut.json
cuts/trailer.cut.json
cuts/harbor-song.cut.json
```

The main cut lists them, in the order people see them:

```json
"extras": ["cuts/trailer.cut.json", "cuts/harbor-song.cut.json"]
```

- **The name ends in `.cut.json`.** Before that come small letters, digits and hyphens. There can
  be 50.
- **The type is inside the file.** `"teaser"` works too, and means trailer.

  | `"type"` | What it is |
  | --- | --- |
  | `"short"` | One side of the story, up to about an hour. People watch it next to the movie |
  | `"song"` | Scenes over a song or a speech from the film |
  | `"trailer"` | A trailer or a teaser |
  | `"movie"`, or none | Another movie, such as the second part of a long story. It has a page of its own, with the same choices as the main cut. **Make all** leaves it out if it is longer than an hour |

- **Everything else is as in any [cut file](timelines.md).** Each has its own title, films and
  fingerprints. An extra can't have extras.

FansCut finds only what the main cut lists. When the main cut gets a new version, the extras
somebody made follow it. FansCut 0.1.15 and older show the main cut and leave the rest out.

A link to a cut opens a page on fanscut.com with a button that opens the cut in your own
FansCut. The website doesn't list the shared cuts or say what is in one. If your FansCut runs
on another computer, tell the page its address once; only your browser keeps it.

## Turn it off

**Settings, General, Ask to share** stops the question. To cut the connection altogether,
empty the address in `config.yaml`:

```yaml
community:
  share_url: ""
```

FansCut reads the list about every ten minutes while you use a page that shows it, and once
more when you open a link to a cut it doesn't know yet. The service is in this repository, under `community/`, and you can run your own.

## API

| Call | What it does |
| --- | --- |
| `GET /api/community` | The shared cuts, what you have for each, and which of yours to ask about |
| `GET /api/community/{id}` | One of them |
| `POST /api/community/{id}/add` | Make it from your files |
| `GET /api/cuts/look?url=` | What a cut in a repository takes from your files, and how long it takes to make. With `&extra=cuts/trailer.cut.json`, another cut there |
| `GET /api/cuts/extras?url=` | The other cuts in the repository of a cut |
| `POST /api/cuts/extras` | Make all of these that aren't made yet, but no movie of more than an hour: `{"url": "", "to_plex": true}`. Answers with the ones that `started` and that `failed` |
| `POST /api/cuts/make` | Make a cut from a repository: `{"url": ""}`, and `"extra": "cuts/trailer.cut.json"` for one of those |
| `DELETE /api/community/{id}` | Take your own one down |
| `GET /api/community/mine/{kind}/{id}` | What sharing your cut would send. `kind` is `virtual` or `timeline` |
| `POST /api/community/mine/{kind}/{id}` | Share it, or send its changes: `{"name": "", "note": "", "by": "", "teaser": false}` |
| `POST /api/community/mine/{kind}/{id}/later` | Don't ask about it again |
