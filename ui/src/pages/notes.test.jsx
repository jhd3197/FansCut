import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { MemoryRouter, Route, Routes } from 'react-router';
import { resetStore } from '../lib/store.js';
import { Arrange } from './Arrange.jsx';
import { CutDetail } from './CutDetail.jsx';
import { TimelineEdit } from './TimelineEdit.jsx';

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const cut = () => ({
  schema: 2, kind: 'timeline', title: 'The Long Tide', series: { title: 'Tides' },
  sources: { M901: { kind: 'movie', tmdb: 901, duration: 90, note: 'Tide Pool' } },
  notes: ['The songs stay in.', 'Extended editions only.'],
  parts: [{ title: 'All', segments: [
    { src: 'M901', start: 5, end: 40, desc: 'The harbour', note: 'Starts later: no shout.' },
    { src: 'M901', start: 50, end: 80 },
  ] }],
});
let doc; let sent; let synced; let films; let box; let root;

beforeEach(() => {
  resetStore();
  doc = cut(); sent = []; synced = true; films = { films: [] };
  vi.stubGlobal('fetch', vi.fn(async (url, init = {}) => {
    const path = String(url);
    if (init.method === 'PUT') { doc = JSON.parse(init.body); sent.push(doc); }
    const answer = /\/timelines\/t1$/.test(path) ? { id: 't1', title: doc.title, series_key: '', synced, missing: [], doc }
      : path.endsWith('/sync') ? { synced: false }
        : path.endsWith('/films') ? await films
          : path.includes('/jobs') ? { jobs: [] } : {};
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

const settle = () => act(async () => { for (let i = 0; i < 12; i += 1) await new Promise((r) => { setTimeout(r, 0); }); });
async function open(Page) {
  root = createRoot(box);
  await act(async () => root.render(
    <MemoryRouter initialEntries={['/cuts/t1']}><Routes><Route path="/cuts/:id" element={<Page />} /></Routes></MemoryRouter>));
  await settle();
}
const type = (el, value) => act(async () => {
  Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set.call(el, value);
  el.dispatchEvent(new Event('input', { bubbles: true }));
});
const button = (name) => [...box.querySelectorAll('button')].find((b) => b.textContent.trim() === name);
async function save() {
  await act(async () => button('Save').click());
  await settle();
}

it('shows the notes on the cut and what is said about each scene', async () => {
  await open(CutDetail);
  expect([...box.querySelectorAll('.cutp-notes li')].map((l) => l.textContent)).toEqual(doc.notes);
  const [first, second] = box.querySelectorAll('.cutp-row');
  expect(first.textContent).toContain('The harbour');
  expect(first.textContent).toContain('Starts later: no shout.');
  expect(first.getAttribute('aria-label')).toBe('Preview Tide Pool from 0:05. The harbour. Starts later: no shout.');
  expect(second.querySelector('.cutp-scene').textContent).toBe('0:50 to 1:20');
});

it('says a film is missing only once it knows your films', async () => {
  let answer;
  films = new Promise((r) => { answer = r; });
  await open(CutDetail);
  const sub = () => box.querySelector('.cutp-group-sub').textContent;
  expect(sub()).toBe('1:30 long');
  await act(async () => answer({ films: [] }));
  await settle();
  expect(sub()).toBe('Not in your library · 1:30 long');
});

it('says nothing about notes on a cut that has none', async () => {
  delete doc.notes;
  await open(CutDetail);
  expect(box.querySelector('.cutp-notes')).toBe(null);
});

it('writes notes in Arrange', async () => {
  await open(Arrange);
  const [scene, whole] = box.querySelectorAll('.arr-notes textarea');
  expect([scene.value, whole.value]).toEqual(['Starts later: no shout.', 'The songs stay in.\nExtended editions only.']);
  await type(scene, 'One\nline');
  await type(whole, 'The songs stay in.\n\nNo dream scenes.\n');
  expect(whole.value).toBe('The songs stay in.\n\nNo dream scenes.\n'); // empty lines stay while typing
  await save();
  expect(sent).toHaveLength(1);
  expect(sent[0].notes).toEqual(['The songs stay in.', 'No dream scenes.']);
  expect(sent[0].parts[0].segments[0].note).toBe('One line');
});

it('writes and clears notes in the advanced editor', async () => {
  await open(TimelineEdit);
  await type(box.querySelector('[aria-label="Notes, one on each line"]'), '');
  await act(async () => box.querySelector('[aria-label^="Segment 1:"]').click());
  await type(box.querySelector('[aria-label="Note"]'), '');
  await save();
  expect('notes' in sent[0]).toBe(false);
  expect(sent[0].parts[0].segments[0]).toEqual({ src: 'M901', start: 5, end: 40, desc: 'The harbour' });
});
