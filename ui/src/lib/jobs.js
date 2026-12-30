// @ts-check
// What the pages share about jobs: their names, how long they still take, and which made a movie.
export const GOING = ['queued', 'running'];

// The job's subject without the verb the server puts in front ("Render X" -> "X").
export const jobTitle = (j) => j.title.replace(/^Add (.+) to Plex$/, '$1').replace(/^Open (.+) in EffectCraft$/, '$1')
  .replace(/^(Render|Sync|Index scenes of|Measure signals of|Tag|Search|Prepare) /, '').replace(/ · fast 1080p$/, '');

// "39 minutes", "1 h 05 min", "a minute"
export function longTime(seconds) {
  const m = Math.max(1, Math.round(seconds / 60));
  if (m < 60) return m === 1 ? 'a minute' : `${m} minutes`;
  return `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, '0')} min`;
}

// Seconds left of a job. `first` is the progress this page saw first ({t, p}); until that says
// something, it goes by how long the whole should take (`all`, seconds).
export function secondsLeft(first, now, p, all) {
  const dt = first ? (now - first.t) / 1000 : 0;
  const dp = first ? p - first.p : 0;
  if (dt >= 60 && dp >= 0.02) return (dt / dp) * (1 - p);
  return all ? all * (1 - p) : null;
}

const RENDERS = ['timeline_render', 'render'];

// The movie a finished job made: {id, title, to}, or null when it made none.
export function movieOf(job) {
  const p = job.payload || {};
  if (job.kind === 'timeline_render' && p.timeline_id) return { id: p.timeline_id, title: jobTitle(job), to: `/cuts/${encodeURIComponent(p.timeline_id)}` };
  if (['virtual_prepare', 'virtual_plex'].includes(job.kind) && p.virtual_id) return { id: p.virtual_id, title: jobTitle(job), to: `/virtual/${encodeURIComponent(p.virtual_id)}` };
  if (RENDERS.includes(job.kind)) return { id: job.id, title: jobTitle(job), to: '/jobs' };
  return null;
}

const stamp = (j) => String(j.updated_at || j.created_at || '');
const WEEK = 7 * 86400000;

// The movies finished since `seen` (the newest finish that was cheered for, '' = never), newest
// first, and what to remember. A movie that is still going into Plex is not done yet, one
// finished over a week ago is no news, and a virtual movie is prepared again after every change,
// so only its first time counts.
export function finished(jobs, seen, now = Date.now()) {
  const busy = new Set(jobs.filter((j) => GOING.includes(j.status)).map((j) => movieOf(j)?.id).filter(Boolean));
  const before = new Set(jobs.filter((j) => j.status === 'done' && j.kind.startsWith('virtual_') && stamp(j) <= seen)
    .map((j) => movieOf(j)?.id).filter(Boolean));
  const movies = new Map();
  let newest = seen;
  for (const j of [...jobs].sort((a, b) => stamp(b).localeCompare(stamp(a)))) {
    const m = j.status === 'done' ? movieOf(j) : null;
    if (!m || busy.has(m.id) || stamp(j) <= seen) continue;
    if (stamp(j) > newest) newest = stamp(j);
    if (!movies.has(m.id) && !before.has(m.id) && now - new Date(stamp(j)).getTime() < WEEK) movies.set(m.id, m);
  }
  return { movies: [...movies.values()], seen: newest };
}

// "Took is ready", "Took and Stag are ready", "Took and 2 more are ready"
export function readyLine(movies) {
  const [a, b] = movies;
  if (movies.length === 1) return `${a.title} is ready`;
  return `${a.title} and ${movies.length === 2 ? b.title : `${movies.length - 1} more`} are ready`;
}
