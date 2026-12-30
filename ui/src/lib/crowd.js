// @ts-check
// The popcorn crowd. It comes up when a movie starts being made, and cheers when one is done:
// also for a movie an AI made. One that finished while FansCut was closed gets a line and no crowd.
import { finished, readyLine } from './jobs.js';

const KEY = 'fanscut.cheered';
const listeners = new Set();

/** @param {{mood: 'sit' | 'cheer' | 'line', line?: string, to?: string}} moment */
export function rise(moment) { listeners.forEach((fn) => fn(moment)); }
export function onRise(fn) { listeners.add(fn); return () => { listeners.delete(fn); }; }

// The movie whose page is open: that page says itself that it is done, so the crowd only cheers.
let shown = null;
/** @param {string | null} id */
export function watching(id) {
  shown = id;
  return () => { if (shown === id) shown = null; };
}

const read = () => { try { return localStorage.getItem(KEY) || ''; } catch { return ''; } };
const write = (v) => { try { localStorage.setItem(KEY, v); } catch { /* a private window: it cheers again next time */ } };

// Cheers once for what these jobs finished since the last cheer. `opened`: FansCut was opened just
// now, so nobody was waiting for it.
export function cheerFor(jobs, opened = false) {
  const was = read();
  const { movies, seen } = finished(jobs, was);
  if (seen !== was) write(seen);
  const alone = movies.length === 1 && movies[0].id === shown;
  if (alone && !opened) rise({ mood: 'cheer' });
  else if (movies.length && !alone) rise({ mood: opened ? 'line' : 'cheer', line: readyLine(movies), to: movies.length === 1 ? movies[0].to : '/' });
  return movies.length;
}
