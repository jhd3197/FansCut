// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest';
import { subscribeToasts } from '../lib/toast.js';
import { saveForEditor } from './CutDetail.jsx';

let said = [];
const off = subscribeToasts((items) => { said = items.map((t) => [t.text, t.ok]); });
afterEach(() => { off(); vi.unstubAllGlobals(); vi.restoreAllMocks(); });

const answer = (status, body) => vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } })));

it('saves the file and says what it leaves out, or why it could not', async () => {
  const saved = [];
  URL.createObjectURL = vi.fn(() => 'blob:x');
  URL.revokeObjectURL = vi.fn();
  vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function click() { saved.push(this.download); });
  answer(200, { name: 'Low Tide.fcpxml', text: '<fcpxml/>', left_out: ['colour', 'titles'] });
  await saveForEditor('t1');
  expect(saved).toEqual(['Low Tide.fcpxml']);
  expect(said.at(-1)).toEqual(['Saved. Open it in EffectCraft, DaVinci Resolve or Final Cut Pro. It leaves out: colour, titles.', true]);
  answer(400, { detail: 'S01E02 has no file in this library' });
  await saveForEditor('t1');
  expect(saved).toHaveLength(1);
  expect(said.at(-1)).toEqual(['S01E02 has no file in this library', false]);
});
