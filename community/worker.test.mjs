// node --test community/worker.test.mjs
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { Refused, read } from './cut.js';
import { database } from './local.mjs';
import worker, { slug } from './worker.js';

const file = (path) => JSON.parse(readFileSync(new URL(path, import.meta.url), 'utf8'));
// Movies that play whole films or episodes one after the other, with prints as long as real ones.
const PRINTS = { a: `a1:${'Vp1K'.repeat(170)}`, v: `v1:${'MGjY'.repeat(86)}` };
const joined = (title, sources, series = {}) => ({
  schema: 2, kind: 'timeline', title, series: { title, ...series }, sources,
  parts: [{ title, segments: Object.entries(sources).map(([src, { duration }], i) => ({
    src, start: i ? 40.5 : 0, end: duration - 60, anchors: { ...(i && { start: PRINTS }), end: PRINTS },
    ...(i && { transition: { type: 'join', style: i % 2 ? 'blend' : 'cut' } }),
  })) }],
});
const many = (n, name, source) => Object.fromEntries(Array.from({ length: n }, (_, i) => [name(i + 1), source(i + 1)]));
const SHOW = joined('Harbor Lights', many(61, (i) => `S01E${String(i).padStart(2, '0')}`, (i) => ({ duration: 1400 + i / 8 })), { year: 2019, tvdb_id: 4242 });
const FILMS = joined('Low Tide', many(8, (i) => `M90${i}`, (i) => ({ duration: 8200 + i, kind: 'movie', tmdb: 900 + i })));
const FULL = file('../tests/fixtures/shared-cut.json'); // tests/test_shares.py reads it too
// Those have no film titles in them. One that somebody shares has the ones from their library.
const TIDES = structuredClone(FILMS);
TIDES.title = 'All the Tides';
Object.values(TIDES.sources).forEach((s, i) => { s.note = `Tide Pool ${i + 1}`; });
const KEY = 'k'.repeat(40);
const OTHER = 'o'.repeat(40);

function service(vars = {}) {
  const env = { DB: database(), ...vars };
  const ask = async (method, path, { key, body, ip = '10.0.0.1' } = {}) => {
    const headers = { 'CF-Connecting-IP': ip, ...(key && { Authorization: `Bearer ${key}` }) };
    const r = await worker.fetch(new Request(`https://community.test${path}`, { method, headers, body: body && (typeof body === 'string' ? body : JSON.stringify(body)) }), env);
    const words = await r.text();
    let doc = null;
    try { doc = JSON.parse(words); } catch { /* a page */ }
    return { status: r.status, doc, words, headers: r.headers };
  };
  const share = (over = {}, opts = {}) => ask('POST', '/cuts', { key: KEY, body: { cut: TIDES, made: 'joined', by: 'Mina', note: 'All eight.', ...over }, ...opts });
  return { ask, share, env };
}

test('real cut files come out as they went in', () => {
  for (const cut of [SHOW, FILMS]) assert.deepEqual(read({ cut, made: 'joined' }).cut, cut);
  assert.deepEqual(read({ cut: FULL, made: 'scenes' }).cut, FULL);
});

test('a title stands in the corner, at the end or as a caption', () => {
  const says = (place) => { const c = structuredClone(FULL); c.parts[0].segments[0].title = { text: 'Meanwhile', duration: 1, ...(place && { place }) }; return read({ cut: c, made: 'scenes' }).cut.parts[0].segments[0].title.place; };
  for (const place of [undefined, 'end', 'caption']) assert.equal(says(place), place);
  assert.throws(() => says('top'));
});

test('the list says what a cut needs', () => {
  const { entry } = read({ cut: TIDES, made: 'joined', by: ' Mina ', note: '' });
  assert.equal(entry.by, 'Mina');
  assert.equal(entry.count, 8);
  assert.equal(entry.sources.length, 8);
  assert.deepEqual(entry.sources[0], { tmdb: 901, title: 'Tide Pool 1' });
  assert.deepEqual(read({ cut: SHOW, made: 'joined' }).entry.sources, [{ title: 'Harbor Lights', year: 2019, tvdb: 4242, episodes: 61 }]);
  assert.deepEqual(read({ cut: FULL, made: 'scenes' }).entry.sources, [
    { title: 'Harbor Lights', year: 2019, tvdb: 4242, episodes: 2 },
    { tmdb: 603, title: 'Harbor Lights: The Film', edition: 'Extended' },
    { tmdb: 555, title: 'Tide Pool', optional: true },
  ]);
});

test('anything else is refused', () => {
  const change = (fn) => { const cut = structuredClone(TIDES); fn(cut); return cut; };
  const bad = {
    'a field nobody knows': change((c) => { c.video = 'AAAA'; }),
    'data hidden in a scene': change((c) => { c.parts[0].segments[0].data = 'AAAA'; }),
    'a poster link': change((c) => { c.poster = 'https://example.org/x.jpg'; }),
    'a link in the name': change((c) => { c.title = 'Watch at www.example.org'; }),
    'a link in a film name': change((c) => { c.sources.M901.note = 'http://example.org'; }),
    'a long name': change((c) => { c.title = 'x'.repeat(81); }),
    'a hidden character': change((c) => { c.title = 'Tide\u202ePool'; }),
    'a source that is not there': change((c) => { c.parts[0].segments[0].src = 'M1'; }),
    'a film twice': change((c) => { c.parts[0].segments[1].src = c.parts[0].segments[0].src; }),
    'time backwards': change((c) => { c.parts[0].segments[0].end = 0; }),
    'a number as text': change((c) => { c.parts[0].segments[0].end = '90'; }),
    'a fingerprint that is too long': change((c) => { c.parts[0].segments[0].anchors = { end: { a: `a1:${'A'.repeat(900)}` } }; }),
    'no scenes': change((c) => { c.parts[0].segments = []; }),
    nothing: null,
  };
  for (const [name, cut] of Object.entries(bad)) assert.throws(() => read({ cut, made: 'joined' }), Refused, name);
  assert.throws(() => read({ cut: TIDES, made: 'joined', note: 'more at example.com' }), /link/);
  assert.throws(() => read({ cut: TIDES, made: 'stolen' }), /one of/);
  assert.throws(() => read({ cut: TIDES, made: 'joined', email: 'x' }), /unknown field/);
});

test('a teaser says so, in the list and on its page', async () => {
  const { ask, share } = service();
  const made = await share({ cut: FULL, made: 'scenes', type: 'teaser' });
  assert.deepEqual([made.status, made.doc.type], [201, 'teaser']);
  assert.equal((await ask('GET', '/index.json')).doc.cuts[0].type, 'teaser');
  assert.match((await ask('GET', `/${made.doc.id}`)).words, /Teaser, 4 scenes/);
  const again = await share({ cut: FULL, made: 'scenes' }); // no teaser any more
  assert.ok(!('type' in again.doc));
  assert.throws(() => read({ cut: FULL, made: 'scenes', type: 'advert' }), /one of/);
  assert.throws(() => read({ cut: TIDES, made: 'joined', type: 'teaser' }), /not a teaser/);
});

test('names of films with a dot in them are fine', () => {
  for (const name of ['Monsters, Inc.', 'E.T. the Extra-Terrestrial', 'S.W.A.T.', 'Mr. & Mrs. Smith', 'Rocky, 1 to 6...']) {
    assert.equal(read({ cut: { ...TIDES, title: name }, made: 'joined' }).entry.name, name);
  }
});

test('share, see it, change it, take it down', async () => {
  const { ask, share } = service();
  const made = await share();
  assert.equal(made.status, 201);
  assert.equal(made.doc.url, 'https://community.test/all-the-tides');
  assert.equal(made.doc.live, true);
  assert.ok(!made.words.includes(KEY));

  const list = (await ask('GET', '/index.json')).doc;
  assert.equal(list.schema, 1);
  assert.deepEqual(list.cuts.map((c) => [c.id, c.by, c.note]), [['all-the-tides', 'Mina', 'All eight.']]);
  assert.deepEqual((await ask('GET', '/cuts/all-the-tides.json')).doc, TIDES);

  const again = await share({ note: 'Better now.', cut: { ...TIDES, title: 'A better name' } }); // the address stays
  assert.deepEqual([again.status, again.doc.id, again.doc.name], [200, 'all-the-tides', 'A better name']);
  assert.equal((await ask('GET', '/index.json')).doc.cuts.length, 1);

  assert.equal((await ask('DELETE', '/cuts/all-the-tides')).status, 401);
  assert.equal((await ask('DELETE', '/cuts/all-the-tides', { key: OTHER })).status, 403);
  assert.equal((await ask('DELETE', '/cuts/all-the-tides', { key: KEY })).status, 200);
  assert.equal((await ask('DELETE', '/cuts/all-the-tides', { key: KEY })).status, 404);
  assert.deepEqual((await ask('GET', '/index.json')).doc.cuts, []);
  assert.equal((await ask('GET', '/cuts/all-the-tides.json')).status, 404);
});

test('two people can share a cut of the same name', async () => {
  const { share } = service();
  await share();
  assert.equal((await share({}, { key: OTHER })).doc.id, 'all-the-tides-2');
});

test('its page shows what was written, and runs none of it', async () => {
  const { ask, share } = service();
  await share({ cut: { ...TIDES, title: '<script>alert(1)</script>' }, note: '"><img src=x onerror=alert(1)>', by: "<b>O'Neil</b>" });
  const [{ id }] = (await ask('GET', '/index.json')).doc.cuts;
  const r = await ask('GET', `/${id}`);
  assert.equal(r.status, 200);
  assert.match(r.headers.get('Content-Security-Policy'), /default-src 'none'/);
  assert.ok(!/<script|<img|<b>/i.test(r.words));
  assert.match(r.words, /8 films in one, 18 h/);
  assert.match(r.words, /127\.0\.0\.1:6464\/community\//);
  assert.equal((await ask('GET', '/nobody')).status, 404);
  assert.equal((await ask('GET', "/'; DROP TABLE cuts")).status, 404);
  assert.match((await ask('GET', '/')).words, /1 cut shared/);
});

test('with a website, links to a cut go there', async () => {
  const { ask, share } = service({ SITE: 'https://fanscut.com/community' });
  await share();
  for (const [from, to] of [['/', '/'], ['/all-the-tides', '/all-the-tides/']]) {
    const r = await ask('GET', from);
    assert.equal(r.status, 302);
    assert.equal(r.headers.get('Location'), `https://fanscut.com/community${to}`);
  }
  assert.equal((await ask('GET', '/index.json')).doc.cuts.length, 1);
  assert.equal((await ask('GET', '/cuts/all-the-tides.json')).status, 200);
  assert.equal((await ask('GET', '//evil.example')).status, 404);
  assert.match((await ask('GET', '/robots.txt')).words, /Allow/);
});

test('floods and odd requests are refused', async () => {
  const { ask, share } = service();
  assert.equal((await share({}, { key: 'short' })).status, 401);
  assert.equal((await ask('POST', '/cuts', { key: KEY, body: 'not json' })).status, 400);
  assert.equal((await ask('POST', '/cuts', { key: KEY, body: 'x'.repeat(1_000_001) })).status, 413);
  assert.equal((await share({ cut: {} })).status, 422);
  assert.equal((await ask('PUT', '/cuts/x')).status, 405);
  for (let i = 0; i < 17; i += 1) await share();
  assert.equal((await share()).status, 429);
  assert.equal((await share({}, { ip: '10.0.0.2' })).status, 200);
});

test('with REVIEW on, a cut waits, and changing one waits again', async () => {
  const { ask, share, env } = service({ REVIEW: 'on' });
  assert.equal((await share()).doc.live, false);
  assert.deepEqual((await ask('GET', '/index.json')).doc.cuts, []);
  assert.equal((await ask('GET', '/all-the-tides')).status, 404);
  await env.DB.prepare("UPDATE cuts SET live = 1 WHERE id = 'all-the-tides'").bind().run();
  assert.equal((await ask('GET', '/index.json')).doc.cuts.length, 1);
  await share({ note: 'Something else.' });
  assert.deepEqual((await ask('GET', '/index.json')).doc.cuts, []);
});

test('ADMIN_KEY takes any cut down', async () => {
  const { ask, share } = service({ ADMIN_KEY: 'a'.repeat(40) });
  await share();
  assert.equal((await ask('DELETE', '/cuts/all-the-tides', { key: 'a'.repeat(40) })).status, 200);
});

test('addresses', () => {
  assert.equal(slug('Amélie & Friends: Part 2!'), 'amelie-friends-part-2');
  assert.equal(slug("The Sorcerer's Stone"), 'the-sorcerers-stone');
  assert.equal(slug('千と千尋'), 'cut');
  assert.equal(slug('Cuts'), 'cut');
});
