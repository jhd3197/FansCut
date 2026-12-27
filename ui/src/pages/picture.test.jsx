import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { MemoryRouter, Route, Routes } from 'react-router';
import { resetStore } from '../lib/store.js';
import { VirtualPicture } from './VirtualPicture.jsx';

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const brief = { on: false, ways: [], detail: 0, made: 0, of: 2, playing: false, job: null };
const way = (id, name, more) => ({ id, name, about: `About ${name}`, fast: true, usual: false, ...more });
const STEPS = [
  { id: 'clean', name: 'Clean up', about: 'Noise goes.', ways: [way('light', 'Light'), way('normal', 'Normal', { usual: true })] },
  { id: 'sharper', name: 'Sharper', about: 'Larger.', ways: [way('fast', 'Animation'), way('mine', 'Mine', { fast: false })] },
  { id: 'hdr', name: 'HDR colours', about: 'Brighter.', ways: [way('hdr', 'Natural')] },
];
const NVIDIA = { id: 'nvidia', name: 'NVIDIA’s effects', about: 'All three steps', steps: ['clean', 'sharper', 'hdr'], home: 'https://example.com/nvidia', terms: 'Belongs to NVIDIA', size: 437e6, auto: true, why: '', found: true, job: null };
const ESRGAN = { ...NVIDIA, id: 'esrgan', name: 'Real-ESRGAN', steps: ['sharper'], home: 'https://example.com/tool', auto: false };
const all = (over = {}) => ({
  ...brief, title: 'Harbor Lights', series: 'folder:Harbor Lights', preparing: false, why: '', measured: 480, ways: ['fast'], detail: 480,
  details: [{ lines: 480, size: [1920, 1440] }, { lines: 720, size: [1920, 1440] }], from: [960, 720], size: 2e9, free: 9e9, folder: '/data/virtual/sharper',
  steps: STEPS, tools: [ESRGAN, NVIDIA], tools_folder: '/data/sharpen',
  films: [{ id: 'a#S01E01', title: 'S01E01', duration: 1400 }, { id: 'a#S01E02', title: 'S01E02', duration: 1300 }], unused: { count: 0, size: 0 }, ...over,
});
let main; let page; let sent; let box; let root;

beforeEach(() => {
  resetStore();
  window.scrollTo = () => {};
  sent = [];
  vi.stubGlobal('fetch', vi.fn(async (url, init = {}) => {
    const path = String(url);
    if (init.method && init.method !== 'GET') sent.push([init.method, path, init.body ? JSON.parse(init.body) : null]);
    const asked = new URLSearchParams(path.split('?')[1]);
    const answer = !path.includes('/sharper') ? main : { ...page, ways: asked.has('way') ? asked.getAll('way').filter(Boolean) : page.ways, deleted: page.unused.count };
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
async function open(now, more = {}) {
  page = all(more);
  main = { id: 'v1', title: 'Harbor Lights', series: 'folder:Harbor Lights', state: 'ready', duration: 2700, films: [], sharper: { ...brief, ...now } };
  root = createRoot(box);
  await act(async () => root.render(<MemoryRouter initialEntries={['/virtual/v1/picture']}><Routes><Route path="/virtual/:id/picture" element={<VirtualPicture />} /></Routes></MemoryRouter>));
  await settle();
}
const button = (text) => [...box.querySelectorAll('button')].find((b) => b.textContent.includes(text));
const press = async (text) => { await act(async () => button(text).click()); await settle(); };

const flip = async (name) => { await act(async () => box.querySelector(`[role=switch][aria-label="${name}"]`).click()); await settle(); };
const isOn = (name) => box.querySelector(`[role=switch][aria-label="${name}"]`).getAttribute('aria-checked') === 'true';
const chosen = () => [...box.querySelectorAll('.way[aria-checked=true]')].map((x) => x.textContent);
const stages = () => [...box.querySelectorAll('.cmp img')].map((x) => { const q = new URL(x.src).searchParams; return [q.getAll('way').join('+'), q.get('stage')]; });

it('makes copies with the steps that are on', async () => {
  await open({});
  expect(box.textContent).toContain('2.0 GB, about 45 m');
  expect([isOn('Clean up'), isOn('Sharper'), isOn('HDR colours')]).toEqual([false, true, false]);
  expect(stages()).toEqual([['fast', '0'], ['fast', '1']]);
  await flip('Clean up');
  expect(box.textContent).toContain('about 1 h 30 m'); // two steps, twice as long
  expect(chosen()).toEqual(['Normal', 'Animation']); // the usual one, and in the order they run
  expect(stages()).toEqual([['normal+fast', '0'], ['normal+fast', '2']]);
  await press('Mine');
  expect(box.textContent).not.toContain('about 45 m'); // nobody knows how long that one takes
  await press('Make 2 better copies');
  expect(sent).toEqual([['PUT', '/api/virtual/v1/sharper', { on: true, ways: ['normal', 'mine'], detail: 480 }]]);
});

it('shows what one step does', async () => {
  await open({}, { ways: ['light', 'fast', 'hdr'] });
  const show = async (name) => { await act(async () => [...box.querySelectorAll('[aria-label="What it shows"] button')].find((x) => x.textContent === name).click()); await settle(); };
  await show('Sharper');
  expect(stages()).toEqual([['light+fast+hdr', '1'], ['light+fast+hdr', '2']]);
  expect(box.textContent).not.toContain('can’t show HDR');
  await show('HDR colours');
  expect(stages().map((x) => x[1])).toEqual(['2', '3']);
  expect(box.textContent).toContain('can’t show HDR');
  for (const name of ['Clean up', 'Sharper', 'HDR colours']) await flip(name);
  expect(stages()).toEqual([['', '0']]);
  expect(button('Make 2 better copies').disabled).toBe(true);
});

it('shows how far it is, and stops', async () => {
  await open({ on: true, ways: ['fast'], detail: 480, made: 1, job: { status: 'running', progress: 0.5, message: 'S01E02 · 2 of 2 · about 20 min left' } }, { made: 1 });
  expect(box.querySelector('[role=status]').textContent).toContain('about 20 min left');
  expect(button('Make ')).toBeUndefined();
  await press('Stop');
  expect(sent).toEqual([['PUT', '/api/virtual/v1/sharper', { on: false }]]);
});

it('offers another choice while the copies play', async () => {
  await open({ on: true, ways: ['fast'], detail: 480, made: 2, playing: true }, { made: 2 });
  expect(button('Better copies').getAttribute('aria-checked')).toBe('true');
  expect(button('Play these copies')).toBeUndefined();
  await press('Mine');
  expect(button('Play these copies')).toBeDefined(); // the ones of the other model, still there
  await press('Better copies'); // what it is already
  expect(sent).toEqual([]);
  await press('Originals');
  expect(sent).toEqual([['PUT', '/api/virtual/v1/sharper', { on: false }]]);
});

it('gets a tool with one button', async () => {
  const none = STEPS.map((x) => ({ ...x, ways: [] }));
  await open({}, { steps: none, ways: [], details: [], tools: [{ ...ESRGAN, found: false }, { ...NVIDIA, found: false }] });
  expect(box.querySelector('a[href="https://example.com/tool"]')).not.toBeNull(); // by hand, step by step
  expect(box.textContent).toContain('/data/sharpen');
  expect(button('Make ')).toBeUndefined();
  await press('Get it, 437');
  expect(sent).toEqual([['POST', '/api/picture-tools/nvidia', null]]);
  await act(async () => root.unmount());
  resetStore();
  // the other one is there already: its step works while this one is on its way
  await open({}, { steps: [none[0], STEPS[1], none[2]], tools: [ESRGAN, { ...NVIDIA, found: false, job: { status: 'running', progress: 0.4, message: '175 of 437 MB' } }] });
  expect(box.querySelector('.tool [role=status]').textContent).toContain('175 of 437 MB');
  expect(button('Get it')).toBeUndefined();
  expect(box.querySelector('[role=switch][aria-label="Clean up"]').disabled).toBe(true);
  expect(box.textContent).toContain('Comes with NVIDIA’s effects');
  expect(button('Make 2 better copies')).toBeDefined();
});

it('says why it can’t, and lets another step be picked', async () => {
  await open({}, { why: 'S01E01: its picture is larger than 1080p already', details: [] });
  expect(box.textContent).toContain('larger than 1080p');
  expect(button('Make ')).toBeUndefined();
  expect(isOn('Sharper')).toBe(true);
  await act(async () => root.unmount());
  resetStore();
  await open({}, { why: 'Its films have to fit together first.', from: null, details: [] });
  expect(box.querySelector('[role=switch]')).toBeNull();
  expect(box.querySelector('a.btn').textContent).toBe('Back to Harbor Lights');
});

it('warns of a full disk, takes another folder and deletes what is left over', async () => {
  await open({}, { size: 9e10, unused: { count: 3, size: 3e9 } });
  expect(box.textContent).toContain('Needs 90.0 GB, more than is free');
  await press('Change');
  const field = box.querySelector('#s-folder');
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(field, '/big');
    field.dispatchEvent(new Event('input', { bubbles: true }));
  });
  await press('Save');
  await press('Delete');
  await press('Delete?');
  expect(sent).toEqual([['PUT', '/api/settings', { sharpen: { folder: '/big' } }], ['DELETE', '/api/virtual/v1/sharper', null]]);
});
