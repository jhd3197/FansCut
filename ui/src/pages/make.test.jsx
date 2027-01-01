import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { MemoryRouter } from 'react-router';
import { resetStore } from '../lib/store.js';
import { onRise } from '../lib/crowd.js';
import { subscribeToasts } from '../lib/toast.js';
import { joinable } from './JoinShelf.jsx';
import { Make } from './Make.jsx';
import { joinedName } from './PickFilms.jsx';
import { allSettings } from './settings/model.js';

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const film = (src, title, have = true) => ({ src, title, edition: 'Extended', have, optional: false, unsure: false, art: '', length: 6000, kept: 3000, bands: [[0, 500, 0]] });
const look = { title: 'Tide Pool, shorter', tagline: 'Two films as one', by: 'me', parts: 1, runtime: 6000, installed: null, repo: 'https://github.com/me/tide', updated: '2026-12-28T10:00:00', seconds: { copy: 60, card: 0, cpu: 1200 },
  films: [film('A', 'Tide Pool'), film('B', 'Tide Pool Two')] };
const playable = { made: false, rough: false, total: 6000, scenes: [{ src: 'A', at: 0, dur: 6000, have: true }], pieces: [{ src: 'A', start: 0, end: 6, at: 0 }] };
let box; let root; let answers; let posted; let risen; let off;

beforeEach(() => {
  resetStore();
  posted = []; risen = []; off = onRise((m) => risen.push(m));
  answers = { '/api/cuts/look': [200, look], '/api/jobs': [200, { jobs: [] }], '/api/cuts/preview': [200, playable], '/api/settings': [200, { library: { plex: { url: '' } } }], '/api/catalogue': [200, { cuts: [] }] };
  vi.stubGlobal('fetch', vi.fn(async (url, init) => {
    const path = String(url).split('?')[0];
    if (init?.method === 'POST') posted.push([path, JSON.parse(init.body || '{}')]);
    const [status, body] = answers[path] || [200, {}];
    return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
  }));
  box = document.createElement('div');
  document.body.append(box);
});
afterEach(async () => { await act(async () => root?.unmount()); box.remove(); off(); vi.unstubAllGlobals(); });

const settle = () => act(async () => { for (let i = 0; i < 12; i += 1) await new Promise((r) => { setTimeout(r, 0); }); });
async function open(extra) {
  root = createRoot(box);
  await act(async () => root.render(<MemoryRouter><Make url="https://github.com/me/tide" extra={extra} /></MemoryRouter>));
  await settle();
}
const button = (name) => [...box.querySelectorAll('button')].find((b) => b.textContent === name);

it('makes the movie with one press, and the crowd comes up', async () => {
  answers['/api/cuts/make'] = [202, { id: 't1', title: look.title, jobs: [] }];
  answers['/api/cuts/t1/films'] = [200, { ...look, installed: 't1' }];
  await open();
  expect(box.querySelector('h1').textContent).toBe('Tide Pool, shorter');
  await act(async () => button('Make this movie').click());
  await settle();
  expect(posted).toEqual([['/api/cuts/make', { url: 'https://github.com/me/tide', to_plex: false }]]);
  expect(risen).toEqual([{ mood: 'sit' }]);
});

it('says what you get and plays it before it is made', async () => {
  await open();
  expect(box.querySelector('.make-facts').textContent).toContain('1 h 40 min, out of 3 h 20 min');
  expect(box.querySelector('.make-facts').textContent).toContain('Two films, in your library');
  expect(box.querySelector('[aria-label="Cut preview"]')).not.toBeNull();
  expect(box.textContent).toContain('the way the finished movie goes');
  await act(async () => root.unmount());
  resetStore();
  answers['/api/cuts/preview'] = [200, { ...playable, pieces: [], scenes: [{ src: 'A', at: 0, dur: 6000, have: false }] }];
  await open();
  expect(box.querySelector('[aria-label="Cut preview"]')).toBeNull();
  expect(box.textContent).toContain('once one of its films is in your library');
});

it('adds a movie that is there already instead of making it again', async () => {
  answers['/api/cuts/look'] = [200, { ...look, made: 'C:\\out\\Tide' }];
  answers['/api/cuts/make'] = [202, { id: 't1', title: look.title, jobs: [], made: true }];
  answers['/api/cuts/t1/films'] = [200, { ...look, installed: 't1', made: 'C:\\out\\Tide' }];
  answers['/api/cuts/t1/in-plex'] = [200, { built: 1, folder: 'C:\\out\\Tide', added: null, job: null }];
  await open();
  expect(box.textContent).toContain('You have this movie already.');
  expect(button('Make this movie')).toBeUndefined();
  await act(async () => button('Add it to My cuts').click());
  await settle();
  expect(box.textContent).toContain('It’s made.');
  expect(risen).toEqual([]);
});

it('stops the build first, and says it is stopping', async () => {
  const job = (kind, status) => ({ id: kind, kind, status, title: 'Render Tide', progress: 0, payload: { timeline_id: 't1' }, updated_at: '2026-12-28T11:00:00' });
  answers['/api/cuts/look'] = [200, { ...look, installed: 't1' }];
  answers['/api/cuts/t1/films'] = [200, { ...look, installed: 't1' }];
  answers['/api/jobs'] = [200, { jobs: [job('timeline_render', 'queued'), job('timeline_sync', 'running')] }];
  await open();
  expect(box.textContent).toContain('Lining up your films.');
  await act(async () => button('Stop').click());
  await settle();
  expect(posted.map(([path]) => path)).toEqual(['/api/jobs/timeline_render/cancel', '/api/jobs/timeline_sync/cancel']);
  expect(box.textContent).toContain('Stopping');
  expect(button('Stop')).toBeUndefined();
});

const full = { why: 'It needs up to 88 GB on C: while it is made, and 69 GB is free.', fast: { seconds: 3600, bytes: 19e9, card: null } };

it('says that it does not fit before it is pressed, and makes the smaller one', async () => {
  answers['/api/cuts/look'] = [200, { ...look, no_room: full }];
  answers['/api/cuts/make'] = [202, { id: 't1', title: look.title, jobs: [] }];
  answers['/api/cuts/t1/films'] = [200, { ...look, installed: 't1', no_room: full }];
  await open();
  expect(box.textContent).toContain('There isn’t enough free space.');
  expect(box.textContent).toContain(full.why);
  expect(box.textContent).toContain('About 1 h');
  expect(button('Make this movie')).toBeUndefined();
  answers['/api/jobs'] = [200, { jobs: [{ id: 'r', kind: 'timeline_render', status: 'queued', payload: { timeline_id: 't1', quality: 'fast' }, updated_at: '2026-12-28T11:00:00' }] }];
  await act(async () => button('Make it in 1080p').click());
  await settle();
  expect(posted).toEqual([['/api/cuts/make', { url: 'https://github.com/me/tide', to_plex: false, quality: 'fast' }]]);
  expect(box.textContent).toContain('About 1 h 00 min left'); // what the button said, not the time of the best one
});

it('looks again when nothing fits, also after a build that stopped for it', async () => {
  const none = { ...look, installed: 't1', no_room: { ...full, fast: null } };
  answers['/api/cuts/look'] = [200, none];
  answers['/api/cuts/t1/films'] = [200, none];
  answers['/api/jobs'] = [200, { jobs: [{ id: 'r', kind: 'timeline_render', status: 'failed', message: `There is not enough free space. ${full.why}`, payload: { timeline_id: 't1' }, updated_at: '2026-12-28T11:00:00' }] }];
  await open();
  expect(box.textContent).toContain('Free some up, then look again.');
  expect(box.textContent.split(full.why)).toHaveLength(2); // said once
  expect(button('Try again')).toBeUndefined();
  answers['/api/cuts/t1/films'] = [200, { ...none, no_room: null }];
  await act(async () => button('Look again').click());
  await settle();
  expect(button('Try again')).toBeDefined();
});

it('says which film is missing and offers no build', async () => {
  answers['/api/cuts/look'] = [200, { ...look, films: [look.films[0], film('B', 'Tide Pool Two', false)] }];
  await open();
  expect(box.textContent).toContain('One film to go.');
  expect(box.textContent).toContain('needs Tide Pool Two, the Extended one');
  expect(button('Make this movie')).toBeUndefined();
});

const episode = (n, have) => ({ ...film(`S01E0${n}`, `S01E0${n}`, have), edition: '' });

it('speaks of episodes, and names the show they are from', async () => {
  answers['/api/cuts/look'] = [200, { ...look, tagline: '', show: { title: 'Harbor Lights', art: null }, films: [1, 2, 3, 5].map((n) => episode(n, false)) }];
  await open();
  expect(box.textContent).toContain('Made fromFour episodes of Harbor Lights');
  expect(box.textContent).toContain('It needs four episodes.');
  expect(box.textContent).toContain('needs episodes 1 to 3 and 5 of Harbor Lights. Add them');
  expect(box.textContent).toContain('What it takes from each episode');
});

it('saves the sound you choose before it makes the movie', async () => {
  const sound = { now: 'jpn', languages: [{ code: 'jpn', name: 'Japanese' }, { code: 'eng', name: 'English' }] };
  answers['/api/cuts/look'] = [200, { ...look, sound }];
  answers['/api/cuts/make'] = [202, { id: 't1', title: look.title, jobs: [] }];
  answers['/api/cuts/t1/films'] = [200, { ...look, installed: 't1' }];
  await open();
  const select = box.querySelector('.make-sound select');
  expect([select.value, select.textContent]).toEqual(['jpn', 'JapaneseEnglish']);
  await act(async () => { select.value = 'eng'; select.dispatchEvent(new Event('change', { bubbles: true })); });
  await act(async () => button('Make this movie').click());
  await settle();
  const put = fetch.mock.calls.filter(([, init]) => init?.method === 'PUT').map(([url, init]) => [url, JSON.parse(init.body)]);
  expect(put).toEqual([['/api/settings', { render: { language: 'eng' } }]]);
  expect(posted).toHaveLength(1);
});

it('says so when GitHub is not answering, and when there is no cut', async () => {
  answers['/api/cuts/look'] = [502, { detail: 'GitHub is not answering', code: 'client_error' }];
  await open();
  expect(box.textContent).toContain('GitHub isn’t answering.');
  await act(async () => root.unmount());
  resetStore();
  answers['/api/cuts/look'] = [404, { detail: 'not there', code: 'not_found' }];
  await open();
  expect(box.textContent).toContain('There’s no cut at that address.');
});

it('keeps the installed cut within reach when a repo cannot be opened', async () => {
  answers['/api/catalogue'] = [200, { cuts: [{ repo: look.repo, name: 'Tide', installed: 'saved' }] }];
  answers['/api/cuts/look'] = [502, { detail: 'GitHub is not answering', code: 'client_error' }];
  await open();
  expect([...box.querySelectorAll('a')].find((a) => a.textContent === 'Open in My cuts')?.getAttribute('href')).toBe('/cuts/saved');
  expect(posted).toEqual([]);
});

it('names a joined movie after what the films share', () => {
  expect(joinedName(['Tide Pool', 'Tide Pool Two', 'Tide Pool: Three'])).toBe('Tide Pool');
  expect(joinedName(['Back to the Bay', 'Back to the Bay Part II'])).toBe('Back to the Bay');
  expect(joinedName(['The Tide', 'The Bay'])).toBe('The Tide');
  expect(joinedName(['Harbor', 'Lights'])).toBe('Harbor');
});

it('offers only what joins with one press', () => {
  const ready = { id: 'r1', title: 'Tides', art: [], have: 3, count: 4, duration: 600, of: ['One', 'Two'], missing: ['Four'], joined: null, checked: true };
  const out = joinable([ready, { ...ready, id: 'r2', copies: { films: ['One'], size: 9 } }, { ...ready, id: 'r3', joined: { id: 'v' } }], []);
  expect(out.map((x) => x.id)).toEqual(['r:r1']);
  expect(out[0].note).toContain('left out: Four');
});

it('tells the short settings page from all of them', () => {
  const at = (search, hash = '') => allSettings({ search, hash });
  expect([at(''), at('?part=ai'), at('?section=ai'), at('?tab=ai'), at('', '#ai')]).toEqual([false, false, true, true, true]);
});

const extra = (more) => ({ file: 'cuts/first-song.cut.json', title: 'Tide song', tagline: '', type: 'song', runtime: 83, made: '', installed: null, updated: '', films: [{ title: 'Tide Pool', have: true, optional: false }], ...more });

it('shows the maker’s art for an extra, prefers installed art and falls back if either fails', async () => {
  const poster = 'https://example.org/tide.webp';
  answers['/api/cuts/look'] = [200, { ...look, extras: 2 }];
  answers['/api/cuts/extras'] = [200, { extras: [
    extra({ poster }),
    extra({ file: 'cuts/second.cut.json', title: 'Second tide', poster, installed: 's2' }),
  ] }];
  await open();
  const images = [...box.querySelectorAll('.make-extra img')];
  expect(images.map((img) => img.getAttribute('src'))).toEqual([poster, '/api/timelines/s2/poster?w=160']);
  await act(async () => { for (const img of images) img.dispatchEvent(new Event('error')); });
  expect(box.querySelectorAll('.make-extra .pst-drawn')).toHaveLength(2);
});

it('offers what else the repo has, and makes only the one that is pressed', async () => {
  answers['/api/cuts/look'] = [200, { ...look, type: 'movie', extras: 2 }];
  answers['/api/cuts/extras'] = [200, { extras: [extra(), extra({ file: 'cuts/trailer.cut.json', title: 'Tide trailer', type: 'trailer', runtime: 110, films: [{ title: 'Tide Pool Two', have: false, optional: false }] })] }];
  answers['/api/cuts/make'] = [202, { id: 's1', title: 'Tide song', jobs: ['r'] }];
  await open();
  expect(box.textContent).toContain('More from Tide Pool, shorter');
  expect(box.textContent).toContain('Song, 1:23');
  expect(box.textContent).toContain('Needs Tide Pool Two');
  expect(posted).toEqual([]);
  answers['/api/cuts/extras'] = [200, { extras: [extra({ installed: 's1' })] }];
  answers['/api/jobs'] = [200, { jobs: [{ id: 'r', kind: 'timeline_render', status: 'running', payload: { timeline_id: 's1' }, updated_at: '2026-12-28T11:00:00' }] }];
  await act(async () => button('Make it').click());
  await settle();
  expect(posted).toEqual([['/api/cuts/make', { url: 'https://github.com/me/tide', extra: 'cuts/first-song.cut.json', to_plex: true }]]);
  expect(box.textContent).toContain('Making it now');
  expect(button('Make this movie')).toBeDefined(); // the main cut is as it was
});

it('makes all that are left with one press, and says which one did not start', async () => {
  const song = (n, more) => extra({ file: `cuts/n${n}.cut.json`, title: `Tide ${n}`, seconds: 600, ...more });
  const gone = song(4, { films: [{ title: 'Tide Pool Two', have: false, optional: false }] });
  answers['/api/cuts/look'] = [200, { ...look, type: 'movie', extras: 4 }];
  answers['/api/cuts/extras'] = [200, { extras: [song(1), song(2, { installed: 's2', made: 'C:/out/Tide 2' }), song(3), gone] }];
  await open();
  expect(box.textContent).toContain('About 20 minutes');
  answers['/api/cuts/extras'] = [200, { extras: [song(1, { installed: 's1' }), song(3)], failed: [{ title: 'Tide 3', why: 'there is no room' }] }];
  answers['/api/jobs'] = [200, { jobs: [{ id: 'r', kind: 'timeline_render', status: 'queued', payload: { timeline_id: 's1' }, updated_at: '2026-12-28T11:00:00' }] }];
  let said = []; const stop = subscribeToasts((all) => { said = all.map((t) => t.text); });
  await act(async () => button('Make the other 2').click());
  await settle();
  stop();
  expect(posted).toEqual([['/api/cuts/extras', { url: 'https://github.com/me/tide', to_plex: true }]]);
  expect(said).toEqual(['Tide 3 didn’t start: there is no room.']);
  expect(button('Make the other 2')).toBeUndefined(); // one is left, and it has its own button
  expect(button('Make it')).toBeDefined();
});

it('makes short movies with the same press, and each still has its page', async () => {
  const part = (n) => extra({ file: `cuts/part-${n}.cut.json`, title: `Tide ${n}`, type: 'movie', runtime: 900, seconds: 300, own_page: false, poster: n === 2 ? 'https://example.test/two.jpg' : '' });
  answers['/api/cuts/look'] = [200, { ...look, type: 'movie', extras: 2 }];
  answers['/api/cuts/extras'] = [200, { extras: [part(2), part(3)] }];
  await open();
  expect(box.textContent).toContain('Movie, 15 minutes');
  expect(box.textContent).toContain('About 10 minutes');
  expect([...box.querySelectorAll('.make-extra a')].map((a) => a.textContent)).toEqual(['Tide 2', 'Tide 3']);
  const covers = () => [...box.querySelectorAll('.make-extra')].map((e) => e.querySelector('.make-film-art > img')?.getAttribute('src') || 'drawn');
  expect(covers()).toEqual(['https://example.test/two.jpg', 'drawn']);
  await act(async () => box.querySelector('.make-extra img').dispatchEvent(new Event('error')));
  expect(covers()).toEqual(['drawn', 'drawn']);
  expect(button('Make it')).toBeDefined();
  answers['/api/cuts/extras'] = [200, { extras: [part(2), part(3)], failed: [] }];
  await act(async () => button('Make all 2').click());
  await settle();
  expect(posted).toEqual([['/api/cuts/extras', { url: 'https://github.com/me/tide', to_plex: true }]]);
});

it('gives a long movie in the repo a page of its own', async () => {
  const second = 'cuts/tide-two.cut.json';
  const show = { title: 'Harbor Lights', art: null };
  const two = extra({ file: second, title: 'Tide II', type: 'movie', runtime: 64428, seconds: 3200, own_page: true, show, films: [2, 3, 4].map((n) => episode(n, false)) });
  answers['/api/cuts/look'] = [200, { ...look, type: 'movie', extras: 3 }];
  answers['/api/cuts/extras'] = [200, { extras: [two, extra({ seconds: 60 }), extra({ file: 'cuts/n2.cut.json', title: 'Tide 2', seconds: 60 })] }];
  await open();
  expect(box.textContent).toContain('Movie, 17 h 54 min');
  expect(box.textContent).toContain('Needs episodes 2 to 4 of Harbor Lights');
  expect(button('Make all 2')).toBeUndefined();
  expect(button('Make the 2 short ones')).toBeDefined(); // hours of work are not part of it
  const link = [...box.querySelectorAll('.make-extra a')].map((a) => a.getAttribute('href'));
  expect(new Set(link)).toEqual(new Set(['/discover/repo%3Ame%2Ftide?extra=cuts%2Ftide-two.cut.json']));
  await act(async () => root.unmount());
  resetStore();

  answers['/api/catalogue'] = [200, { cuts: [{ repo: look.repo, name: 'Tide', tagline: 'The first one' }] }];
  const seen = { ...look, title: 'Tide II', tagline: '', show, films: [4, 2, 3].map((n) => episode(n, true)), extra_of: { id: null, title: 'Tide' } };
  answers['/api/cuts/look'] = [200, seen];
  answers['/api/cuts/t2/films'] = [200, { ...seen, installed: 't2' }];
  answers['/api/cuts/make'] = [202, { id: 't2', title: 'Tide II', jobs: [] }];
  await open(second);
  expect(fetch.mock.calls.map(([u]) => String(u))).toContain('/api/cuts/look?url=https%3A%2F%2Fgithub.com%2Fme%2Ftide&extra=cuts%2Ftide-two.cut.json');
  expect(box.querySelector('.make-tag').textContent).toBe('It comes with Tide.');
  expect(box.querySelector('.make-facts').textContent).toContain('Made fromThree episodes of Harbor Lights');
  expect(fetch.mock.calls.map(([u]) => String(u))).toContain('/api/cuts/preview?url=https%3A%2F%2Fgithub.com%2Fme%2Ftide&extra=cuts%2Ftide-two.cut.json');
  expect(box.querySelector('.make-tag a').getAttribute('href')).toBe('/discover/repo%3Ame%2Ftide');
  expect([...box.querySelectorAll('.is-episodes .make-film-name')].map((b) => b.textContent)).toEqual(['S01E02', 'S01E03', 'S01E04']);
  await act(async () => button('Make this movie').click());
  await settle();
  expect(posted).toEqual([['/api/cuts/make', { url: look.repo, extra: second, to_plex: false }]]);
});

it('puts many extras under a heading for each kind', async () => {
  const types = ['short', 'song', 'song', 'song', 'trailer'];
  answers['/api/cuts/look'] = [200, { ...look, type: 'movie', extras: 5 }];
  answers['/api/cuts/extras'] = [200, { extras: types.map((type, i) => extra({ file: `cuts/n${i}.cut.json`, title: `Tide ${i}`, type })) }];
  await open();
  const kinds = [...box.querySelectorAll('.make-kind')];
  expect(kinds.map((k) => [k.querySelector('h3').textContent, k.querySelectorAll('li').length])).toEqual([['Shorts', 1], ['Songs', 3], ['Trailers', 1]]);
  expect(kinds[1].textContent).not.toContain('Song,'); // the heading says it
});

it('says what an extra belongs to, and that it waits for it in Plex', async () => {
  answers['/api/settings'] = [200, { library: { plex: { url: 'http://plex' } } }];
  answers['/api/cuts/look'] = [200, { ...look, title: 'Tide trailer', tagline: '', runtime: 110, type: 'trailer', extras: 0, waits: true, extra_of: { id: 't1', title: 'Tide' } }];
  await open();
  expect(box.textContent).toContain('It comes with Tide.');
  expect(box.querySelector('.make-facts').textContent).toContain('Length1:50');
  expect(box.textContent).toContain('In Plex it goes under Tide, as soon as Tide is there.');
  expect(box.textContent).not.toContain('Put it in Plex');
  expect(button('Make this trailer')).toBeDefined();
});
