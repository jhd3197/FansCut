import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { MemoryRouter } from 'react-router';
import { resetStore } from '../lib/store.js';
import { BuiltBand } from './CutDetail.jsx';
import { jobLinks } from './Jobs.jsx';

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const state = (over = {}) => ({ set_up: true, built: 1, folder: '/out/Low Tide', added: null, old: false, job: null, ...over });
let answer; let sent; let box; let root;

beforeEach(() => {
  resetStore();
  sent = [];
  vi.stubGlobal('fetch', vi.fn(async (url, init = {}) => {
    if (init.method === 'POST') { sent.push(String(url)); answer = state({ job: { status: 'queued', message: '' } }); }
    return new Response(JSON.stringify(answer), { status: 200, headers: { 'Content-Type': 'application/json' } });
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
async function open(now, plex = true) {
  answer = now;
  root = createRoot(box);
  await act(async () => root.render(<MemoryRouter><BuiltBand id="t1" job="j1" length="4:00" plex={plex} busy={false} build={() => {}} /></MemoryRouter>));
  await settle();
}
const buttons = () => [...box.querySelectorAll('button')].map((b) => b.textContent);

it('offers Plex for a built film, and does not say it is there before it is', async () => {
  await open(state());
  expect(box.textContent).toContain('Built.');
  expect(box.textContent).not.toContain('It is in Plex');
  expect(buttons()).toEqual(['Add to Plex', 'Build again']);
  await act(async () => box.querySelector('button').click());
  await settle();
  expect(sent).toEqual(['/api/cuts/t1/plex']);
  expect(buttons()).toEqual(['Adding to Plex', 'Build again']);
});

it('plays it once it is in, and offers another version', async () => {
  await open(state({ added: { library: 'FansCut movies' } }));
  expect(box.textContent).toContain('Built. It is in Plex.');
  expect(buttons()).toEqual(['Play in Plex', 'Build again']);
  await act(async () => root.unmount());
  resetStore();
  await open(state({ added: { library: 'FansCut movies' }, old: true }));
  expect(buttons()).toEqual(['Update in Plex', 'Build again']);
});

it('says what went wrong and lets you try again', async () => {
  await open(state({ job: { status: 'failed', message: 'Plex can’t open /out/Low Tide' } }));
  expect(box.querySelector('[role="alert"]').textContent).toBe('Plex can’t open /out/Low Tide');
  expect(buttons()).toEqual(['Add to Plex', 'Build again']);
});

it('leaves Plex out for a file that is gone, a show and a FansCut without Plex', async () => {
  await open(state({ built: 0 }));
  expect(box.textContent).toContain('The file is gone');
  expect(buttons()).toEqual(['Build again']);
  await act(async () => root.unmount());
  resetStore();
  await open(state({ built: 2 }));
  expect(box.textContent).toContain('library of TV shows');
  expect(buttons()).toEqual(['Play in Plex', 'Build again']);
  await act(async () => root.unmount());
  resetStore();
  await open(state(), false);
  expect(buttons()).toEqual(['Build again']);
});

it('links the job to the cut', () => {
  expect(jobLinks({ kind: 'cut_plex', payload: { timeline_id: 't1' } })).toEqual([['/cuts/t1', 'Open cut']]);
});
