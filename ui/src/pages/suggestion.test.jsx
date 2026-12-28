import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { MemoryRouter, Route, Routes } from 'react-router';
import { resetStore } from '../lib/store.js';
import { SuggestionPage } from './Suggestion.jsx';

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const took = (over = {}) => ({
  id: 'repo:me/took', kind: 'community', poster_kind: 'merge', name: 'Took', title: 'Took', category: 'Fantasy', tagline: 'One short film', status: 'ready',
  missing: [], needs: '', repo: 'https://github.com/me/took', source: 'me/took', poster: 'https://example.org/took.jpg', art: ['m1'], installed: null, tmdb_ids: [901, 902],
  sources: [{ tmdb: 901, title: 'Tide Pool', edition: 'Extended', have: 1, key: 'm1', unsure: false }, { tmdb: 902, title: 'Reef', edition: 'Extended', have: 1, key: 'm2', unsure: true }],
  detail: {}, ...over,
});
const cut = (id, title) => ({ kind: 'timeline', id, title, parts: 1, minutes: 88, tmdb_ids: [901], synced: false, poster: 0 });

let answers; let sent; let box; let root;

beforeEach(() => {
  resetStore();
  sent = [];
  answers = {
    '/api/suggestions': { suggestions: [] }, '/api/catalogue': { cuts: [took()] }, '/api/cuts': { cuts: [] }, '/api/library/movies': { movies: [] },
    'POST /api/cuts/install': { id: 'c9', title: 'Took' }, 'POST /api/cuts/c1/update': { id: 'c1', summary: '2 scenes added' },
    '/api/cuts/updates': { installs: [{ id: 'c1', update: false }] },
  };
  vi.stubGlobal('fetch', vi.fn(async (url, init = {}) => {
    const path = String(url);
    const method = init.method || 'GET';
    if (method !== 'GET') sent.push([method, path, init.body ? JSON.parse(init.body) : undefined]);
    const found = answers[method === 'GET' ? path : `${method} ${path}`];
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
async function open() {
  root = createRoot(box);
  await act(async () => root.render(
    <MemoryRouter initialEntries={['/discover/repo%3Ame%2Ftook']}>
      <Routes>
        <Route path="/discover/:id" element={<SuggestionPage />} />
        <Route path="/cuts/:id" element={<p>the cut page</p>} />
      </Routes>
    </MemoryRouter>,
  ));
  await settle();
}
const button = (text) => [...box.querySelectorAll('button, a')].find((b) => b.textContent === text);
const press = async (text) => { await act(async () => button(text).click()); await settle(); };

describe('the page of a community cut', () => {
  it('shows its own poster and the films it is made from', async () => {
    await open();
    expect(box.querySelector('.hero img').getAttribute('src')).toBe('https://example.org/took.jpg');
    const rows = [...box.querySelectorAll('.card li')].map((l) => l.textContent);
    expect(rows).toEqual(['OwnedTide PoolExtended', 'CheckReefNeeds the Extended version, and the name of your file doesn’t say it is']);
    expect(box.textContent).toContain('You have everything for it');
    expect(box.textContent).not.toContain('quick build');
  });

  it('shows the stars as votes', async () => {
    answers['/api/catalogue'] = { cuts: [took({ stars: 12 })] };
    await open();
    expect(box.textContent).toContain('12 stars on GitHub. A star there is a vote for this cut.');
  });
  it('adds the cut and opens it, without saying that something is queued', async () => {
    await open();
    await press('Add this cut');
    expect(sent).toEqual([['POST', '/api/cuts/install', { url: 'https://github.com/me/took' }]]);
    expect(box.textContent).toBe('the cut page');
  });

  it('does not take another cut with the same name for it', async () => {
    answers['/api/cuts'] = { cuts: [cut('c7', 'Took')] };
    await open();
    expect(button('Open your cut')).toBeUndefined();
    expect(button('Add this cut')).toBeTruthy();
  });

  it('opens the cut you added, and gets its new version', async () => {
    answers['/api/catalogue'] = { cuts: [took({ installed: 'c1' })] };
    answers['/api/cuts'] = { cuts: [cut('c1', 'Took')] };
    await open();
    expect(button('Open your cut').getAttribute('href')).toBe('/cuts/c1');
    expect(button('Get the new version')).toBeUndefined();
    await act(async () => root.unmount());
    resetStore();
    answers['/api/cuts/updates'] = { installs: [{ id: 'c1', update: true }] };
    await open();
    await press('Get the new version');
    expect(sent).toEqual([['POST', '/api/cuts/c1/update', undefined]]);
    expect(box.textContent).toBe('the cut page');
  });

  it('says what is missing and doesn’t offer to add it', async () => {
    answers['/api/catalogue'] = { cuts: [took({ status: 'missing', needs: 'You have none of its 2 films', sources: [{ tmdb: 902, title: 'Film 2', have: 0, key: null }] })] };
    await open();
    expect(box.textContent).toContain('You have none of its 2 films');
    expect(button('Film 2').getAttribute('href')).toBe('https://www.themoviedb.org/movie/902');
    expect(button('Add this cut').disabled).toBe(true);
  });

  it('asks for the films first when no library is connected', async () => {
    answers['/api/settings'] = { library: {} };
    answers['/api/catalogue'] = { cuts: [took({ status: 'missing', needs: 'You have none of its 2 films', sources: [{ tmdb: 902, title: 'Film 2', have: 0, key: null }] })] };
    await open();
    expect(button('Show FansCut your films').getAttribute('href')).toBe('/settings?section=sources');
    expect(box.textContent).not.toContain('You have none');
    expect(box.querySelector('.card li').textContent).toBe('NeededFilm 2');
    expect(button('Add this cut')).toBeUndefined();
  });
});
