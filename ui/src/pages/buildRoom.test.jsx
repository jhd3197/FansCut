import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { MemoryRouter, Route, Routes } from 'react-router';
import { resetStore } from '../lib/store.js';
import { Build } from './Build.jsx';

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const why = 'It needs up to 88 GB on C: while it is made, and 69 GB is free.';
const option = (name, no_room) => ({ name, no_room, seconds: 3600, bytes: 44e9 });
let box; let root; let est;

beforeEach(() => {
  resetStore();
  const doc = { title: 'Low Tide', sources: { M1: {} }, parts: [{ title: 'Low Tide', segments: [{ src: 'M1', start: 1, end: 3 }] }] };
  vi.stubGlobal('fetch', vi.fn(async (url) => {
    const path = String(url).split('?')[0];
    const body = {
      '/api/timelines/t1': { doc, missing: [] },
      '/api/timelines/t1/sync': { synced: true, sources: { M1: { boundaries: [] } } },
      '/api/timelines/t1/estimate': est,
      '/api/timelines/t1/render': { parts: [{ part: 1, mode: 'encode', runtime: 2, output: '/out/Low Tide.mkv', segments: [] }], runtime: 2 },
      '/api/settings': { ffmpeg: { nvenc: true } },
      '/api/jobs': { jobs: [] },
    }[path] || {};
    return new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } });
  }));
  box = document.createElement('div');
  document.body.append(box);
});
afterEach(async () => { await act(async () => root?.unmount()); box.remove(); vi.unstubAllGlobals(); });

const settle = () => act(async () => { for (let i = 0; i < 12; i += 1) await new Promise((r) => { setTimeout(r, 0); }); });
async function open() {
  root = createRoot(box);
  await act(async () => root.render(<MemoryRouter initialEntries={['/cuts/t1/build']}><Routes><Route path="/cuts/:id/build" element={<Build />} /></Routes></MemoryRouter>));
  await settle();
}
const start = () => [...box.querySelectorAll('button')].find((b) => b.textContent.trim() === 'Start build');

it('starts the build that fits, and only that one', async () => {
  est = { seconds: 3600, reasons: [], best: option('Best', why), fast: option('Fast', ''), card: null };
  await open();
  expect(box.querySelector('[role="alert"]').textContent).toBe(`There is not enough free space. ${why} The 1080p one fits.`);
  expect(start().disabled).toBe(true);
  await act(async () => box.querySelectorAll('input[name="quality"]')[1].click());
  await settle();
  expect(box.querySelector('[role="alert"]')).toBeNull();
  expect(start().disabled).toBe(false);
});

it('does not promise that the 1080p one fits when it does not', async () => {
  est = { seconds: 3600, reasons: [], best: option('Best', why), fast: option('Fast', why), card: null };
  await open();
  expect(box.querySelector('[role="alert"]').textContent).toBe(`There is not enough free space. ${why}`);
});

it('copies the scenes when that is asked for, and does not speak of the graphics card then', async () => {
  est = { seconds: 3600, reasons: [], best: option('Best', ''), fast: null, copy: { ...option('Quick copy', ''), seconds: 60 }, card: null };
  await open();
  expect(box.textContent).toContain('Your graphics card makes it');
  const [best, copy] = box.querySelectorAll('input[name="quality"]');
  expect(best.checked).toBe(true);
  expect(copy.closest('label').textContent).toContain('Scenes can start a few seconds early');
  await act(async () => copy.click());
  await settle();
  expect(box.textContent).not.toContain('Your graphics card makes it');
  await act(async () => start().click());
  await settle();
  const sent = fetch.mock.calls.filter(([url]) => String(url).endsWith('/render')).map(([, o]) => JSON.parse(o.body));
  expect(sent.at(-1)).toMatchObject({ quality: 'best', mode: 'copy' });
  expect(sent.at(-1).dry_run).toBeUndefined();
  expect(sent.find((b) => b.dry_run && b.mode === 'copy')).toBeTruthy();
});

it('has no choice to make when there is only one way', async () => {
  est = { seconds: 100, reasons: [], best: option('Best', ''), fast: null, copy: null, card: null };
  await open();
  expect(box.querySelectorAll('input[name="quality"]')).toHaveLength(0);
});
