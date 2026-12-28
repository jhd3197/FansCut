// @ts-check
// Words and links for cuts shared with the community (fanscut/shares.py).
import { cutTo } from './virtual.js';

const plural = (n, one) => `${n} ${one}${n === 1 ? '' : 's'}`;

// "18 h 37 m", from seconds.
export function lengthOf(seconds) {
  const m = Math.max(1, Math.round(seconds / 60));
  return m < 60 ? `${m} m` : `${Math.floor(m / 60)} h${m % 60 ? ` ${m % 60} m` : ''}`;
}

// "8 films in one", "61 episodes in one", "11 scenes", "Teaser, 36 scenes".
export function whatOf(c) {
  if (c.made === 'scenes') return `${c.teaser ? 'Teaser, ' : ''}${plural(c.count, 'scene')}`;
  return `${plural(c.count, c.sources.some((s) => s.episodes) ? 'episode' : 'film')} in one`;
}

export const sharePath = (kind, id) => `${cutTo({ kind, id })}/share`;
export const communityPath = (id) => `/community/${encodeURIComponent(id)}`;

// The question once a cut is done: [what happened, what sharing it means].
export function askOf(a) {
  const who = a.noun === 'scene' ? 'Anyone who owns the same films' : `Anyone who owns the same ${plural(a.count, a.noun)}`;
  return [`${a.title} ${a.plays ? 'plays in Plex' : 'is built'}.`, `${who} can add it in one press. Your files stay here.`];
}

// Whether a search fits a cut: its name, who shared it, its note, a film in it, or "teaser".
export function fits(c, q) {
  const words = q.trim().toLowerCase().split(/\s+/).filter(Boolean);
  const all = [c.name, c.by, c.note, c.teaser ? 'teaser' : '', ...c.sources.map((s) => s.title)].join(' ').toLowerCase();
  return words.every((w) => all.includes(w));
}

// Where one entry of a joined movie starts and stops, on the share page. `time`: seconds -> text.
export function placeOf(r, time) {
  if (r.scenes != null) return plural(r.scenes, 'scene');
  if (r.start == null && r.end == null) return 'plays in full';
  if (r.start == null) return `stops at ${time(r.end)}`;
  return r.end == null ? `from ${time(r.start)}` : `${time(r.start)} to ${time(r.end)}`;
}

export const sizeOf = (bytes) => `${Math.max(1, Math.round(bytes / 1000)).toLocaleString('en')} KB`;

// Whether a cut can be made from only some of what it needs.
export const enough = (c) => (c.made === 'joined'
  ? c.sources.reduce((n, s) => n + Number(s.have), 0) > 1 : c.sources.some((s) => s.have));

// A cut that lives in a GitHub repo (GET /catalogue), as a row of the community page.
export const fromRepo = (c) => ({
  id: c.id, repo: true, name: c.name, by: c.source.split('/')[0], note: c.tagline, made: 'scenes',
  count: 0, seconds: 0, sources: c.sources, art: [], poster: c.poster, status: c.status,
  needs: c.missing.length ? `You don’t have ${c.missing.slice(0, 2).map((m) => m.src).join(' or ')}${c.missing.length > 2 ? ` and ${c.missing.length - 2} more` : ''}` : '',
  mine: false, here: c.installed ? { kind: 'timeline', id: c.installed } : null,
  to: `/discover/${encodeURIComponent(c.id)}`,
});
