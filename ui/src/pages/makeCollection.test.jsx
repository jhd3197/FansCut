import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router';
import { Toasts } from '../components/shell.jsx';
import { offerPage } from '../lib/making.js';
import { resetStore } from '../lib/store.js';
import { forgetUpdates } from '../lib/updates.js';
import { Community } from './Community.jsx';
import { CutPage, OfferPage } from './Make.jsx';

const repo = 'https://github.com/me/tide';
const title = 'Tide Pool';
const episodes = Array.from({ length: 88 }, (_, i) => {
  const season = i < 20 ? 1 : i < 80 ? 2 : 0;
  const number = i + 1 - (season === 1 ? 0 : season === 2 ? 20 : 80);
  const id = `T${i + 1}`;
  return {
    id, season, number, code: `S0${season}E${String(number).padStart(2, '0')}`,
    title: i === 24 ? 'High Water' : `Bay ${i + 1}`, poster: i === 0 ? '' : `https://example.test/${id}.jpg`,
    main: i < 47 ? 47 - i : 0, full: i < 87 ? i + 1 : 0, seconds: 3600 + i, recipe: `tv/cuts/${id}.cut.json`,
    installed: i === 24 ? 'mine' : null,
    ...(i < 87 && { songs: `tv/songs/${id}.cut.json`, song_seconds: 3780 + i, songs_installed: i === 1 ? 'other' : null }),
  };
});
const seasons = [{ number: 1, title: 'Season 1' }, { number: 2, title: 'Season 2', poster: 'https://example.test/two.jpg' }, { number: 0, title: 'Specials' }];
const collection = { title, seasons, episodes, songs_default: true };
const item = episodes[24];
const detail = {
  repo, title: item.title, runtime: item.seconds, parts: 1, extra_of: null,
  films: [{ src: 'A', title: 'Tide', length: 6000, kept: 3600, have: true, bands: [[0, 600, 0]] }],
};
const preview = { total: 3600, scenes: [{ src: 'A', at: 0, dur: 3600, have: true }], pieces: [{ src: 'A', start: 0, end: 6, at: 0 }] };
let requests;
let posts;
let replies;

beforeEach(() => {
  resetStore();
  forgetUpdates();
  requests = [];
  posts = [];
  replies = {};
  vi.stubGlobal('fetch', vi.fn(async (url, init = {}) => {
    const { pathname, searchParams } = new URL(url, 'https://example.test');
    const extra = searchParams.get('extra');
    requests.push([pathname, extra]);
    if (init.method === 'POST') posts.push([pathname, JSON.parse(init.body || '{}')]);
    const answers = {
      '/api/community': { cuts: [], up: true, on: true },
      '/api/catalogue': { cuts: [{ id: 'repo:me/tide', source: 'me/tide', name: title, repo, tagline: 'The old volume', sources: [], status: 'ready', installed: 'archive' }] },
      '/api/cuts/look': !extra ? { title, repo, collection } : {
        ...detail, installed: extra === item.recipe ? 'mine' : null, collection_entry: { ...item, title },
      },
      '/api/cuts/mine/films': { ...detail, title: 'My saved film', collection_entry: { path: item.recipe } },
      '/api/cuts/preview': preview,
      '/api/cuts/make': { id: 'new', jobs: [] },
      '/api/cuts/new/films': { ...detail, collection_entry: { path: item.songs } },
      '/api/jobs': { jobs: [] },
      '/api/settings': { library: { plex: { url: 'http://plex.test' } } },
      ...replies,
    };
    return Response.json(answers[pathname] || {});
  }));
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const cards = () => [...document.querySelectorAll('.mc-grid a')];
const select = (name) => fireEvent.click(screen.getByText(name));
const search = (value) => fireEvent.change(screen.getByLabelText('Search films by title or code'), { target: { value } });
async function open(paste = false) {
  render(<MemoryRouter initialEntries={['/community']}><Routes>
    <Route path="/community" element={<Community />} />
    <Route path="/discover/:id" element={<OfferPage />} />
  </Routes></MemoryRouter>);
  await screen.findByText(title);
  if (paste) {
    const input = screen.getByLabelText('Search, or paste a GitHub address');
    fireEvent.change(input, { target: { value: repo } });
    fireEvent.submit(input.closest('form'));
  } else fireEvent.click(screen.getByLabelText(`Open ${title}`));
  await screen.findByText('All films');
}

it('opens an installed repo as one catalogue, filters in the declared orders and never builds on browse', async () => {
  await open();
  expect(cards()).toHaveLength(88);
  expect(cards()[0].querySelector('.pst-drawn')).toBeTruthy();
  fireEvent.error(cards()[1].querySelector('img'));
  expect(cards()[1].querySelector('.pst-drawn')).toBeTruthy();
  expect(cards()[1].textContent).toContain('In My cuts');
  select('Main story');
  expect(cards()).toHaveLength(47);
  expect(cards()[0].textContent).toContain('Bay 47');
  select('Full journey');
  expect(cards()).toHaveLength(87);
  expect(cards()[0].textContent).toContain('Bay 1');
  select('Specials');
  expect(cards()).toHaveLength(8);
  expect(cards()[7].textContent).toContain('Standard only');
  expect(cards()[7].search).toContain('extra=tv%2Fcuts%2FT88.cut.json');
  select('All films');
  search('t25');
  expect(cards()).toHaveLength(1);
  search('s02e05');
  expect(cards()[0].textContent).toContain('High Water');
  search('nothing');
  expect(cards()).toHaveLength(0);
  select('Clear search');
  fireEvent.change(screen.getByLabelText('Sort films'), { target: { value: 'long' } });
  expect(cards()[0].textContent).toContain('Bay 87');
  expect(requests.filter(([path]) => path.startsWith('/api/cuts/'))).toEqual([['/api/cuts/look', null]]);
  expect(posts).toEqual([]);
});

it('accepts a pasted address, keeps the search on return and opens the installed edition only when selected', async () => {
  await open(true);
  select('Season 2');
  search('water high');
  expect(screen.getByLabelText('With songs').checked).toBe(true);
  expect(cards()[0].textContent).toContain('S02E05 · 1:03:24');
  expect(cards()[0].textContent).not.toContain('In My cuts');
  select('Standard');
  expect(cards()[0].textContent).toContain('1:00:24');
  expect(cards()[0].textContent).toContain('In My cuts');
  fireEvent.click(cards()[0]);
  await screen.findByText('My saved film');
  expect(requests).toContainEqual(['/api/cuts/look', item.recipe]);
  select(`Back to ${title}`);
  await screen.findByText('All films');
  expect(screen.getByLabelText('Search films by title or code').value).toBe('water high');
  expect(document.querySelector('[aria-current="page"]').textContent).toContain('Season 2');
  expect(screen.getByLabelText('Standard').checked).toBe(true);
  expect(cards()).toHaveLength(1);
  expect(posts).toEqual([]);
});

it('previews and makes only the selected edition, including after changing it on the detail page', async () => {
  await open();
  select('Standard');
  select('High Water');
  await screen.findByText('My saved film');
  select('With songs');
  const make = await screen.findByText('Make this movie');
  expect(requests).toContainEqual(['/api/cuts/look', item.songs]);
  expect(requests).toContainEqual(['/api/cuts/preview', item.songs]);
  expect(screen.getByLabelText('Put it in Plex as a movie').checked).toBe(false);
  expect(posts).toEqual([]);
  fireEvent.click(make);
  await waitFor(() => expect(posts).toEqual([['/api/cuts/make', { url: repo, extra: item.songs, to_plex: false }]]));
});

function openFilm(path = offerPage(repo, item.recipe)) {
  render(<MemoryRouter initialEntries={[path]}>
    <Routes>
      <Route path="/discover/:id" element={<OfferPage />} />
      <Route path="/cuts/:id" element={<CutPage />} />
    </Routes>
    <Toasts />
  </MemoryRouter>);
}

it('requires opting into the Plex movie library for a collection film, even one already installed', async () => {
  openFilm();
  await screen.findByText('My saved film');
  const plex = screen.getByLabelText('Put it in Plex as a movie');
  expect(plex.checked).toBe(false);
  fireEvent.click(plex);
  select('Make this movie');
  await waitFor(() => expect(posts).toEqual([['/api/cuts/make', { id: 'mine', to_plex: true }]]));
});

it('adds an existing collection file to My cuts without sending it to Plex', async () => {
  const made = { ...detail, made: 'C:/out/Tide' };
  replies['/api/cuts/look'] = { ...made, collection_entry: { ...item, title } };
  replies['/api/cuts/make'] = { id: 'new', made: true };
  replies['/api/cuts/new/films'] = { ...made, collection_entry: { path: item.songs } };
  replies['/api/cuts/new/in-plex'] = { built: 1, folder: made.made };
  openFilm(offerPage(repo, item.songs));
  fireEvent.click(await screen.findByText('Add it to My cuts'));
  await screen.findByText('Put it in Plex as a movie');
  expect(posts).toEqual([['/api/cuts/make', { url: repo, extra: item.songs, to_plex: false }]]);
});

it.each([
  [{ changed: false }, 'This film hasn’t changed. No rebuild needed.'],
  [{ changed: true, rebuild: ['sync', 'render'] }, 'This film changed. FansCut has queued a rebuild.'],
  [{ changed: true }, 'This film changed. Make it again to see the new edit.'],
])('checks the selected film before recommending a rebuild for a collection update %j', async (result, message) => {
  replies['/api/cuts/updates'] = { installs: [{ id: 'mine', update: true }] };
  replies['/api/cuts/mine/update'] = result;
  openFilm();
  await screen.findByText('My saved film');
  const check = await screen.findByText('Check this film');
  expect(check.parentElement.textContent).toContain('This collection has an update.');
  fireEvent.click(check);
  await screen.findByText(message);
  expect(screen.queryByText('Check this film')).toBeNull();
  expect(posts).toEqual([['/api/cuts/mine/update', {}]]);
});

it('recognises a TV film opened directly from My cuts without loading the collection', async () => {
  replies['/api/cuts/updates'] = { installs: [{ id: 'mine', update: true }] };
  openFilm('/cuts/mine');
  await screen.findByText('Check this film');
  expect(screen.getByLabelText('Put it in Plex as a movie').checked).toBe(false);
  expect(screen.queryByLabelText('With songs')).toBeNull();
  expect(screen.queryByText(/The old volume/)).toBeNull();
  expect(requests.some(([path]) => path === '/api/cuts/look')).toBe(false);
});

it('keeps the usual update and Plex controls for a single cut in My cuts', async () => {
  replies['/api/cuts/mine/films'] = detail;
  replies['/api/cuts/updates'] = { installs: [{ id: 'mine', update: true }] };
  openFilm('/cuts/mine');
  await screen.findByText('Get the new version');
  expect(screen.getByLabelText('Put it in Plex').checked).toBe(true);
  expect(screen.queryByText('Check this film')).toBeNull();
});
