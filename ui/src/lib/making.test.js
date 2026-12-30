import { expect, it } from 'vitest';
import { bandPath, jobsOf, offerPage, stageOf, stepOf } from './making.js';

const view = { updated: '2026-12-28T10:00:00', films: [{ src: 'A', have: true }, { src: 'B', have: true }] };
const job = (kind, status, at = '11:00:00', id = 't1') => ({ kind, status, payload: { timeline_id: id }, updated_at: `2026-12-28T${at}` });
const step = (jobs, v = view) => stepOf(v, jobsOf(jobs, 't1'));

it('says where a cut is on its way to a movie', () => {
  expect(step([])).toBe('ready');
  expect(step([job('timeline_render', 'queued'), job('timeline_sync', 'running')])).toBe('making');
  expect(step([job('timeline_render', 'done')])).toBe('done');
  expect(step([job('timeline_render', 'failed')])).toBe('failed');
  expect(step([job('timeline_render', 'done', '09:00:00')])).toBe('ready'); // the cut changed since
  expect(step([job('timeline_render', 'done', '11:00:00', 'other')])).toBe('ready');
});

it('knows a movie that was made some other way', () => {
  const there = { ...view, made: 'C:\\out\\Tide' };
  expect(step([], there)).toBe('done');
  expect(step([job('timeline_render', 'cancelled')], there)).toBe('done');
  expect(step([job('timeline_render', 'running')], there)).toBe('making');
});

it('asks for the films that are missing, but not for the optional ones', () => {
  const miss = (x) => ({ ...view, films: [view.films[0], { src: 'B', have: false, ...x }] });
  expect(step([], miss({}))).toBe('missing');
  expect(step([], miss({ optional: true }))).toBe('ready');
  expect(step([job('timeline_render', 'done')], miss({}))).toBe('done'); // the movie is there
});

it('says what it is doing', () => {
  expect(stageOf({ status: 'queued' }, true)).toMatch(/before it/);
  expect(stageOf({ status: 'running', kind: 'timeline_sync' })).toBe('Lining up your films.');
  expect(stageOf({ status: 'running', kind: 'timeline_sync' }, false, 'episode')).toBe('Lining up your episodes.');
  expect(stageOf({ status: 'running', kind: 'timeline_render', phase: { i: 3 } })).toBe('Making the movie.');
});

it('knows the page of a cut that is not added yet', () => {
  expect(offerPage('https://github.com/me/tide')).toBe('/discover/repo%3Ame%2Ftide');
  expect(offerPage('https://github.com/me/tide', 'cuts/two.cut.json')).toBe('/discover/repo%3Ame%2Ftide?extra=cuts%2Ftwo.cut.json');
});

it('draws what a film gives, up to where the movie is', () => {
  // half of a 100 s film, the first 50 s of a 100 s movie
  const film = { length: 100, bands: [[0, 500, 0]] };
  expect(bandPath(film, 100)).toBe('M0 0h500v10h-500z');
  expect(bandPath(film, 100, 0.25)).toBe('M0 0h250v10h-250z');
  expect(bandPath(film, 100, 0)).toBe('');
});
