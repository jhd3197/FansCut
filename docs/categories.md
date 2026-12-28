# Categories

A category is a list of films that belong together: Magic, Heists, Space,
Christmas. FansCut comes with 56 of them. Switch one on and it
becomes a collection in Plex, a box set in Jellyfin, or both, with a poster.
FansCut then keeps it up to date with your library.

## Switch one on

1. Set up Plex or Jellyfin under Settings, Sources. Jellyfin needs its
   address and an API key (its Dashboard, API Keys). FansCut only uses it for
   categories; it does not read films from it.
2. Under **Library**, open **Categories**. Each one shows how many of its films you have.
3. Choose **Add to Plex**, or open the category and pick where it goes. **Row on
   the Plex home page** puts it there too.

With more than one film library in Plex, each library that has two or more of
the films gets its own collection.

## Make it yours

- **Leave out** takes a film away, and the search box adds one the list lacks.
- A category can have another name.
- **Design a poster** makes one from your films' artwork, and **Upload a
  picture** takes any JPEG, PNG or WebP. Without either, the poster is a collage.
- **New category** starts an empty one with your own films.

The category called **FansCut** holds what FansCut made: your virtual movies, and
the cuts you built. A virtual movie also joins every category that all its films
are in, so eight films about wizards show up in Magic.

## What FansCut changes, and what it leaves alone

- It only changes collections it made. When Plex already has a collection with
  the same name, the category says so and nothing is touched.
- A film you take out of the collection in Plex or Jellyfin stays out. One you
  put in there by hand stays in.
- Switching a category off removes its collection. If you put films in by hand,
  the collection stays with those.
- Your films, their files and their own posters never change.
- The collection FansCut adds rendered cuts to (Settings, Add to Plex) may be
  older than this page. It keeps its poster and its films.

## When it updates

After every change, every night at 05:30 (`schedule.categories`), and with
**Update now**. A new film shows up once Plex or Jellyfin has scanned it and
knows its TMDB id.

## Where the lists come from

The lists are made from [Wikidata](https://www.wikidata.org/) (public domain) by
genre, subject, studio and award, and ship with FansCut, so nothing is looked up
online. Films are matched by TMDB id. The lists are not complete: a film that
Wikidata does not describe well is missing until you add it.
`scripts/build-categories.py` makes them again.

## API

| Request | What it does |
| --- | --- |
| `GET /api/categories` | All of them, with how many films you have |
| `POST /api/categories` | Make one: `{"name": "…", "movies": ["…"]}` |
| `GET /api/categories/{id}` | Its films, where it is kept and any problem |
| `PUT /api/categories/{id}` | Change `name`, `plex`, `jellyfin`, `home`, or `add` and `drop` films |
| `DELETE /api/categories/{id}` | Delete one you made, and its collections |
| `GET`, `PUT`, `DELETE /api/categories/{id}/cover` | Its poster; `PUT` takes a picture as the body |
| `POST /api/categories/sync` | Update all of them now |
