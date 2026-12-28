import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { MemoryRouter } from 'react-router';
import { resetStore } from '../lib/store.js';
import { MyCuts } from './MyCuts.jsx';

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const cut = { kind: 'timeline', id: 'a1', title: 'Tide Pool, shorter', segments: 3, minutes: 90, tmdb_ids: [1], poster: '', art: [] };
let cuts; let asked; let box; let root;

beforeEach(() => {
  resetStore();
  asked = [];
  vi.stubGlobal('fetch', vi.fn(async (url) => {
    const path = String(url).split('?')[0];
    asked.push(path);
    const body = path === '/api/cuts' ? { cuts, renders: [] } : path === '/api/jobs' ? { jobs: [] } : path === '/api/suggestions' ? { suggestions: [] } : path === '/api/virtual/sets' ? { sets: [] } : {};
    return new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } });
  }));
  box = document.createElement('div');
  document.body.append(box);
});

afterEach(async () => {
  await act(async () => root?.unmount());
  box.remove();
  vi.unstubAllGlobals();
});

async function open() {
  root = createRoot(box);
  await act(async () => root.render(<MemoryRouter><MyCuts /></MemoryRouter>));
  await act(async () => { for (let i = 0; i < 12; i += 1) await new Promise((r) => { setTimeout(r, 0); }); });
}
const pictures = () => [...box.querySelectorAll('.mycuts-card .mycuts-link')].map((c) => [...c.querySelectorAll('img')].map((x) => x.getAttribute('src')));

it('shows a cut’s own poster in a size for the tile', async () => {
  cuts = [{ ...cut, poster: '1798340000000000001' }];
  await open();
  expect(pictures()).toEqual([['/api/timelines/a1/poster?w=500&v=1798340000000000001']]);
});

it('shows the films’ posters for a cut or a playlist without one', async () => {
  cuts = [
    { ...cut, art: ['plexmovie:1'] },
    { kind: 'playlist', id: 'playlist:7', playlist_id: '7', suggestion: 'order:tmdb-1', title: 'Harbor Lights', films: ['One', 'Two'], art: ['plexmovie:1', 'plexmovie:2'] },
  ];
  await open();
  const [one, list] = pictures();
  expect(one).toHaveLength(1);
  expect(one[0]).toContain('/api/art/poster/plexmovie%3A1');
  expect(list.map((x) => x.split('?')[0])).toEqual(['/api/art/poster/plexmovie%3A1', '/api/art/poster/plexmovie%3A2']);
  expect(box.querySelector('.mycuts-card .pst-drawn')).toBeNull();
});

it('draws one when there is nothing to show', async () => {
  cuts = [cut];
  await open();
  expect(pictures()[0]).toHaveLength(1);
  expect(pictures()[0][0]).toContain('/intermissions/posters/');
  expect(box.querySelector('.mycuts-card .pst-drawn').dataset.title).toBe(cut.title);
});
