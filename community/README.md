# The community service

Where shared cuts live: a list, a page for each cut, and nothing else. It runs on
Cloudflare Workers with a D1 database, both on the free plan. FansCut talks to it at
`community.share_url`. A cut is a few kilobytes of film ids, times and fingerprints; no
video, no pictures and no accounts.

| Call | What it does |
| --- | --- |
| `GET /index.json` | Every shared cut, without its places |
| `GET /cuts/<id>.json` | One cut, as FansCut makes it |
| `GET /<id>` | Its page, for people with a link. With `SITE` set in `wrangler.jsonc`, that is the page on the website |
| `POST /cuts` | Share a cut, or change it: `{"cut": {…}, "made": "joined", "by": "", "note": ""}`, and `"type": "teaser"` for a teaser |
| `DELETE /cuts/<id>` | Take it down |

`POST` and `DELETE` need `Authorization: Bearer <key>`. The FansCut that shares a cut makes
up a key for it. Only the key's hash is kept, and the same key changes the cut or takes it
down.

`cut.js` checks every field and refuses what it doesn't know, links in the text included. It
has to accept what FansCut's own `fanscut/timeline/recipe.py` accepts. Both sides test that
with `tests/fixtures/shared-cut.json`, so add a new field there first.

## Try it on your computer

It needs Node 22.13 or newer, and nothing to install:

```sh
node community/local.mjs --port 6470
```

Set `community.share_url: http://127.0.0.1:6470` in `config.yaml` and restart FansCut.
`node --test community/worker.test.mjs` runs the tests.

## Put it online

It has been online since 2026-12-27. After a change to the service, from this folder:

```sh
npx wrangler@4.172.1 deploy
```

To set it up from nothing, signed in to the Cloudflare account that has fanscut.com:

1. `npx wrangler@4.172.1 login`
2. `npx wrangler@4.172.1 d1 create fanscut-community`, then put the id it prints in
   `wrangler.jsonc`.
3. `npx wrangler@4.172.1 d1 execute fanscut-community --remote --file schema.sql`
4. `npx wrangler@4.172.1 deploy`, which also makes `community.fanscut.com`.
5. `npx wrangler@4.172.1 secret put ADMIN_KEY`, with a random key of 32 to 128 letters and
   digits. Shorter ones are refused.

The newest Wrangler needs Node 22.19. The version here runs on Node 22.13 too.

FansCut asks people to share only while the service answers, so nobody sees the question
before this is done.

## Taking a cut down

With the admin key, for any cut:

```sh
curl -X DELETE -H "Authorization: Bearer $ADMIN_KEY" https://community.fanscut.com/cuts/<id>
```

## Looking first

New cuts show up at once. To see them first, set `REVIEW` to `"on"` in `wrangler.jsonc` and
deploy. New and changed cuts then wait, and the person who shared one is told so. List what
waits, and let one in:

```sh
npx wrangler@4.172.1 d1 execute fanscut-community --remote --command "SELECT id, entry FROM cuts WHERE live = 0"
npx wrangler@4.172.1 d1 execute fanscut-community --remote --command "UPDATE cuts SET live = 1 WHERE id = 'the-id'"
```

One address can send 20 cuts a day. For that count the service keeps a hash of the address,
made with the day and the admin key, until the next day.
