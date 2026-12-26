# Collection posters

Open a movie collection in FansCut and select **Design poster**. Pick a design,
select a numbered panel, then choose the film or a local image for that panel.
Selecting a film already in another panel swaps the two. The crop slider moves
across the longer dimension of the artwork. **Prefer backdrops** tries wide
artwork first and falls back to the poster.

**Download JPEG** exports the current design at 1200 × 1800. Edits last until
you close the editor. The editor does not write to Plex or your media folders.

## Render local artwork in a batch

Use the project's supported Node version, run `npm ci` in `ui`, and install
Playwright Chromium or Google Chrome. You can also set `CHROME_PATH`. From
the repository root run

```sh
node ui/scripts/collection-posters.mjs collections.json output/posters
```

Example `collections.json`

```json
[
  {
    "name": "Night Crossing",
    "style": "ribbon",
    "color": "#006b7b",
    "branded": false,
    "films": [
      { "title": "Night Crossing", "year": 2012, "path": "art/one.jpg", "focus": 0.55 },
      { "title": "The Return", "year": 2019, "path": "art/two.jpg", "focus": 0.35 }
    ]
  }
]
```

Image paths are relative to the manifest. Use JPEG, PNG or WebP files.
Optional `focus` runs from 0 (top or left) to 1 (bottom or right).
The renderer uses film order for the panels and all entries for the count
and year range. List each movie once. Each collection needs a unique name.

| Design | Style ID | Artwork used |
| --- | --- | --- |
| Ribbon | `ribbon` | Two horizontal panels |
| Velocity | `velocity` | Up to three angled panels |
| Steelbook | `vault` | Up to three portrait strips |
| Double bill | `double` | Two full posters |
| Box set | `archive` | Up to nine full posters |
| Premiere | `premiere` | Lead image and up to two circular insets |

Omitting `style` selects Premiere for one film, Ribbon for two, Velocity for
three and Box set for larger collections. Rerunning the command updates
`<name> - poster.jpg` and `index.html` in the destination. Point your existing
poster workflow at the JPEGs. The offline editor in `index.html` embeds the
source images, so keep that file local if the artwork is private.
