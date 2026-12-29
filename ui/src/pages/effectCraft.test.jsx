// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { MemoryRouter, Route, Routes } from 'react-router';
import { resetStore } from '../lib/store.js';
import { EffectCraftPage, lastAtFirst } from './EffectCraft.jsx';

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const AT = '/api/timelines/t1/effectcraft';
const scene = (name, seconds = 60, bytes = 5e6) => ({ name, seconds, bytes });
let box; let root; let answers; let sent;

beforeEach(() => {
  resetStore();
  sent = [];
  answers = {
    '/api/timelines/t1': { doc: { title: 'Low Tide' } }, '/api/effectcraft': { ready: true },
    [AT]: { scenes: [scene('A pool'), scene('Rain'), scene('Home')], free: 1e9, made: [], job: null },
  };
  vi.stubGlobal('fetch', vi.fn(async (url, init) => {
    const path = String(url).split('?')[0];
    if (init?.method && init.method !== 'GET') sent.push([init.method, path, init.body ? JSON.parse(init.body) : null]);
    return new Response(JSON.stringify(answers[path] || {}), { status: 200, headers: { 'content-type': 'application/json' } });
  }));
  box = document.createElement('div');
  document.body.append(box);
});
afterEach(async () => { await act(async () => root?.unmount()); box.remove(); vi.unstubAllGlobals(); });

const settle = () => act(async () => { for (let i = 0; i < 12; i += 1) await new Promise((r) => { setTimeout(r, 0); }); });
async function open() {
  root = createRoot(box);
  await act(async () => root.render(<MemoryRouter initialEntries={['/cuts/t1/effectcraft']}><Routes><Route path="/cuts/:id/effectcraft" element={<EffectCraftPage />} /></Routes></MemoryRouter>));
  await settle();
}
const button = (name) => [...box.querySelectorAll('button')].find((b) => b.textContent === name);
const press = async (name) => { await act(async () => button(name).click()); await settle(); };
const choose = (i, value) => act(async () => {
  const el = box.querySelectorAll('select')[i];
  el.value = String(value);
  el.dispatchEvent(new Event('change', { bubbles: true }));
});

it('picks all of a short cut, and ten minutes of a long one', () => {
  expect(lastAtFirst([scene('a'), scene('b')])).toBe(2);
  expect(lastAtFirst(Array.from({ length: 50 }, () => scene('a')))).toBe(10);
  expect(lastAtFirst([scene('long', 4000), scene('b')])).toBe(1);
});

it('sends the scenes that are picked', async () => {
  await open();
  expect(box.textContent).toContain('3 scenes, 3:00');
  await choose(0, 2);
  await choose(1, 2);
  expect(box.textContent).toContain('1 scene, 1:00');
  await press('Open in EffectCraft');
  expect(sent).toEqual([['POST', AT, { first: 2, last: 2 }]]);
});

it('says when they don’t fit, before anything starts', async () => {
  answers[AT].free = 6e6;
  await open();
  expect(box.textContent).toContain('is free, so pick fewer');
  expect(button('Open in EffectCraft').disabled).toBe(true);
});

it('shows what is being made, and what was made before', async () => {
  answers[AT].job = { id: 'j1', status: 'running', progress: 0.4, message: 'Scene 2 of 3' };
  answers[AT].made = [{ id: 1, first: 1, last: 3, scenes: 3, seconds: 180, bytes: 9e6, left_out: ['fades'], at: '2026-12-29T00:10:00' }];
  await open();
  expect(box.textContent).toContain('Scene 2 of 3');
  expect(box.textContent).toContain('Without: fades');
  await press('Cancel');
  await press('Open');
  await press('Delete');
  expect(sent).toHaveLength(2); // asks once more first
  await press('Delete your work too?');
  expect(sent).toEqual([['POST', '/api/jobs/j1/cancel', null], ['POST', `${AT}/1/open`, null], ['DELETE', `${AT}/1`, null]]);
});

it('only says what it needs where EffectCraft isn’t', async () => {
  answers['/api/effectcraft'] = { ready: false };
  await open();
  expect(box.textContent).toContain('has to be installed');
  expect(button('Open in EffectCraft')).toBeUndefined();
});
