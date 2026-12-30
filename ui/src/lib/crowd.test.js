import { afterEach, beforeEach, expect, it } from 'vitest';
import { cheerFor, onRise, rise, watching } from './crowd.js';

let seen; let off;
beforeEach(() => { localStorage.clear(); seen = []; off = onRise((m) => seen.push(m)); });
afterEach(() => off());

const at = (h) => { const d = new Date(Date.now() - h * 3600000); return new Date(d - d.getTimezoneOffset() * 60000).toISOString().slice(0, 19); };
const made = (id, title, h = 1) => ({ id, kind: 'timeline_render', status: 'done', title: `Render ${title}`, payload: { timeline_id: id }, updated_at: at(h) });

it('comes up when a movie starts being made', () => {
  rise({ mood: 'sit' });
  expect(seen).toEqual([{ mood: 'sit' }]);
});

it('cheers once for a movie, with the way to it', () => {
  const jobs = [made('t1', 'Took')];
  cheerFor(jobs);
  cheerFor(jobs);
  expect(seen).toEqual([{ mood: 'cheer', line: 'Took is ready', to: '/cuts/t1' }]);
  cheerFor([made('t2', 'Stag', 0), ...jobs]);
  expect(seen[1].line).toBe('Stag is ready');
});

it('says nothing on the page of the movie itself', () => {
  const stop = watching('t1');
  cheerFor([made('t1', 'Took')]);
  stop();
  expect(seen).toEqual([{ mood: 'cheer' }]);
});

it('only says it when it was done before FansCut was opened', () => {
  const stop = watching('t2');
  cheerFor([made('t1', 'Took')], true);
  cheerFor([made('t2', 'Stag', 0), made('t1', 'Took')], true);
  stop();
  expect(seen).toEqual([{ mood: 'line', line: 'Took is ready', to: '/cuts/t1' }]);
});

it('goes to My cuts when there are more', () => {
  cheerFor([made('t1', 'Took'), made('t2', 'Stag', 2)]);
  expect(seen).toEqual([{ mood: 'cheer', line: 'Took and Stag are ready', to: '/' }]);
});
