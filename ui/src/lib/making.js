// @ts-check
// How far a cut is on its way to a movie, from its films (GET /cuts/look, /cuts/{id}/films) and
// the jobs that make it.
import { GOING } from './jobs.js';

export const FILM_COLOURS = ['#EBA73A', '#46BDA2', '#E98563', '#8FB8F0', '#D9C36A', '#C79BE0', '#7FCF7A', '#F0A0B8'];

// The page of a cut on GitHub before it is added, or of an extra in its repo.
export const offerPage = (repo, extra) => `/discover/${encodeURIComponent(`repo:${repo.replace('https://github.com/', '')}`)}${extra ? `?extra=${encodeURIComponent(extra)}` : ''}`;

const stamp = (s) => String(s || '').slice(0, 19);

// The newest jobs of cut `tid`, and which one makes it now.
export function jobsOf(jobs, tid) {
  const mine = tid ? jobs.filter((j) => j.payload?.timeline_id === tid) : [];
  const newest = (kind) => mine.find((j) => j.kind === kind) || null;
  const sync = newest('timeline_sync');
  const render = newest('timeline_render');
  const plex = newest('cut_plex');
  const now = [sync, render].find((j) => j?.status === 'running') || [sync, render].find((j) => j && GOING.includes(j.status)) || null;
  return { sync, render, plex, now };
}

// 'making' | 'done' | 'failed' | 'missing' | 'ready'. `updated`: when the cut last changed; a
// movie from before that is an old one. `made`: where a finished one is, whoever made it.
export function stepOf(view, { sync, render, now }) {
  if (now) return 'making';
  const fresh = (j) => j && stamp(j.updated_at) >= stamp(view.updated);
  if (view.made || (fresh(render) && render.status === 'done')) return 'done';
  if (view.films.some((f) => !f.have && !f.optional)) return 'missing';
  const last = [render, sync].filter(fresh).sort((a, b) => stamp(b.updated_at).localeCompare(stamp(a.updated_at)))[0];
  return last?.status === 'failed' ? 'failed' : 'ready';
}

// What it is doing now, in a sentence. `what`: a cut is made from films, or from episodes.
export function stageOf(now, others, what = 'film') {
  if (now.status === 'queued') return others ? 'It starts when the job before it is done.' : 'Starting.';
  if (now.kind === 'timeline_sync' || (now.phase?.i || 1) === 1) return `Lining up your ${what}s.`;
  return now.phase.i >= 4 ? 'Nearly there.' : 'Making the movie.';
}

// One film's stretches as an SVG path in a 1000 x 10 box. `made`: only what the movie has by
// then (0 to 1 of the whole movie).
export function bandPath(film, runtime, made = 1) {
  const per = film.length / (runtime || 1); // thousandths of the film to thousandths of the movie
  return film.bands.map(([a, b, at]) => {
    const long = (b - a) * per;
    const part = long ? Math.min(1, Math.max(0, (made * 1000 - at) / long)) : 0;
    if (!part) return '';
    const w = Math.max(1.5, (b - a) * part); // a short scene stays visible
    return `M${a} 0h${+w.toFixed(1)}v10h-${+w.toFixed(1)}z`;
  }).join('');
}

// The title fills the page when it is short.
export const titleSize = (title) => (title.length <= 6 ? 'xl' : title.length <= 16 ? 'l' : 'm');
