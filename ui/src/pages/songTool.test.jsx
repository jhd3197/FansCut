import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router';
import { resetStore } from '../lib/store.js';
import { TimelineEdit } from './TimelineEdit.jsx';

// The editor's "Scenes over a sound", clicked through like a person would.
const doc = () => ({
  schema: 2, title: 'Tide song',
  sources: { TIDE: { duration: 146 }, REEF: { duration: 105 } },
  parts: [{ title: 'Part 1', segments: [{ src: 'REEF', start: 20, end: 26 }] }],
});
let saved;

beforeEach(() => {
  resetStore();
  saved = null;
  URL.createObjectURL = vi.fn(() => 'blob:clip');
  URL.revokeObjectURL = vi.fn();
  vi.stubGlobal('fetch', vi.fn(async (url, init = {}) => {
    const path = String(url);
    const method = init.method || 'GET';
    if (method !== 'GET' && init.body) saved = JSON.parse(init.body);
    if (path.includes('/preview?')) return new Response('clip');
    const body = path.endsWith('/timelines/t1') ? { id: 't1', doc: doc(), missing: [] } : {};
    return new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } });
  }));
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const field = (label, value) => {
  const el = screen.getByLabelText(label);
  fireEvent.change(el, { target: { value } });
  fireEvent.blur(el);
};
const click = (name) => fireEvent.click(screen.getAllByRole('button', { name })[0]);
const open = async () => {
  render(<MemoryRouter initialEntries={['/cuts/t1/advanced']}><Routes><Route path="/cuts/:id/advanced" element={<TimelineEdit />} /></Routes></MemoryRouter>);
  fireEvent.click(await screen.findByText('Scenes over a sound'));
  fireEvent.change(screen.getByLabelText('Sound from'), { target: { value: 'TIDE' } });
  field('Sound starts', '1:06');
  field('Sound ends', '2:25');
};
const song = () => saved.parts[1].segments;

describe('Scenes over a sound', () => {
  it('lays a scene over a song and leaves the song whole', async () => {
    await open();
    click('Use this sound');
    fireEvent.change(screen.getByLabelText('Scene from'), { target: { value: 'REEF' } });
    field('Scene moment', '25.9');
    field('Place in the sound', '10');
    field('Scene seconds', '5');
    fireEvent.change(screen.getByLabelText('Scene description'), { target: { value: 'The gold' } });
    click('Lay it over the sound');
    expect(screen.getByLabelText('Place in the sound').value).toBe('0:15.0'); // the next one goes on from there
    click('Save');
    await waitFor(() => expect(saved).toBeTruthy());
    expect(song()).toEqual([
      { src: 'TIDE', start: 66, end: 76, audio: { fade_in: 1 } },
      { src: 'REEF', start: 25.9, end: 30.9, desc: 'The gold', audio: { src: 'TIDE', start: 76 } },
      { src: 'TIDE', start: 81, end: 145, audio: { fade_out: 2 } },
    ]);
  });

  it('says so when the sound would end before it starts', async () => {
    await open();
    field('Sound ends', '1:00');
    expect(screen.getByRole('alert').textContent).toMatch(/end after it starts/);
    expect(screen.getByRole('button', { name: 'Use this sound' }).disabled).toBe(true);
  });

  it('gives the sound its own picture back when a scene is taken off', async () => {
    await open();
    click('Use this sound');
    field('Place in the sound', '10');
    click('Lay it over the sound');
    fireEvent.click(screen.getByTitle(/^3\. REEF/));
    click('Take it off the sound');
    click('Save');
    await waitFor(() => expect(saved).toBeTruthy());
    expect(song()).toEqual([{ src: 'TIDE', start: 66, end: 145, audio: { fade_in: 1, fade_out: 2 } }]);
  });

  it('stops playing when the cut changes under it', async () => {
    const sound = { connect: vi.fn(), start: vi.fn(), gain: { setValueAtTime: vi.fn(), linearRampToValueAtTime: vi.fn() } };
    const close = vi.fn();
    vi.stubGlobal('AudioContext', class {
      constructor() { Object.assign(this, { state: 'running', currentTime: 0, close }); }
      async decodeAudioData() { return {}; }
      createGain() { return sound; }
      createBufferSource() { return sound; }
    });
    HTMLMediaElement.prototype.play = vi.fn(async () => {});
    HTMLMediaElement.prototype.pause = vi.fn();
    await open();
    click('Use this sound');
    click('▶ Play it');
    await waitFor(() => expect(screen.getByRole('button', { name: 'Next scene starts here' }).disabled).toBe(false));
    expect(sound.start).toHaveBeenCalled();
    click('Delete part');
    expect(screen.queryByRole('button', { name: 'Next scene starts here' })).toBeNull();
    expect(close).toHaveBeenCalled();
    expect(screen.getByLabelText('Sound from')).toBeTruthy(); // the panel asks for a sound again
  });
});
