import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { MemoryRouter, Route, Routes } from 'react-router';
import { resetStore } from '../lib/store.js';
import { Discover } from './Discover.jsx';
import { forAll } from './VirtualAddAll.jsx';
import { VirtualLibrary } from './VirtualLibrary.jsx';

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
vi.setConfig({ testTimeout: 20_000 }); // longer than a slow `shows`

const tides = (over = {}) => ({ id: 'tides', title: 'Tides', about: 'Both films.', count: 2, have: 2, of: ['Tide Pool', 'Tide Pool Two'],
  episodes: false, art: [], duration: 9000, missing: [], checked: true, copies: null, joined: null, ...over });
const ready = { set_up: true, here: true, windows: true, missing: [], ready: true, drive: { on: false, at: '' }, folder: '' };
const RCLONE = { id: 'rclone', name: 'rclone', url: 'https://rclone.org/downloads/', winget: 'Rclone.Rclone' };
const program = (id, over = {}) => ({ id, name: id, about: '', home: 'https://example.org', terms: 'Free and open', size: 32e6, auto: true, why: '',
  asks: false, command: `install ${id}`, found: true, at: null, ours: false, restart: false, job: null, ...over });

let answers; let sent; let box; let root;

beforeEach(() => {
  resetStore();
  sent = [];
  answers = {
    '/api/settings': { library: {} }, '/api/suggestions': { suggestions: [] }, '/api/catalogue': { cuts: [] },
    '/api/community': { up: true, cuts: [] }, '/api/scenes/tag-counts': { tags: [] }, '/api/scenes/tags': { tags: [] },
    '/api/programs': { programs: [program('ffmpeg'), program('rclone')] }, '/api/virtual/ready': { ready: [] }, '/api/virtual/sets': { sets: [], known: 9, job: null }, '/api/virtual/plex': { ...ready, set_up: false, ready: false },
  };
  vi.stubGlobal('fetch', vi.fn(async (url, init = {}) => {
    const path = String(url).split('?')[0];
    sent.push(`${init.method || 'GET'} ${path}`);
    const found = answers[init.method === 'POST' ? `POST ${path}` : path];
    const body = typeof found === 'function' ? found() : found;
    return new Response(JSON.stringify(body ?? { detail: `no ${path}` }), { status: body ? 200 : 404, headers: { 'Content-Type': 'application/json' } });
  }));
  box = document.createElement('div');
  document.body.append(box);
});

afterEach(async () => {
  await act(async () => root?.unmount());
  box.remove();
  vi.unstubAllGlobals();
});

const settle = () => act(async () => { for (let i = 0; i < 12; i += 1) await new Promise((r) => { setTimeout(r, 0); }); });
async function open() {
  root = createRoot(box);
  await act(async () => root.render(<MemoryRouter><Discover /></MemoryRouter>));
  await settle();
}
const button = (text) => [...box.querySelectorAll('button')].find((b) => b.textContent === text);
const press = async (text) => { await act(async () => button(text).click()); await settle(); };
// the shelf is loaded when it is needed, and the pages ask again a moment after a change
const shows = (fn) => vi.waitFor(async () => { await settle(); expect(fn()).toBeTruthy(); }, { timeout: 8000, interval: 50 });
const FOLDER = { library: { movies: { path: '/films' } } };

it('asks a new FansCut where the films are, and goes on once they are found', async () => {
  answers['POST /api/settings/detect'] = () => {
    answers['/api/settings'] = { library: { plex: { url: 'http://plex:32400' } } };
    answers['/api/virtual/ready'] = { ready: [tides()] };
    answers['/api/virtual/plex'] = ready;
    return { filled: ['plex'], found: [{ service: 'plex' }], settings: {} };
  };
  await open();
  expect(box.textContent).toContain('Where are your films?');
  expect(box.textContent).not.toContain('No suggestions yet');
  await press('Find apps on this computer');
  await shows(() => button('Add to Plex'));
  expect(box.textContent).not.toContain('Where are your films?');
});

it('says so when there is nothing on this computer', async () => {
  answers['POST /api/settings/detect'] = { filled: [], found: [], settings: {} };
  await open();
  await press('Find apps on this computer');
  expect(box.textContent).toContain('No Plex, Radarr or Sonarr found on this computer.');
  expect(box.querySelector('a[href="/settings?section=sources"]').textContent).toBe('Set it up yourself');
});

it('adds a ready-made movie to Plex with one button', async () => {
  answers['/api/settings'] = FOLDER;
  answers['/api/virtual/ready'] = { ready: [tides(), tides({ id: 'made', title: 'Made', joined: { id: 'v1', title: 'Made' } })] };
  answers['/api/virtual/plex'] = ready;
  answers['POST /api/virtual/from-cut'] = { id: 'v2', missing: [] };
  answers['POST /api/virtual/v2/plex'] = { id: 'j1' };
  await open();
  await shows(() => button('Add to Plex'));
  expect(box.querySelectorAll('.disc-ready .vset')).toHaveLength(1); // the one that is made is under Virtual movies
  await press('Add to Plex');
  await shows(() => sent.includes('POST /api/virtual/v2/plex'));
  expect(sent.filter((x) => x.startsWith('POST'))).toEqual(['POST /api/virtual/from-cut', 'POST /api/virtual/v2/plex']);
});

it('adds all of them with one button, and says how far that is', async () => {
  answers['/api/settings'] = FOLDER;
  const copies = { films: ['x'], size: 3e9, duration: 9000 };
  const two = [tides(), tides({ id: 'lamps', title: 'Lamps', copies })];
  answers['/api/virtual/ready'] = { ready: two };
  answers['/api/virtual/plex'] = ready;
  answers['POST /api/virtual/plex'] = () => {
    answers['/api/virtual/ready'] = { ready: two.map((r) => ({ ...r, joined: { id: r.id, title: r.title } })) };
    answers['/api/virtual/plex'] = { ...ready, movies: [
      { id: 'tides', title: 'Tides', status: 'running', progress: 0.4, message: 'Finding the same places in your files' },
      { id: 'lamps', title: 'Lamps', status: 'queued', progress: 0, message: '' }] };
    return { added: two.map(({ id, title }) => ({ id, title })), failed: [] };
  };
  root = createRoot(box);
  await act(async () => root.render(
    <MemoryRouter initialEntries={['/']}><Routes><Route path="/" element={<Discover />} /><Route path="/virtual" element={<VirtualLibrary />} /></Routes></MemoryRouter>));
  await shows(() => button('Add all 2 to Plex'));
  expect(box.textContent).toMatch(/With copies that fit, up to [\d.]+ GB in all/);
  await press('Add all 2 to Plex');
  await shows(() => box.textContent.includes('Adding Tides to Plex, then Lamps.'));
  expect(sent.filter((x) => x.startsWith('POST'))).toEqual(['POST /api/virtual/plex']);
  expect(box.querySelector('h1').textContent).toBe('Virtual movies');
  expect(button('Add all 2 to Plex')).toBeFalsy();
  // the page asks by itself, and says when they are there
  sent = [];
  const now = (id, title, status, message = '') => ({ id, title, status, progress: 0, message });
  answers['/api/virtual/plex'] = { ...ready, movies: [now('tides', 'Tides', 'done'), now('lamps', 'Lamps', 'done')] };
  await shows(() => box.textContent.includes('Tides and Lamps are in your Plex.'));
  await shows(() => sent.includes('GET /api/virtual')); // the tiles too
  // one that failed says why, with the way to its page
  await act(async () => root.unmount());
  resetStore();
  answers['/api/virtual/plex'] = { ...ready, movies: [now('lamps', 'Lamps', 'failed', 'Its drive is off'), now('tides', 'Tides', 'done')] };
  root = createRoot(box);
  await act(async () => root.render(<MemoryRouter><VirtualLibrary /></MemoryRouter>));
  await shows(() => box.textContent.includes('Lamps is not in Plex yet: Its drive is off'));
  expect(box.querySelector('.virt-plex a[href="/virtual/lamps"]')).toBeTruthy();
  expect(box.textContent).not.toContain('Tides is in your Plex'); // that is no news
});

it('offers one button only for what the library has all of', () => {
  const part = tides({ id: 'part', have: 1 });
  expect(forAll([tides(), part])).toBeNull(); // its own button does that
  expect(forAll([tides(), tides({ id: 'b' }), part])).toEqual({ label: 'Add the 2 complete ones to Plex', note: '' });
  expect(forAll([tides(), tides({ id: 'b', checked: false })]).note).toContain('still checking');
  expect(forAll([tides(), tides({ id: 'b', joined: { id: 'v' } })])).toBeNull();
});

it('says what Plex still needs in place of a missing button', async () => {
  answers['/api/settings'] = FOLDER;
  answers['/api/virtual/ready'] = { ready: [tides()] };
  await open();
  await shows(() => box.textContent.includes('once Plex is connected'));
  expect(button('Add to Plex')).toBeFalsy();
  await act(async () => root.unmount());
  resetStore();
  answers['/api/virtual/plex'] = { ...ready, ready: false, missing: [RCLONE] };
  await open();
  await shows(() => box.textContent.includes('this computer still needs'));
  answers['/api/programs'] = { programs: [program('rclone', { found: false })] };
  await act(async () => root.unmount());
  resetStore();
  answers['POST /api/programs/rclone'] = () => { // it is there by the time the page looks again
    answers['/api/programs'] = { programs: [program('rclone')] };
    answers['/api/virtual/plex'] = ready;
    return { id: 'j' };
  };
  await open();
  await shows(() => button('Get it, 32 MB'));
  await press('Get it, 32 MB');
  await shows(() => button('Add to Plex'));
  await act(async () => root.unmount());
  resetStore();
  answers['/api/virtual/plex'] = { ...ready, windows: false, ready: false, shut_out: true };
  await open();
  await shows(() => box.textContent.includes('sudo tee -a /etc/fuse.conf'));
  expect(button('Add to Plex')).toBeFalsy();
  answers['/api/virtual/plex'] = ready;
  await press('I ran it');
  await shows(() => button('Add to Plex'));
});

it('leaves a library alone that has nothing for them, or has them all', async () => {
  answers['/api/settings'] = FOLDER;
  answers['/api/virtual/ready'] = { ready: [tides({ joined: { id: 'v1', title: 'Tides' } })] };
  await open();
  expect(box.textContent).not.toContain('Ready-made movies');
  expect(box.textContent).toContain('No suggestions yet');
  expect(sent).not.toContain('GET /api/virtual/sets');
});

it('looks by itself at what a ready-made movie takes, but not at every series', async () => {
  answers['/api/settings'] = FOLDER;
  answers['/api/virtual/ready'] = { ready: [tides()] };
  answers['/api/virtual/sets'] = { sets: [{ id: 's', state: 'unchecked', films: [], problems: [] }], known: 9, job: null };
  answers['POST /api/virtual/sets/look'] = { id: 'j' };
  await open();
  await shows(() => sent.includes('GET /api/virtual/sets') && box.querySelector('.disc-ready'));
  expect(sent).not.toContain('POST /api/virtual/sets/look');
  await act(async () => root.unmount());
  resetStore();
  answers['/api/virtual/ready'] = { ready: [tides({ checked: false })] };
  await open();
  await shows(() => sent.includes('POST /api/virtual/sets/look'));
  await settle();
  expect(sent.filter((x) => x === 'POST /api/virtual/sets/look')).toHaveLength(1);
});
