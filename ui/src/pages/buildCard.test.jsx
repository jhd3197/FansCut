import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { CardRow } from './Build.jsx';

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

let box; let root;
beforeEach(() => { box = document.createElement('div'); document.body.append(box); root = createRoot(box); });
afterEach(async () => { await act(async () => root.unmount()); box.remove(); });

const est = { best: { seconds: 86400 }, fast: { seconds: 38000 }, card: { best: 8600, fast: 7600 } };
const show = (props) => act(async () => root.render(<ul><CardRow settings={{ ffmpeg: { nvenc: false } }} est={est} quality="best" {...props} /></ul>));

it('says what the graphics card saves, for the chosen quality, and turns it on', async () => {
  const use = vi.fn();
  await show({ use });
  expect(box.textContent).toContain('in about 2 h 25 min instead of about 24 h.');
  await act(async () => box.querySelector('button').click());
  expect(use).toHaveBeenCalledOnce();
  await show({ use, quality: 'fast' });
  expect(box.textContent).toContain('in about 2 h 5 min instead of about 10 h 35 min.');
});

it('offers nothing without a card that works, or when it saves nothing', async () => {
  await show({ est: { ...est, card: null } });
  expect(box.textContent).toBe('');
  await show({ est: null });
  expect(box.textContent).toBe('');
  await show({ est: { best: { seconds: 60 }, fast: null, card: { best: 20, fast: null } } });
  expect(box.textContent).toBe('');
});

it('says so when it is on, and when the environment decides', async () => {
  await show({ settings: { ffmpeg: { nvenc: true } } });
  expect(box.textContent).toBe('OnYour graphics card makes the picture');
  await show({ settings: { ffmpeg: { nvenc: false }, env_locked: ['ffmpeg.nvenc'] } });
  expect(box.querySelector('button')).toBeNull();
  expect(box.textContent).toContain('turned off by the environment');
});
