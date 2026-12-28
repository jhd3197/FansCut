import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { MemoryRouter, Route, Routes } from 'react-router';
import { resetStore } from '../lib/store.js';
import { CollectionPage } from './Collection.jsx';

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const film = (n, title, year) => ({ key: `radarr:${n}`, title, year, tmdb_id: 900 + n, on_disk: true, minutes: 90, collections: ['Tide Pool'] });
const merge = { id: 'merge:tmdb-77', kind: 'collection_merge', name: 'Tide Pool', title: 'Tide Pool — merged movie', status: 'ready', missing: [], keys: [], art: [] };
const story = { ...merge, id: 'order:tmdb-77', kind: 'watch_order', title: 'Tide Pool — watch order playlist' };

let suggestions; let sent; let box; let root;

beforeEach(() => {
  resetStore();
  sent = [];
  vi.stubGlobal('fetch', vi.fn(async (url, init = {}) => {
    const path = decodeURIComponent(String(url).split('?')[0]);
    if (init.method === 'POST') sent.push(path);
    const body = init.method === 'POST' ? { action: 'playlist', playlist_id: '5' }
      : path === '/api/library/collections/tmdb-77' ? { id: 'tmdb-77', name: 'Tide Pool', films: [film(1, 'Tide Pool', 2001), film(2, 'Tide Pool Two', 2003)],
        shows: [], minutes: 180, suggestions, cuts: [] } : {};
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

const settle = () => act(async () => { for (let i = 0; i < 12; i += 1) await new Promise((r) => { setTimeout(r, 0); }); });
const button = (text) => [...box.querySelectorAll('button')].find((b) => b.textContent.trim() === text);
const more = () => act(async () => button('More').click());
async function open() {
  root = createRoot(box);
  await act(async () => root.render(
    <MemoryRouter initialEntries={['/collections/tmdb-77']}><Routes><Route path="/collections/:id" element={<CollectionPage />} /></Routes></MemoryRouter>));
  await settle();
}

it('still makes a playlist of a series Discover only offers as a merged movie', async () => {
  suggestions = [merge];
  await open();
  await more();
  await act(async () => button('Play in order').click());
  await settle();
  expect(sent).toEqual(['/api/suggestions/order:tmdb-77/install']);
});

it('says so when the story runs in another order than the films came out', async () => {
  suggestions = [merge, story];
  await open();
  await more();
  expect(button('Play in order')).toBeUndefined();
  await act(async () => button('Play in story order').click());
  await settle();
  expect(sent).toEqual(['/api/suggestions/order:tmdb-77/install']);
});
