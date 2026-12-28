import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { MemoryRouter } from 'react-router';
import { resetStore } from '../lib/store.js';
import { ProgramRows } from '../pages/settings/parts.jsx';
import { NeedsFFmpeg } from '../pages/Start.jsx';
import { MissingPrograms } from './Tools.jsx';

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const program = (id, over = {}) => ({ id, name: { ffmpeg: 'FFmpeg', rclone: 'rclone', winfsp: 'WinFsp', fuse: 'FUSE' }[id], about: `What ${id} does`,
  home: `https://example.org/${id}`, terms: 'Free and open', size: 32e6, auto: true, why: '', asks: false, command: `install ${id}`,
  found: false, at: null, ours: false, restart: false, job: null, ...over });

let programs; let sent; let status; let box; let root;

beforeEach(() => {
  resetStore();
  sent = []; status = 200;
  vi.stubGlobal('fetch', vi.fn(async (url, init = {}) => {
    sent.push(`${init.method || 'GET'} ${url}`);
    if (init.method === 'POST') programs = programs.map((p) => (url.endsWith(p.id) ? { ...p, job: { id: 'j', status: 'running', progress: 0.5, message: '16 of 32 MB' } } : p));
    return new Response(JSON.stringify(status === 200 ? { programs } : { detail: 'broken' }), { status, headers: { 'Content-Type': 'application/json' } });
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
const show = async (ui) => {
  root = createRoot(box);
  await act(async () => root.render(<MemoryRouter>{ui}</MemoryRouter>));
  await settle();
};
const button = (text) => [...box.querySelectorAll('button')].find((b) => b.textContent === text);
const press = async (text) => { await act(async () => button(text).click()); await settle(); };

it('gets one with a button and shows how far it is', async () => {
  programs = [program('ffmpeg', { found: true, at: 'C:\\tools\\ffmpeg.exe' }), program('rclone')];
  await show(<ProgramRows />);
  expect(box.textContent).toContain('C:\\tools\\ffmpeg.exe');
  expect(box.textContent).not.toContain('install rclone'); // the way by hand is for when the button is no help
  expect(button('Get it, 32 MB').getAttribute('aria-label')).toBe('Get it, 32 MB: rclone');
  await press('Get it, 32 MB');
  expect(sent).toContain('POST /api/programs/rclone');
  expect(box.querySelector('[role=status]').textContent).toContain('16 of 32 MB');
  expect(button('Get it, 32 MB')).toBeFalsy();
});

it('says what went wrong, with another way to do it', async () => {
  programs = [program('rclone', { job: { id: 'j', status: 'failed', progress: 0.2, message: 'rclone could not be downloaded' } })];
  await show(<ProgramRows />);
  expect(box.textContent).toContain('rclone could not be downloaded');
  expect(box.querySelector('code').textContent).toBe('install rclone');
  expect(button('Get it, 32 MB')).toBeTruthy();
});

it('says that Windows asks, and where the question comes up', async () => {
  programs = [program('winfsp', { asks: true })];
  await show(<ProgramRows />);
  expect(box.textContent).toContain('on the computer that runs FansCut');
});

it('tells the ones it got from the ones you installed', async () => {
  programs = [program('rclone', { found: true, ours: true, at: '/data/rclone' }), program('winfsp', { found: true, restart: true })];
  await show(<ProgramRows />);
  expect(box.textContent).toContain('Ready, downloaded by FansCut');
  expect(box.textContent).toContain('Restart this computer to use it');
});

it('has the page or the command where FansCut has no file', async () => {
  programs = [program('ffmpeg', { auto: false }), program('fuse', { auto: false, command: '' }),
    program('rclone', { auto: false, why: 'config.yaml says where it is' })];
  await show(<ProgramRows />);
  expect(button('Get it, 32 MB')).toBeFalsy();
  expect([...box.querySelectorAll('code')].map((c) => c.textContent)).toEqual(['install ffmpeg']);
  expect(box.querySelector('a[href="https://example.org/fuse"]').textContent).toBe('Open the page of FUSE');
  expect(box.textContent).toContain('config.yaml says where it is');
});

it('says when it can’t look', async () => {
  programs = []; status = 500;
  await show(<ProgramRows />);
  expect(box.textContent).toContain('broken');
});

it('goes on by itself once all that Plex needs are there', async () => {
  const done = vi.fn();
  programs = [program('ffmpeg'), program('rclone'), program('winfsp', { found: true })];
  await show(<MissingPrograms ids={['rclone', 'winfsp']} onDone={done} />);
  expect(box.querySelectorAll('li')).toHaveLength(1); // FFmpeg is not for Plex
  expect(button('I installed it')).toBeFalsy();
  await press('Get it, 32 MB');
  expect(done).not.toHaveBeenCalled();
  programs = programs.map((p) => ({ ...p, found: p.id !== 'ffmpeg', job: null }));
  await vi.waitFor(async () => { await settle(); expect(done).toHaveBeenCalledTimes(1); }, { timeout: 4000 });
});

it('asks for FFmpeg only where it is missing', async () => {
  programs = [program('ffmpeg', { found: true })];
  await show(<NeedsFFmpeg />);
  expect(box.textContent).toBe('');
  await act(async () => root.unmount());
  resetStore();
  programs = [program('ffmpeg')];
  await show(<NeedsFFmpeg />);
  expect(box.querySelector('h2').textContent).toBe('FansCut needs FFmpeg');
  expect(button('Get it, 32 MB').className).toContain('btn-primary');
});
