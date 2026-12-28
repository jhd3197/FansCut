# Discover and community cuts

## Discover

Discover (the home page) lists what your library is one click away from:

- the [ready-made movies](virtual-movies.md#ready-made) you have the films for and
  haven't made yet, each with **Add to Plex**. With two or more, **Add all to Plex** makes
  and adds every one you have all films or episodes of. Those that need no converted copies
  go first, and Virtual movies shows how far they are;
- community timeline cuts dropped into `<data_dir>/recipes`;
- a merged film for any Plex collection you own two or more films of. A series
  whose story runs in another order than its films came out also gets a playlist in
  story order. Every collection's own page has **Play in order**, which makes the
  playlist for the others;
- a canon cut for every matched show with known filler.

Each one is *ready*, *partly ready* or *not available*, with the missing
sources (or a missing audio language) named. Install queues sync + render;
watch orders become a Plex playlist with nothing rendered. Renders get a poster
from your own footage and join a "FansCut" collection in Plex.

## Templates

Built-in templates live in `fanscut/templates/builtins/v1/` as schema-1 JSON
(identity, who it is for, and for a themed supercut the `tag_rules` that pick
scenes). FansCut validates them on load. "New cut from template" (trilogy
merge, watch order, chronological, canon, winter edition) previews what the
cut will contain and an estimated length, then writes `README.md`,
`fanscut.json` and `outline.md` for a new cut repo and can push it to a
private GitHub repo (`community.github_token` or `FANSCUT_GITHUB_TOKEN`).
Winter edition is a supercut of accepted Christmas or snow scenes on the
films you pick. The exported `fanscut.json` is a schema-2 timeline recipe,
the same shape a community cut repo publishes.

## Community cuts

Discover reads the community index (`community.index_url`, an `index.json`
that only links to repos) and rates each cut ready / partly ready / not
available against your library, naming what's missing. The Community cuts
gallery on Discover shows each index entry with its kind, the films or show
it needs, and the repo it comes from. When the index has no cuts yet, the
gallery says so and points you at adding a cut by repo URL or starting from
a template. Cuts install by repo URL at a pinned commit SHA; My cuts checks
for and pulls updates (the `cut_updates` schedule does the check daily). A
cut's poster is downloaded once and used on render. An optional `tag_rules`
object on an index entry (same shape as a built-in supercut template) is
shown on the tile; the recipe in the cut repo remains the source of truth.

Cuts people shared straight from their FansCut are in the same gallery and on
the Community page. See [Sharing with the community](community.md).
