// The FansCut community: a small service that keeps shared cuts. A Cloudflare Worker with a
// D1 database (README.md says how to put it online, local.mjs runs it on this computer).
//
//   GET    /index.json       every shared cut: {schema: 1, cuts: [entry]}
//   GET    /cuts/<id>.json   one cut file
//   GET    /<id>             a page about it, for people. The website's, when SITE says where that is
//   POST   /cuts             share one, or change it: {cut, made, by, note, type}
//   DELETE /cuts/<id>        take it down
//
// There are no accounts. The FansCut that shares a cut makes up a key and sends it along
// ("Authorization: Bearer <key>"); only its hash is kept. The same key changes the cut or
// takes it down. The secret ADMIN_KEY takes any cut down.
import { Refused, read } from './cut.js';
import { cutPage, homePage, missingPage } from './page.js';

const MAX_BODY = 1_000_000;
const MAX_CUTS = 2000;
const A_DAY = 20; // cuts one address may send in a day
const ID = /^[a-z0-9][a-z0-9-]{0,79}$/;

const HEADERS = {
  'X-Content-Type-Options': 'nosniff',
  'Referrer-Policy': 'no-referrer',
  'Content-Security-Policy': "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
};
const send = (body, type, status = 200, age = 0) => new Response(body, {
  status, headers: { ...HEADERS, 'Content-Type': `${type}; charset=utf-8`, 'Cache-Control': age ? `public, max-age=${age}` : 'no-store' },
});
const json = (doc, status = 200) => send(JSON.stringify(doc), 'application/json', status);
const page = (body, status = 200) => send(body, 'text/html', status, status === 200 ? 60 : 0);
const fail = (status, detail) => json({ detail }, status);

async function hash(s) {
  const bytes = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(s));
  return [...new Uint8Array(bytes)].map((b) => b.toString(16).padStart(2, '0')).join('');
}

const keyOf = (request) => /^Bearer ([A-Za-z0-9_-]{32,128})$/.exec(request.headers.get('Authorization') || '')?.[1] || '';

export function slug(name) {
  const s = name.normalize('NFKD').replace(/[\u0300-\u036f'’]/g, '').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 60).replace(/-+$/, '');
  return s && s !== 'cuts' ? s : 'cut';
}

// Read at most MAX_BODY bytes: a wrong Content-Length must not matter.
async function bodyOf(request) {
  const reader = request.body?.getReader();
  const parts = [];
  let size = 0;
  for (;;) {
    const { done, value } = reader ? await reader.read() : { done: true };
    if (done) break;
    size += value.length;
    if (size > MAX_BODY) { await reader.cancel(); return null; }
    parts.push(value);
  }
  return new TextDecoder().decode(await new Blob(parts).arrayBuffer());
}

// Counts what an address sends. False = too much for today.
async function within(env, request) {
  const day = new Date().toISOString().slice(0, 10);
  const who = (await hash(`${day} ${env.ADMIN_KEY || ''} ${request.headers.get('CF-Connecting-IP') || ''}`)).slice(0, 24);
  await env.DB.prepare('DELETE FROM sent WHERE day < ?').bind(day).run();
  const row = await env.DB.prepare('INSERT INTO sent (day, who, n) VALUES (?, ?, 1) ON CONFLICT (day, who) DO UPDATE SET n = n + 1 RETURNING n').bind(day, who).first();
  return row.n <= A_DAY;
}

async function share(request, env, origin) {
  const key = keyOf(request);
  if (!key) return fail(401, 'send a key of 32 characters or more');
  if (!await within(env, request)) return fail(429, 'that is a lot of cuts for one day. Try again tomorrow');
  const sent = await bodyOf(request);
  if (sent === null) return fail(413, 'this cut is over 1 MB');
  let found;
  try { found = read(JSON.parse(sent)); } catch (e) {
    if (e instanceof Refused) return fail(422, e.message);
    if (e instanceof SyntaxError) return fail(400, 'not JSON');
    throw e;
  }
  const { cut, entry } = found;
  const mine = await hash(key);
  const live = env.REVIEW === 'on' ? 0 : 1;
  const now = new Date().toISOString();
  const had = await env.DB.prepare('SELECT id FROM cuts WHERE key = ?').bind(mine).first();
  const base = slug(entry.name);
  for (let n = 1; n <= 200; n += 1) {
    const id = had?.id || (n === 1 ? base : `${base}-${n}`);
    const listed = { id, ...entry, at: now.slice(0, 10) };
    const row = [JSON.stringify(listed), JSON.stringify(cut), live, now, id, mine];
    const { results } = await env.DB.prepare(had
      ? 'UPDATE cuts SET entry = ?, cut = ?, live = ?, updated_at = ? WHERE id = ? AND key = ? RETURNING id'
      : 'INSERT INTO cuts (entry, cut, live, updated_at, id, key) VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT DO NOTHING RETURNING id')
      .bind(...row).all();
    if (results.length) return json({ ...listed, live: Boolean(live), url: `${origin}/${id}` }, had ? 200 : 201);
    if (had) break; // taken down meanwhile
  }
  return fail(409, 'could not find a free name for it. Give it another one');
}

async function takeDown(request, env, id) {
  const key = keyOf(request);
  if (!key) return fail(401, 'send the key it was shared with');
  const all = env.ADMIN_KEY && await hash(key) === await hash(env.ADMIN_KEY);
  const row = await env.DB.prepare('SELECT key FROM cuts WHERE id = ?').bind(id).first();
  if (!row) return fail(404, 'no such cut');
  if (!all && row.key !== await hash(key)) return fail(403, 'someone else shared this one');
  await env.DB.prepare('DELETE FROM cuts WHERE id = ?').bind(id).run();
  return json({ ok: true });
}

async function answer(request, env) {
  const { pathname, origin } = new URL(request.url);
  const [, cut, ext] = /^\/cuts\/([^/.]+)(\.json)?$/.exec(pathname) || [];
  if (request.method === 'POST' && pathname === '/cuts') return share(request, env, origin);
  if (request.method === 'DELETE' && cut && !ext) return ID.test(cut) ? takeDown(request, env, cut) : fail(404, 'no such cut');
  if (request.method !== 'GET' && request.method !== 'HEAD') return fail(405, 'not something this address does');
  if (pathname === '/index.json') {
    const { results } = await env.DB.prepare('SELECT entry FROM cuts WHERE live = 1 ORDER BY updated_at DESC LIMIT ?').bind(MAX_CUTS).all();
    return send(`{"schema":1,"cuts":[${results.map((r) => r.entry).join(',')}]}`, 'application/json', 200, 60);
  }
  const read1 = (id, what) => (ID.test(id) ? env.DB.prepare(`SELECT ${what} AS x FROM cuts WHERE id = ? AND live = 1`).bind(id).first() : null);
  if (cut && ext) {
    const row = await read1(cut, 'cut');
    return row ? send(row.x, 'application/json', 200, 60) : fail(404, 'no such cut');
  }
  if (env.SITE && (pathname === '/' || ID.test(pathname.slice(1)))) return Response.redirect(`${env.SITE}${pathname}${pathname === '/' ? '' : '/'}`, 302);
  if (pathname === '/') return page(homePage((await env.DB.prepare('SELECT count(*) AS n FROM cuts WHERE live = 1').first()).n));
  if (pathname === '/robots.txt') return send('User-agent: *\nAllow: /\n', 'text/plain', 200, 3600);
  const id = pathname.slice(1);
  const row = await read1(id, 'entry');
  return row ? page(cutPage(id, JSON.parse(row.x))) : page(missingPage(), 404);
}

export default {
  async fetch(request, env) {
    try { return await answer(request, env); } catch (e) {
      console.error(e);
      return fail(500, 'something broke here. Try again later');
    }
  },
};
