import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { MemoryRouter, Route, Routes } from 'react-router';
import { resetStore } from '../lib/store.js';
import { AskAI } from './AskAI.jsx';

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const answers = {
  '/api/library/movies': { movies: [{ key: 'm1', title: 'Tide Pool', year: 2001, on_disk: true }, { key: 'm2', title: 'Reef', on_disk: false }] },
  '/api/cuts': { cuts: [{ id: 'c1', title: 'Low Water' }] },
  '/api/auth/status': { auth: 'none', role: 'admin' },
};
let box; let root; let copied;

beforeEach(() => {
  resetStore();
  copied = [];
  vi.stubGlobal('fetch', vi.fn(async (url) => new Response(JSON.stringify(answers[String(url)] ?? {}), { status: answers[String(url)] ? 200 : 404, headers: { 'Content-Type': 'application/json' } })));
  Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText: async (t) => { copied.push(t); } } });
  box = document.createElement('div');
  document.body.append(box);
});
afterEach(async () => {
  await act(async () => root?.unmount());
  box.remove();
  vi.unstubAllGlobals();
});

const settle = () => act(async () => { for (let i = 0; i < 6; i += 1) await new Promise((r) => { setTimeout(r, 0); }); });
async function open(at) {
  root = createRoot(box);
  await act(async () => root.render(<MemoryRouter initialEntries={[at]}><Routes><Route path="/ask-ai" element={<AskAI />} /></Routes></MemoryRouter>));
  await settle();
}
const prompt = () => box.querySelector('textarea').value;

it('copies the prompt for the chosen idea and film', async () => {
  await open('/ask-ai?film=m1');
  expect(prompt()).toContain('a teaser');
  expect(prompt()).toContain('The film is Tide Pool (2001). Its key is m1');
  expect([...box.querySelectorAll('option')].map((o) => o.textContent)).toEqual(['Let it ask me', 'Tide Pool (2001)']);
  await act(async () => box.querySelectorAll('input[type=radio]')[2].click());
  expect(prompt()).toContain('the story of one character');
  await act(async () => [...box.querySelectorAll('button')].find((b) => b.textContent === 'Copy the prompt').click());
  expect(copied).toEqual([prompt()]);
  expect(box.querySelector('[role=status]').textContent).toBe('Copied');
});

it('starts from a cut', async () => {
  await open('/ask-ai?cut=c1');
  expect(box.querySelector('select')).toBeNull();
  expect(prompt()).toContain('Start from my cut "Low Water" (id c1)');
});
