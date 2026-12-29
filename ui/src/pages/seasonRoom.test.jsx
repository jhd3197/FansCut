import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { MemoryRouter, Route, Routes } from 'react-router';
import { resetStore } from '../lib/store.js';
import { SeasonPage } from './Season.jsx';

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const why = 'It needs up to 88 GB on C: while it is made, and 69 GB is free.';
const base = '/api/series/folder%3AHarbor%20Lights';
const segment = { episode_id: 'S01E01', start: 0, end: 60, duration: 60, reason: 'whole episode' };
let box; let root; let noRoom; let asked;

beforeEach(() => {
  resetStore();
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] });
  asked = [];
  vi.stubGlobal('fetch', vi.fn(async (url, init) => {
    const path = String(url).split('?')[0];
    const body = init?.body ? JSON.parse(init.body) : {};
    let answer = {};
    if (path === `${base}/episodes`) {
      answer = {
        series: { key: 'folder:Harbor Lights', title: 'Harbor Lights' }, settings: { preset: 'canon_only', transition: 'none', pad: 0, merge_gap: 0, min_segment: 1 },
        episodes: [{ id: 'S01E01', season: 1, title: 'Low Tide', include: true, has_file: true, duration: 60, label: 'canon' }],
      };
    } else if (path === `${base}/cut`) {
      answer = { segments: [segment], skipped_episodes: [], totals: { kept: 1, skipped: 0, original_runtime: 60, final_runtime: 60, time_saved: 0 } };
    } else if (path === `${base}/render`) {
      asked.push(body);
      answer = body.dry_run ? { no_room: noRoom(body) } : { id: 'j1', status: 'queued', message: '', progress: 0 };
    }
    return new Response(JSON.stringify(answer), { status: 200, headers: { 'Content-Type': 'application/json' } });
  }));
  box = document.createElement('div');
  document.body.append(box);
});
afterEach(async () => { await act(async () => root?.unmount()); box.remove(); vi.useRealTimers(); vi.unstubAllGlobals(); });

const settle = (ms = 500) => act(async () => { await vi.advanceTimersByTimeAsync(ms); });
const button = (text) => [...document.querySelectorAll('button')].find((b) => b.textContent.trim() === text);
const said = () => document.querySelector('[role="alert"]')?.textContent;
async function open() {
  root = createRoot(box);
  await act(async () => root.render(<MemoryRouter initialEntries={['/series/folder%3AHarbor%20Lights/season/1']}><Routes><Route path="/series/:key/season/:season" element={<SeasonPage />} /></Routes></MemoryRouter>));
  await settle();
  await act(async () => button('Build cut').click());
  await settle();
}

it('says that a show does not fit before it is started, and starts the season that does', async () => {
  noRoom = (body) => (body.seasons ? '' : why);
  await open();
  expect(said()).toBeUndefined();
  expect(button('Render').disabled).toBe(false);
  await act(async () => button('All seasons').click());
  await settle();
  expect(said()).toBe(`There is not enough free space. ${why}`);
  expect(button('Render').disabled).toBe(true);
  // the answer for all seasons says nothing about this one
  await act(async () => button('Season 1').click());
  expect(said()).toBeUndefined();
  await settle();
  await act(async () => button('Render').click());
  expect(asked.at(-1)).toMatchObject({ seasons: [1], refresh: false });
  expect(asked.at(-1).dry_run).toBeUndefined();
});

it('asks again when a finished show is made anew', async () => {
  noRoom = (body) => (body.refresh ? why : '');
  await open();
  expect(said()).toBeUndefined();
  const again = [...document.querySelectorAll('label')].find((l) => l.textContent.includes('Render again'));
  await act(async () => again.querySelector('input').click());
  await settle();
  expect(said()).toContain(why);
  expect(button('Render').disabled).toBe(true);
});
