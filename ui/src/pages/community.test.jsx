import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { MemoryRouter, Route, Routes } from 'react-router';
import { resetStore } from '../lib/store.js';
import { Community, CommunityCut, ShareAsk, SharePage } from './Community.jsx';

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const cut = (over = {}) => ({
  id: 'tides', made: 'joined', name: 'All the Tides', by: 'Ana', note: 'No break in between', count: 2, seconds: 14400, at: '2026-12-26',
  sources: [{ title: 'Tide Pool', tmdb: 901, have: 1, key: 'm1' }, { title: 'Tide Pool Two', tmdb: 902, have: 1, key: 'm2' }],
  art: ['m1', 'm2'], needs: '', status: 'ready', mine: false, here: null, url: 'https://community.test/tides', ...over,
});
const lacking = cut({ id: 'reef', name: 'Reef', status: 'missing', needs: 'You don’t have Reef', sources: [{ title: 'Reef', tmdb: 5, have: 0, key: '' }], art: [] });
const mine = (over = {}) => ({
  up: true, on: true, kind: 'virtual', id: 'v1', title: 'All the Tides', name: 'All the Tides', note: '', by: 'Ana', wrong: '', episodes: false, shared: null, job: null,
  rows: [{ title: 'Tide Pool', scenes: null, start: null, end: 5400 }, { title: 'Tide Pool Two', scenes: null, start: null, end: null }], ...over,
});
const ask = { kind: 'virtual', id: 'v1', title: 'All the Tides', count: 2, noun: 'film', plays: true };

let answers; let sent; let box; let root;

beforeEach(() => {
  resetStore();
  sent = [];
  answers = {
    '/api/community': { up: true, on: true, cuts: [cut(), lacking], asks: [ask] },
    '/api/community/tides': cut(), '/api/community/reef': lacking,
    '/api/catalogue': { cuts: [] }, '/api/cuts': { cuts: [] }, '/api/virtual/plex': { ready: true },
  };
  vi.stubGlobal('fetch', vi.fn(async (url, init = {}) => {
    const path = String(url);
    const method = init.method || 'GET';
    if (method !== 'GET') sent.push([method, path, init.body ? JSON.parse(init.body) : undefined]);
    const found = answers[method === 'GET' ? path : `${method} ${path}`] ?? (method === 'GET' ? undefined : { ok: true });
    return new Response(JSON.stringify(found ?? { detail: 'not here' }), { status: found ? 200 : 404, headers: { 'Content-Type': 'application/json' } });
  }));
  box = document.createElement('div');
  document.body.append(box);
});

afterEach(async () => {
  await act(async () => root?.unmount());
  box.remove();
  vi.unstubAllGlobals();
});

const settle = () => act(async () => { for (let i = 0; i < 8; i += 1) await new Promise((r) => { setTimeout(r, 0); }); });
async function open(at, extra = null) {
  root = createRoot(box);
  await act(async () => root.render(
    <MemoryRouter initialEntries={[at]}>
      {extra}
      <Routes>
        <Route path="/community" element={<Community />} />
        <Route path="/community/:id" element={<CommunityCut />} />
        <Route path="/virtual/:id/share" element={<SharePage kind="virtual" />} />
        <Route path="/cuts/:id/share" element={<SharePage kind="timeline" />} />
        <Route path="/virtual/:id" element={<p>the movie page</p>} />
        <Route path="*" element={null} />
      </Routes>
    </MemoryRouter>,
  ));
  await settle();
}
const button = (text) => [...box.querySelectorAll('button, a')].find((b) => b.textContent === text);
const press = async (text) => { await act(async () => button(text).click()); await settle(); };

describe('the question', () => {
  it('asks about a finished cut and leads to its share page', async () => {
    await open('/', <ShareAsk />);
    expect(box.textContent).toContain('All the Tides plays in Plex. Want to share it with the community?');
    expect(button('Share it').getAttribute('href')).toBe('/virtual/v1/share');
  });

  it('goes away with Not now', async () => {
    await open('/', <ShareAsk />);
    answers['/api/community'] = { ...answers['/api/community'], asks: [] };
    await press('Not now');
    expect(sent).toEqual([['POST', '/api/community/mine/virtual/v1/later', undefined]]);
    expect(box.textContent).toBe('');
  });

  it('is only about the cut whose page it is on', async () => {
    await open('/', <ShareAsk only={{ kind: 'virtual', id: 'other' }} />);
    expect(box.textContent).toBe('');
  });
});

describe('the community page', () => {
  it('puts what the library has first and says what the rest needs', async () => {
    await open('/community');
    const [ready, rest] = box.querySelectorAll('section');
    expect(ready.textContent).toContain('All the Tides');
    expect(ready.textContent).toContain('4 h');
    expect(rest.textContent).toContain('Films missing');
    expect(rest.textContent).toContain('Reef');
  });

  it('adds a cut to Plex in one press and opens it', async () => {
    answers['POST /api/community/tides/add'] = { kind: 'virtual', id: 'v9', missing: [] };
    await open('/community');
    await press('Add to Plex');
    expect(sent.map((s) => s.slice(0, 2))).toEqual([['POST', '/api/community/tides/add'], ['POST', '/api/virtual/v9/plex']]);
    expect(box.textContent).toBe('the movie page');
  });

  it('only adds it when Plex is not set up', async () => {
    answers['/api/virtual/plex'] = { ready: false };
    answers['POST /api/community/tides/add'] = { kind: 'virtual', id: 'v9', missing: [] };
    await open('/community');
    await press('Add');
    expect(sent).toHaveLength(1);
  });

  it('puts whole cuts before teasers, what is new before what you have, and shows the stars', async () => {
    const teaser = { made: 'scenes', teaser: true, count: 36, seconds: 122 };
    const have = { kind: 'timeline', id: 't1' };
    answers['/api/community'] = { up: true, on: true, asks: [], cuts: [
      cut({ id: 'one', name: 'Low Water', ...teaser, mine: true, here: have }), cut({ id: 'two', name: 'High Water', ...teaser }),
      cut({ here: have }),
    ] };
    answers['/api/catalogue'] = { cuts: [{ id: 'repo:me/shore', name: 'Shore', source: 'me/shore', tagline: '', sources: [], status: 'ready', needs: '', installed: null, stars: 3 }] };
    await open('/community');
    const [cuts, teasers] = box.querySelectorAll('section');
    expect([...cuts.querySelectorAll('.comm-name')].map((x) => x.textContent)).toEqual(['Shore', 'All the Tides']);
    expect(cuts.textContent).toContain('3 stars');
    expect([...teasers.querySelectorAll('.comm-name')].map((x) => x.textContent)).toEqual(['High Water', 'Low Water']);
    expect([...teasers.querySelectorAll('.btn')].map((x) => x.getAttribute('aria-label'))).toEqual(['Add: High Water']);
  });

  it('puts whole cuts first for somebody without the films, with what they lack', async () => {
    answers['/api/community'] = { up: true, on: true, asks: [], cuts: [{ ...lacking, id: 'spray', name: 'Spray', made: 'scenes', teaser: true, count: 36, seconds: 122 }, lacking] };
    answers['/api/catalogue'] = { cuts: [{ id: 'repo:me/shore', name: 'Shore', source: 'me/shore', tagline: 'One long day', sources: [], status: 'missing', needs: 'You have none of its 3 films', installed: null, stars: 3 }] };
    await open('/community');
    const [only, ...more] = box.querySelectorAll('section');
    expect(more).toEqual([]);
    expect([...only.querySelectorAll('.comm-name, .comm-rows b')].map((x) => x.textContent)).toEqual(['Reef', 'Shore', 'Spray']);
    expect(only.querySelectorAll('.comm-card')[1].textContent).toContain('You have none of its 3 films');
    expect([...only.querySelectorAll('.btn')].map((x) => [x.textContent, x.getAttribute('href')])).toEqual([
      ['Look', '/community/reef'], ['Look', '/discover/repo%3Ame%2Fshore'], ['Look', '/community/spray']]);
  });

  it('says which ones are teasers', async () => {
    const teaser = { made: 'scenes', teaser: true, count: 36, seconds: 122 };
    answers['/api/community'] = { up: true, on: true, asks: [], cuts: [cut(teaser), { ...lacking, ...teaser }] };
    answers['/api/community/tides'] = cut(teaser);
    await open('/community');
    const [ready, rest] = box.querySelectorAll('section');
    expect(ready.textContent).toContain('Teasers');
    expect(ready.textContent).toContain('2 m, Ana');
    expect(rest.textContent).toContain('ReefTeaser');
    await act(async () => root.unmount());
    await open('/community/tides');
    expect(box.textContent).toContain('Teaser, 36 scenes · 2 m · by Ana');
  });

  it('says so when nobody shared yet, or nobody answers', async () => {
    answers['/api/community'] = { up: true, on: true, cuts: [], asks: [] };
    await open('/community');
    expect(box.textContent).toContain('Nobody has shared a cut yet');
    await act(async () => root.unmount());
    resetStore();
    answers['/api/community'] = { up: false, on: true, cuts: [], asks: [] };
    await open('/community');
    expect(box.textContent).toContain('can’t be reached');
    expect(box.textContent).not.toContain('Nobody has shared');
  });
});

describe('one shared cut', () => {
  it('lists what it is made from', async () => {
    await open('/community/reef');
    expect(box.querySelector('h1').textContent).toBe('Reef');
    expect(box.textContent).toContain('Not in your library');
    expect(button('Add to Plex')).toBeUndefined();
  });

  it('opens the one that is here already, and is taken down only by who shared it', async () => {
    await open('/community/tides');
    expect(button('Take it down')).toBeUndefined();
    await act(async () => root.unmount());
    resetStore();
    answers['/api/community/tides'] = cut({ mine: true, here: { kind: 'virtual', id: 'v1', title: 'x' } });
    await open('/community/tides');
    expect(button('Open').getAttribute('href')).toBe('/virtual/v1');
    expect(button('Take it down')).toBeTruthy();
  });
});

describe('sharing one', () => {
  it('shows what leaves and what stays, then sends the words', async () => {
    answers['/api/community/mine/virtual/v1'] = mine();
    await open('/virtual/v1/share');
    expect(box.textContent).toContain('stops at 1:30:00');
    expect(box.textContent).toContain('plays in full');
    expect(box.textContent).toContain('your Plex account');
    answers['/api/community/mine/virtual/v1'] = mine({ job: { status: 'running', progress: 0.4, message: 'Reading Tide Pool' } });
    await press('Share with the community');
    expect(sent[0]).toEqual(['POST', '/api/community/mine/virtual/v1', { name: 'All the Tides', note: '', by: 'Ana' }]);
    expect(box.querySelector('[role=progressbar]').getAttribute('aria-valuenow')).toBe('40');
  });

  it('lets a scene cut be a teaser, ticked when it says so itself', async () => {
    answers['/api/community/mine/timeline/t1'] = mine({ kind: 'timeline', id: 't1', teaser: true });
    await open('/cuts/t1/share');
    const tick = box.querySelector('input[type=checkbox]');
    expect(tick.checked).toBe(true);
    await act(async () => tick.click());
    await press('Share with the community');
    expect(sent[0][2]).toEqual({ name: 'All the Tides', note: '', by: 'Ana', teaser: false });
  });

  it('gives the link once it is shared, and takes it down on a second press', async () => {
    answers['/api/community/mine/virtual/v1'] = mine({ shared: { id: 'tides', url: 'https://community.test/tides', size: 8000, live: true, changed: false } });
    await open('/virtual/v1/share');
    expect(box.querySelector('h2').textContent).toBe('All the Tides is shared');
    expect(box.querySelector('input').value).toBe('https://community.test/tides');
    await press('Take it down');
    expect(sent).toEqual([]);
    await press('Take it down?');
    expect(sent[0].slice(0, 2)).toEqual(['DELETE', '/api/community/tides']);
  });

  it('offers the changes, or says it waits', async () => {
    answers['/api/community/mine/virtual/v1'] = mine({ shared: { id: 'tides', url: 'u', size: 8000, live: true, changed: true } });
    await open('/virtual/v1/share');
    await press('Share the changes');
    expect(box.querySelector('form')).toBeTruthy();
    await press('Cancel');
    expect(box.querySelector('form')).toBeNull();
    await act(async () => root.unmount());
    resetStore();
    answers['/api/community/mine/virtual/v1'] = mine({ shared: { id: 'tides', url: 'u', size: 8000, live: false, changed: false } });
    await open('/virtual/v1/share');
    expect(box.querySelector('h2').textContent).toBe('All the Tides was sent');
    expect(box.querySelector('input')).toBeNull();
  });

  it('says why a cut can’t be shared, or what went wrong', async () => {
    answers['/api/community/mine/timeline/t1'] = mine({ kind: 'timeline', id: 't1', wrong: 'It has no scene yet' });
    await open('/cuts/t1/share');
    expect(box.textContent).toContain('It has no scene yet');
    expect(box.querySelector('form')).toBeNull();
    await act(async () => root.unmount());
    resetStore();
    answers['/api/community/mine/virtual/v1'] = mine({ job: { status: 'failed', progress: 0, message: 'The community can’t be reached' } });
    await open('/virtual/v1/share');
    expect(box.querySelector('[role=alert]').textContent).toContain('can’t be reached');
    expect(box.querySelector('form')).toBeTruthy();
  });
});
