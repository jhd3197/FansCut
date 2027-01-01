import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { MemoryRouter } from 'react-router';
import { resetStore } from '../lib/store.js';
import { BuildBand, BuiltBand } from './CutDetail.jsx';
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

it('shows the earlier time and only approves the reviewed build on request', async () => {
  const review = { id: 'a'.repeat(64), parts: [{ captions: true, matches: [
    { kind: 'picture', start: 25, end: 32, earlier: 0 }, { kind: 'pause', start: 45, end: 98, join: 60 },
    { kind: 'freeze', start: 110, end: 200 },
  ] }] };
  await open(state({ replay_review: review, added: { library: 'My cuts' } }));
  expect(box.textContent).toContain('Review 3 moments');
  expect(box.textContent).toContain('Possible frozen video');
  expect(box.textContent).toContain('0:00.000');
  expect(box.textContent).toContain('1:00.000');
  expect(buttons()).not.toContain('Play in Plex');
  const approve = box.querySelector('details button');
  expect(approve.disabled).toBe(true);
  await act(async () => box.querySelector('input[type=checkbox]').click());
  expect(approve.disabled).toBe(false);
  await act(async () => approve.click());
  await settle();
  expect(sent).toEqual(['/api/cuts/t1/plex']);
  expect(JSON.parse(fetch.mock.calls.find(([, init]) => init.method === 'POST')[1].body)).toEqual({ review: review.id });
});

it('groups evidence for the same pair and checks sound without captions', async () => {
  const review = { id: 'b'.repeat(64), parts: [{ audio: true, captions: false, matches: [
    { kind: 'audio', start: 325, end: 332, earlier: 3, also: ['picture'] },
  ] }] };
  await open(state({ replay_review: review }));
  expect(box.textContent).toContain('Review 1 moment');
  expect(box.textContent).toContain('Repeated sound · Similar shots');
  expect(box.textContent).toContain('5:25.000');
  expect(box.textContent).toContain('0:03.000');
  expect(box.textContent).toContain('No usable subtitle file');
  expect(box.textContent).not.toContain('Picture check only');
});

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

it('puts a teaser under its film, and says so before it does', async () => {
  await open(state({ under: 'Tide Pool' }));
  expect(box.textContent).toContain('It goes under Tide Pool in Plex. FansCut puts a copy in the folder of Tide Pool for that.');
  expect(buttons()).toEqual(['Add to Plex', 'Build again']);
  await act(async () => root.unmount());
  resetStore();
  await open(state({ under: 'Tide Pool', added: { library: 'Movies' } }));
  expect(box.textContent).toContain('Built. It is in Plex, under Tide Pool.');
  expect(box.textContent).not.toContain('copy');
  expect(buttons()).toEqual(['Open in Plex', 'Build again']);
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

const seg = { src: 'M1', start: 1, end: 3 };
const report = { sources: { M1: { boundaries: [] } } };
async function openBuild({ parts = 1, plex = true, render = null, category = '', noRoom = '', fast = null } = {}) {
  answer = { seconds: 3600, reasons: [], best: { bytes: 5e9, no_room: noRoom }, fast, under: 'Tide Pool' };
  const tl = { doc: { category, sources: { M1: {} }, parts: Array(parts).fill({ title: 'P', segments: [seg] }) }, missing: [], updated_at: '2026-12-26T10:00:00' };
  root = createRoot(box);
  await act(async () => root.render(<MemoryRouter><BuildBand id="t1" tl={tl} report={report} segs={[seg]} total={2} jobs={{ render, sync: null, reload: () => {} }} plex={plex} onSynced={() => {}} /></MemoryRouter>));
  await settle();
}
const asked = () => fetch.mock.calls.filter(([, init]) => init?.method === 'POST').map(([url, init]) => [String(url), JSON.parse(init.body).to_plex]);

it('builds a film into Plex in one step, or only builds it', async () => {
  await openBuild();
  expect(buttons()).toEqual(['Build and add to Plex', 'Only build']);
  await act(async () => box.querySelectorAll('button')[0].click());
  await settle();
  await act(async () => box.querySelectorAll('button')[1].click());
  await settle();
  expect(asked()).toEqual([['/api/timelines/t1/render', true], ['/api/timelines/t1/render', false]]);
});

it('starts no build that does not fit on the disk', async () => {
  const noRoom = 'It needs up to 88 GB on C: while it is made, and 69 GB is free.';
  await openBuild({ noRoom, fast: { no_room: '' } });
  expect(box.textContent).toContain(`There is not enough free space. ${noRoom}`);
  expect([...box.querySelectorAll('button')].every((b) => b.disabled)).toBe(true);
  expect([...box.querySelectorAll('a')].find((a) => a.textContent === 'Build it in 1080p').getAttribute('href')).toBe('/cuts/t1/build');
  await act(async () => root.unmount());
  resetStore();
  await openBuild({ noRoom, fast: { no_room: noRoom } });
  expect(box.textContent).not.toContain('Build it in 1080p');
});

it('says where a teaser goes before it is built', async () => {
  await openBuild({ category: 'Teaser' });
  expect(box.textContent).toContain('It goes under Tide Pool in Plex');
  await act(async () => root.unmount());
  resetStore();
  await openBuild();
  expect(box.textContent).not.toContain('It goes under');
});

it('only builds a show, and any cut when Plex is not set up', async () => {
  await openBuild({ parts: 2 });
  expect(buttons()).toEqual(['Build this cut']);
  await act(async () => root.unmount());
  resetStore();
  await openBuild({ plex: false });
  expect(buttons()).toEqual(['Build this cut']);
  await act(async () => box.querySelector('button').click());
  await settle();
  expect(asked()).toEqual([['/api/timelines/t1/render', false]]);
});

it('says that a running build goes into Plex', async () => {
  const render = { id: 'j1', status: 'running', progress: 0.4, payload: { to_plex: true }, updated_at: '2026-12-26T11:00:00' };
  await openBuild({ render });
  expect(box.textContent).toContain('It goes into Plex when it’s done');
  await act(async () => root.unmount());
  resetStore();
  await openBuild({ render: { ...render, payload: {} } });
  expect(box.textContent).not.toContain('Plex');
});

it('links the job to the cut', () => {
  expect(jobLinks({ kind: 'cut_plex', payload: { timeline_id: 't1' } })).toEqual([['/cuts/t1', 'Open cut']]);
});
