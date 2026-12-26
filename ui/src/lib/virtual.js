// @ts-check
// Virtual movies: the frames to offer when picking where credits start, and how to get
// one into a player.
import { fmtTime } from './time.js';

export const COARSE = 30; // seconds between frames of the first look
export const FINE = 2; // and around the frame that was picked
export const LOOK = 900; // the first look covers the last 15 minutes

// Where a row of /api/cuts opens: each kind has its own page.
export function cutTo(c) {
  if (c.kind === 'virtual') return `/virtual/${encodeURIComponent(c.id)}`;
  if (c.kind === 'playlist') return `/discover/${encodeURIComponent(c.suggestion)}`;
  return `/cuts/${encodeURIComponent(c.id)}`;
}

// [text, status class] under a virtual movie's name.
export function virtualState(c) {
  if (c.problems) return ['Films don’t fit together', 'state state-look'];
  return c.served ? ['Ready to play', 'state state-ready'] : ['Getting ready', 'state state-missing'];
}

// A virtual movie's cover; `v` in the address changes when the cover does.
export const coverUrl = (v, style) => `/api/virtual/${encodeURIComponent(v.id)}/cover?v=${v.cover_v}${style ? `&style=${encodeURIComponent(style)}` : ''}`;

// What sets a film's files apart: the end of the name, without what they share, and the length.
export function copyLabels(copies, length) {
  const names = copies.map((c) => c.name.replace(/\.\w+$/, ''));
  const low = names.map((n) => n.toLowerCase());
  let same = 0;
  while (names.length && low.every((n) => same < n.length && n[same] === low[0][same])) same += 1;
  while (same && /\w/.test(names[0][same - 1]) && names.some((n) => /\w/.test(n[same] || ''))) same -= 1; // whole words
  return copies.map((c, i) => {
    const rest = names[i].slice(same).replace(/^[\s._()[\]-]+/, '').slice(0, 40).trim();
    const long = c.duration && length(c.duration);
    return rest ? [rest, long].filter(Boolean).join(', ') : `the ${long || 'plain'} file`;
  });
}

// Why a series can't be joined whole: "3 films are MP4; The Third: it has HEVC video".
export function reasons(s) {
  const here = s.films.filter((f) => f.key);
  const kinds = new Map();
  const other = [];
  for (const p of s.problems) {
    const kind = p.text.match(/^its file is (\w+): only MKV/)?.[1];
    if (kind) kinds.set(kind, (kinds.get(kind) || 0) + 1);
    else other.push(p.film == null ? p.text.replace(/\.$/, '') : `${here[p.film]?.title}: ${p.text}`);
  }
  const files = [...kinds].map(([kind, n]) => (n === here.length ? `All ${n} are ${kind} files` : `${n} ${n === 1 ? 'is an' : 'are'} ${kind} file${n === 1 ? '' : 's'}`));
  const rest = other.length > 2 ? [...other.slice(0, 2), `${other.length - 2} more`] : other;
  return [...files, ...rest].join('. ');
}

// The found series by what can be done with them; `find` narrows by series or film name.
// One that is joined already is left out, unless it could have more films now.
export function setGroups(sets, find = '') {
  const q = find.trim().toLowerCase();
  const out = { ready: [], some: [], blocked: [], unchecked: [] };
  for (const s of sets) {
    if (q && ![s.name, ...s.films.map((f) => f.title)].some((x) => x.toLowerCase().includes(q))) continue;
    const could = s.state === 'some' ? s.fits.length : s.films.filter((f) => f.key).length;
    if (s.joined && s.joined.films >= could) continue;
    out[s.state].push(s);
  }
  // whole series before ones with gaps, then the longest
  const gaps = (s) => s.films.filter((f) => !f.key).length;
  out.ready.sort((a, b) => Number(gaps(a) > 0) - Number(gaps(b) > 0) || b.films.length - a.films.length);
  out.some.sort((a, b) => b.fits.length - a.fits.length);
  return out;
}

// The scenes that can play between films as [group, scenes], in the order they came.
export function byGroup(styles) {
  const out = new Map();
  for (const s of styles) out.set(s.group, [...(out.get(s.group) || []), s]);
  return [...out];
}

const tenth = (t) => Math.round(t * 10) / 10;

// Times every COARSE seconds over the film's last `back` seconds, oldest first.
export function coarseTimes(duration, back = LOOK) {
  const out = [];
  for (let t = duration - COARSE; t >= Math.max(0, duration - back); t -= COARSE) out.unshift(tenth(t));
  return out;
}

// Times every FINE seconds from the coarse frame before `near` up to just past it.
export function fineTimes(near, duration) {
  const out = [];
  for (let t = Math.max(0, near - COARSE); t <= Math.min(near + FINE, duration - 1); t += FINE) out.push(tenth(t));
  return out;
}

// "Plays until 2:31:58, 15 s into the credits"
export function endLine(film, last, creditsSeconds) {
  if (last) return 'Plays to its end';
  if (film.credits == null) return 'Plays its full credits';
  return `Stops at ${fmtTime(film.credits + creditsSeconds)}, ${creditsSeconds ? `${creditsSeconds} s into the credits` : 'as the credits start'}`;
}

export function fmtBytes(n) {
  if (n == null) return '–';
  if (n >= 1e9) return `${(n / 1e9).toFixed(1)} GB`;
  if (n >= 1e6) return `${Math.round(n / 1e6)} MB`;
  return `${Math.round(n / 1e3)} KB`;
}

// The address of the folder with every virtual movie in it.
export const driveUrl = (origin) => `${origin}/api/virtual/drive/`;
export const fileUrl = (origin, file) => driveUrl(origin) + file.split('/').map(encodeURIComponent).join('/');

// The rclone command that shows that folder as a drive (Windows) or a folder.
export function mountCommand({ windows, origin, auth }) {
  return ['rclone mount :http:', windows ? 'V:' : '/mnt/fanscut', `--http-url ${driveUrl(origin)}`,
    auth ? '--http-headers "X-Api-Key,YOUR_KEY"' : null,
    '--read-only --vfs-cache-mode off --dir-cache-time 1m --vfs-read-chunk-size 16M --buffer-size 32M',
  ].filter(Boolean).join(' ');
}

// `list` with item i moved by `by` places.
export function moved(list, i, by) {
  const out = [...list];
  const j = i + by;
  if (j < 0 || j >= out.length) return out;
  [out[i], out[j]] = [out[j], out[i]];
  return out;
}

// Where a virtual movie stands with Plex, from GET /virtual/{id}/plex.
export function plexStep(s) {
  if (!s) return '';
  if (['queued', 'running'].includes(s.job?.status)) return 'adding';
  if (s.added) return s.old ? 'old' : 'added';
  return s.job?.status === 'failed' ? 'failed' : 'new';
}

export const wingetCommand = (id) => `winget install --exact --id ${id}`;
