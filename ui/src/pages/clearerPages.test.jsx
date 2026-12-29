import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { MemoryRouter, Route, Routes } from 'react-router';
import { resetStore } from '../lib/store.js';
import { Build } from './Build.jsx';
import { BuildBand } from './CutDetail.jsx';
import { audioSummary } from './Episode.jsx';
import { Health } from './Health.jsx';
import { NewCutPage } from './NewCut.jsx';
import { SeasonPage } from './Season.jsx';
import { ShowPage } from './Show.jsx';
import { SuggestionPage } from './Suggestion.jsx';

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

let answers; let box; let root;

beforeEach(() => {
  resetStore();
  answers = {};
  vi.stubGlobal('fetch', vi.fn(async (url) => {
    const found = answers[decodeURIComponent(String(url).split('?')[0])];
    return new Response(JSON.stringify(found ?? { detail: 'not here' }), { status: found ? 200 : 404, headers: { 'Content-Type': 'application/json' } });
  }));
  box = document.createElement('div');
  document.body.append(box);
});
afterEach(async () => { await act(async () => root?.unmount()); box.remove(); vi.unstubAllGlobals(); });

const settle = () => act(async () => { for (let i = 0; i < 12; i += 1) await new Promise((r) => { setTimeout(r, 0); }); });
async function open(at, path, element) {
  root = createRoot(box);
  await act(async () => root.render(<MemoryRouter initialEntries={[at]}><Routes><Route path={path} element={element} /></Routes></MemoryRouter>));
  await settle();
}
const buttons = () => [...box.querySelectorAll('button')].map((b) => b.textContent.trim());
async function type(input, value) {
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(input, value);
    input.dispatchEvent(new Event('input', { bubbles: true }));
  });
  await settle();
}

const seg = { src: 'LT', start: 1, end: 3 };
const doc = { title: 'Low Tide', sources: { LT: { note: 'LT' } }, parts: [{ title: 'Low Tide', segments: [seg] }] };

it('says a movie is made when its file is there, though no job says so', async () => {
  answers['/api/cuts/made'] = { ids: ['t1'] };
  const tl = { doc, missing: [], updated_at: '2026-12-28T10:00:00' };
  const band = (id) => <BuildBand id={id} tl={tl} report={{ sources: { LT: { boundaries: [] } } }} segs={[seg]} total={2} jobs={{ render: null, sync: null, reload: () => {} }} plex={false} onSynced={() => {}} />;
  await open('/', '/', band('t1'));
  expect(box.textContent).toContain('Built.');
  expect(buttons()).toEqual(['Build again']);
  await act(async () => root.unmount());
  await open('/', '/', band('t2'));
  expect(box.textContent).toContain('This is a preview.');
});

it('names the films on the build page, and offers to build a made movie again', async () => {
  Object.assign(answers, {
    '/api/timelines/t1': { doc, missing: [] },
    '/api/timelines/t1/sync': { synced: true, sources: { LT: { matched: true, boundaries: [] } } },
    '/api/timelines/t1/render': { parts: [{ part: 1, mode: 'encode', runtime: 2, output: '/out/Low Tide.mkv', segments: [] }], runtime: 2 },
    '/api/cuts/t1/films': { films: [{ src: 'LT', title: 'Harbor Lights' }] },
    '/api/cuts/made': { ids: ['t1'] },
    '/api/settings': {}, '/api/jobs': { jobs: [] },
  });
  await open('/cuts/t1/build', '/cuts/:id/build', <Build />);
  expect(box.querySelector('.copy').textContent).toContain('Harbor Lights');
  expect(box.textContent).toContain('This movie is made already');
  expect(buttons()).toContain('Build again');
});

const finding = (over) => ({ check: 'mismatch', severity: 'warn', file: '', files: [], title: 'Harbor Lights', message: 'Two frame sizes', fix: '', ref: null, items: [], ...over });
const unread = finding({ check: 'incomplete', severity: 'error', title: 'Low Tide', file: '/films/Low Tide.mkv', message: 'It stops early' });

it('puts broken files first and folds the rest away', async () => {
  answers['/api/library/check/last'] = {
    summary: {}, renames: [],
    findings: [...Array.from({ length: 60 }, (_, i) => finding({ title: `Reef ${i}` })), unread],
  };
  await open('/health', '/health', <Health />);
  expect(box.querySelector('h2').textContent).toBe('1 to fix');
  expect([...box.querySelectorAll('.finding h3')].map((h) => h.textContent)).toEqual(['Low Tide Broken?']);
  const fold = box.querySelector('details');
  expect(fold.querySelector('summary').textContent).toBe('Films that differ 60');
  await act(async () => { fold.open = true; fold.dispatchEvent(new Event('toggle')); });
  await settle();
  expect(fold.querySelectorAll('.finding')).toHaveLength(50);
  await act(async () => [...fold.querySelectorAll('button')].find((b) => b.textContent === 'Show 10 more').click());
  expect(fold.querySelectorAll('.finding')).toHaveLength(60);

  await type(box.querySelector('.search input'), 'reef 7');
  expect(box.querySelector('h2').textContent).toBe('Nothing is broken');
  expect(box.querySelector('summary .n').textContent).toBe('1');
  await type(box.querySelector('.search input'), 'nothing like it');
  expect(box.querySelector('h2').textContent).toBe('Nothing here matches');
});

it('drops an old "can’t be reached" once that source answers again', async () => {
  const down = finding({ check: 'missing', severity: 'error', title: 'sonarr', message: 'sonarr unreachable: it said no' });
  answers['/api/library/check/last'] = { summary: {}, renames: [], findings: [down] };
  answers['/api/library/series'] = { series: [], errors: { sonarr: 'it said no' } };
  answers['/api/library/movies'] = { movies: [], errors: {} };
  await open('/health', '/health', <Health />);
  expect(box.textContent).toContain('sonarr unreachable');
  await act(async () => root.unmount());
  resetStore();
  answers['/api/library/series'] = { series: [], errors: {} };
  await open('/health', '/health', <Health />);
  expect(box.textContent).not.toContain('sonarr unreachable');
  expect(box.querySelector('h2').textContent).toBe('Nothing is broken');
});

it('finds films by name for a new cut, and keeps the picked ones', async () => {
  answers['/api/templates'] = { templates: [{ id: 'trilogy-merge', label: 'Join films', description: '', needs: 'movies' }] };
  answers['/api/library/movies'] = { movies: [['a', 'Harbor Lights', 2001], ['b', 'Low Tide', 2004], ['c', 'Tide Pool', 2009]].map(([key, title, year]) => ({ key, title, year, on_disk: true })) };
  await open('/new', '/new', <NewCutPage />);
  const shown = () => [...box.querySelectorAll('.nc-films label')].map((l) => l.textContent.trim());
  expect(shown()).toHaveLength(3);
  await act(async () => box.querySelector('.nc-films input').click());
  await type(box.querySelector('.search input'), 'tide 2009');
  expect(shown()).toEqual(['Tide Pool 2009']);
  expect(box.querySelector('ol').textContent).toBe('Harbor Lights');
  await type(box.querySelector('.search input'), 'zebra');
  expect(box.textContent).toContain('No film with that name');
});

const episode = (id, season, over = {}) => ({ id, season, title: id, include: true, has_file: true, duration: 1200, label: 'unknown', ...over });
const base = '/api/series/folder:Harbor Lights';

it('shows canon and filler only for a show that has them', async () => {
  const view = (episodes, matches = []) => ({ series: { key: 'folder:Harbor Lights', title: 'Harbor Lights' }, settings: { preset: 'canon_only' }, episodes, matches });
  answers[`${base}/cut`] = { segments: [], skipped_episodes: [], totals: {} };
  answers[`${base}/episodes`] = view([episode('S01E01', 1)]);
  const at = ['/series/folder%3AHarbor%20Lights/season/1', '/series/:key/season/:season', <SeasonPage key="s" />];
  await open(...at);
  expect(box.textContent).toContain('S01E01');
  expect(box.textContent).not.toContain('Canon only');
  expect([...box.querySelectorAll('th')].map((h) => h.textContent)).not.toContain('Label');
  for (const known of [view([episode('S01E01', 1)], [{ season: -1 }]), view([episode('S01E01', 1, { label: 'filler' })])]) {
    await act(async () => root.unmount());
    resetStore();
    answers[`${base}/episodes`] = known;
    await open(...at);
    expect(box.textContent).toContain('Canon only');
    expect([...box.querySelectorAll('th')].map((h) => h.textContent)).toContain('Label');
  }
});

it('shows a season with a picture from its first episode on disk', async () => {
  answers[`${base}/episodes`] = {
    series: { key: 'folder:Harbor Lights', title: 'Harbor Lights' }, matches: [],
    episodes: [episode('S01E01', 1, { has_file: false }), episode('S01E02', 1), episode('S02E01', 2, { has_file: false })],
  };
  await open('/series/folder%3AHarbor%20Lights', '/series/:key', <ShowPage />);
  const pics = [...box.querySelectorAll('.season-pic')];
  expect(pics[0].querySelector('img').getAttribute('src')).toBe('/api/series/folder%3AHarbor%20Lights/episodes/S01E02/frame?t=396');
  expect(pics[1].querySelector('img')).toBeNull();
  await act(async () => pics[0].querySelector('img').dispatchEvent(new Event('error')));
  expect(pics[0].querySelector('img')).toBeNull();
  expect(pics[0].textContent).toBe('Season 1');
});

it('does not say there is no English track when it can’t know', () => {
  const sound = (...languages) => audioSummary({ audio_tracks: languages.map((language) => ({ language })) });
  expect(sound('und').text).toBe('Unknown language.');
  expect(sound('jpn', null).text).toBe('Japanese and Unknown language.');
  expect(sound('jpn').text).toBe('Japanese. No English track.');
  expect(sound('jpn', 'eng').text).toBe('Japanese and English.');
});

it('joins a series from its idea without a new file, or opens the one there is', async () => {
  const idea = {
    id: 'merge:tmdb-77', kind: 'collection_merge', category: 'Joined films', name: 'Tide Pool', title: 'Tide Pool, as one movie', status: 'ready',
    missing: [], keys: ['a', 'b'], tmdb_ids: [901, 902], art: [], detail: { movies: ['Tide Pool', 'Reef'] },
  };
  answers['/api/suggestions'] = { suggestions: [idea] };
  answers['/api/catalogue'] = { cuts: [] };
  answers['/api/cuts'] = { cuts: [] };
  const at = ['/discover/merge%3Atmdb-77', '/discover/:id', <SuggestionPage key="i" />];
  await open(...at);
  expect(box.querySelector('h1').textContent).toBe('Tide Pool');
  expect(buttons()).toEqual(['Join into one movie', 'Build one big file']);
  await act(async () => root.unmount());
  resetStore();
  answers['/api/cuts'] = { cuts: [
    { kind: 'virtual', id: 'v1', title: 'Tide Pool', tmdb_ids: [901, 902], films: ['a', 'b'] },
    { kind: 'timeline', id: 'c1', title: 'Tide Pool — merged', tmdb_ids: [901, 902], parts: 1 },
  ] };
  await open(...at);
  expect(buttons()).not.toContain('Join into one movie');
  const links = [...box.querySelectorAll('a.btn')].map((a) => a.textContent);
  expect(links.slice(0, 2)).toEqual(['Open as one movie', 'Open your cut']);
});
