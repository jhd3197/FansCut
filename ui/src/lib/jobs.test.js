import { expect, it } from 'vitest';
import { finished, jobTitle, longTime, movieOf, readyLine, secondsLeft } from './jobs.js';

const now = new Date('2026-12-28T12:00:00').getTime();
const job = (kind, status, at, payload = {}, title = 'Render Took') => ({ id: `${kind}-${at}`, kind, status, title, payload, updated_at: `2026-12-${at}` });
const took = { timeline_id: 't1' };

it('names a job after what it makes', () => {
  expect(jobTitle({ title: 'Render Took' })).toBe('Took');
  expect(jobTitle({ title: 'Add Took to Plex' })).toBe('Took');
  expect(movieOf(job('timeline_render', 'done', '28T10:00:00', took))).toEqual({ id: 't1', title: 'Took', to: '/cuts/t1' });
  expect(movieOf(job('timeline_sync', 'done', '28T10:00:00', took))).toBeNull();
});

it('says how long in words', () => {
  expect([longTime(20), longTime(39 * 60), longTime(3900)]).toEqual(['a minute', '39 minutes', '1 h 05 min']);
});

it('goes by the measured pace once there is one, and by the estimate before', () => {
  expect(secondsLeft(null, 0, 0.5, 600)).toBe(300);
  expect(secondsLeft({ t: 0, p: 0.1 }, 30000, 0.2, 600)).toBe(480); // too early to measure
  expect(Math.round(secondsLeft({ t: 0, p: 0.1 }, 120000, 0.3, 600))).toBe(420);
  expect(secondsLeft(null, 0, 0.5, 0)).toBeNull();
});

it('cheers once for a movie, also for one that finished while nobody looked', () => {
  const jobs = [job('timeline_render', 'done', '28T10:00:00', took)];
  const first = finished(jobs, '', now);
  expect(first.movies.map((m) => m.title)).toEqual(['Took']);
  expect(finished(jobs, first.seen, now).movies).toEqual([]);
});

it('waits until the movie is in Plex too', () => {
  const made = job('timeline_render', 'done', '28T10:00:00', took);
  const again = job('timeline_render', 'running', '28T11:00:00', took);
  expect(finished([again, made], '', now)).toEqual({ movies: [], seen: '' });
});

it('keeps quiet about old movies, failed ones and a virtual movie that is prepared again', () => {
  expect(finished([job('timeline_render', 'done', '01T10:00:00', took)], '', now).movies).toEqual([]);
  expect(finished([job('timeline_render', 'failed', '28T10:00:00', took)], '', now).movies).toEqual([]);
  const v = { virtual_id: 'v1' };
  const once = job('virtual_prepare', 'done', '27T10:00:00', v, 'Prepare Tides');
  const twice = job('virtual_prepare', 'done', '28T10:00:00', v, 'Prepare Tides');
  expect(finished([once], '', now).movies.map((m) => m.to)).toEqual(['/virtual/v1']);
  expect(finished([twice, once], '2026-12-27T10:00:00', now).movies).toEqual([]);
});

it('names the movies that are ready', () => {
  const [a, b, c] = ['Took', 'Stag', 'Thaw'].map((title) => ({ title }));
  expect([readyLine([a]), readyLine([a, b]), readyLine([a, b, c])]).toEqual(['Took is ready', 'Took and Stag are ready', 'Took and 2 more are ready']);
});
