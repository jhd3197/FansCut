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
  if (c.served) return ['Ready to play', 'state state-ready'];
  // it failed or was cancelled: its page says why
  return c.going === false ? ['Not made yet', 'state state-look'] : ['Getting ready', 'state state-missing'];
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

// What a cut has that this library doesn't.
export const leftOut = (titles, most = 4) => `Not in your library, so left out: ${titles.slice(0, most).join(', ')}${titles.length > most ? ` and ${titles.length - most} more` : ''}`;

// "Plays The Third and 7 more from your library": a ready-made cut has a name of its own, so
// this says what it is made of.
export const plays = (titles) => `Plays ${titles.length > 2 ? `${titles[0]} and ${titles.length - 1} more` : titles.join(' and ')} from your library`;

// The ready-made cuts there is no movie of yet.
export const notMade = (ready) => ready.filter((r) => !r.joined);

// "58 of 61 episodes" of a ready-made cut.
export const haveOf = (r) => `${r.have === r.count ? `All ${r.count}` : `${r.have} of ${r.count}`} ${r.episodes ? 'episodes' : 'films'}`;

// Why a series can't be joined whole: "3 are AVI files. The Third: it has HEVC video".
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

// "2 films need a copy that fits, up to 9.1 GB": what all of a series takes.
export const needsCopies = ({ films, size }, noun = 'film') => `${films.length} ${films.length === 1 ? `${noun} needs` : `${noun}s need`} a copy that fits, up to ${fmtBytes(size)}`;

// The found series by what can be done with them; `find` narrows by series or film name.
// One that is joined already is left out, unless it could have more films now.
// `copy`: no two fit as they are, but copies can make all of them fit.
export function setGroups(sets, find = '') {
  const q = find.trim().toLowerCase();
  const out = { ready: [], some: [], copy: [], blocked: [], unchecked: [] };
  for (const s of sets) {
    if (q && ![s.name, ...s.films.map((f) => f.title)].some((x) => x.toLowerCase().includes(q))) continue;
    const could = s.state === 'some' ? s.fits.length : s.films.filter((f) => f.key).length;
    if (s.joined && s.joined.films >= could) continue;
    out[s.state === 'blocked' && s.copies ? 'copy' : s.state].push(s);
  }
  // whole series before ones with gaps, then the longest
  const gaps = (s) => s.films.filter((f) => !f.key).length;
  out.ready.sort((a, b) => Number(gaps(a) > 0) - Number(gaps(b) > 0) || b.films.length - a.films.length);
  out.some.sort((a, b) => b.fits.length - a.fits.length);
  out.copy.sort((a, b) => a.copies.size - b.copies.size);
  return out;
}

// The scenes that can play between films as [group, scenes], in the order they came.
export function byGroup(styles) {
  const out = new Map();
  for (const s of styles) out.set(s.group, [...(out.get(s.group) || []), s]);
  return [...out];
}

const tenth = (t) => Math.round(t * 10) / 10;

// Times every `step` seconds over the film's last `back` seconds, oldest first.
export function coarseTimes(duration, back = LOOK, step = COARSE) {
  const out = [];
  for (let t = duration - step; t >= Math.max(0, duration - back); t -= step) out.unshift(tenth(t));
  return out;
}

// And over its first `reach` seconds.
export function startTimes(duration, reach, step) {
  const out = [];
  for (let t = 0; t < Math.min(reach, duration - 1); t += step) out.push(t);
  return out;
}

// Times every `step` seconds from the coarse frame before `near` up to just past it.
export function fineTimes(near, duration, before = COARSE, step = FINE) {
  const out = [];
  for (let t = Math.max(0, near - before); t <= Math.min(near + step, duration - 1); t += step) out.push(tenth(t));
  return out;
}

// "Plays until 2:31:58, 15 s into the credits"
export function endLine(film, last, creditsSeconds) {
  const from = film.start ? `Starts at ${fmtTime(film.start)} · ` : '';
  if (last) return `${from}Plays to its end`;
  if (film.credits == null) return `${from}Plays its full credits`;
  return `${from}Stops at ${fmtTime(film.credits + creditsSeconds)}, ${creditsSeconds ? `${creditsSeconds} s into the credits` : 'as the credits start'}`;
}

// "Starts at 1:24 · stops at 21:28": how an episode plays, from what is saved.
export function episodeLine(f, first, last, creditsSeconds) {
  const start = f.start ? `Starts at ${fmtTime(f.start)}` : first ? 'Plays from its beginning' : 'Plays its opening';
  if (last) return `${start} · to its end`;
  return `${start} · ${f.credits == null ? 'and its full credits' : `stops at ${fmtTime(f.credits + creditsSeconds)}`}`;
}

// What the server needs of an entry of a virtual movie, a film or an episode, to save it.
export const choiceOf = ({ key, episode, start, credits, file, join }) => ({
  key, credits: credits ?? null, file: file || '', ...(start ? { start } : {}),
  ...(episode ? { episode, start: start || null } : {}), ...(join ? { join } : {}),
});

// The films a copy can be made of, so that they fit the others: [their ids, room at most].
export function fixable(films) {
  const can = films.filter((f) => f.fix?.size);
  return [can.map((f) => f.id), can.reduce((n, f) => n + f.fix.size, 0)];
}

// How one film can lead into the next: [id, name, what it does].
export const JOINS = [
  ['best', 'Best', 'Blends when the ending fades to one colour, else cuts.'],
  ['blend', 'Blend', 'The next scene comes in where the fade was. The music rings out over it.'],
  ['cut', 'Cut', 'Straight to the next scene at the last clean picture, under the ringing music.'],
  ['straight', 'As they are', 'One file after the other. Fades and plain pictures stay.'],
  ['intermission', 'Intermission', 'A card or a drawn scene, for a pause.'],
];

// "Blends in at 22:14 of the movie": what a join does now.
export function joinText(f) {
  const j = f.joined;
  if (!j) return 'Not made yet';
  const does = { blend: 'Blends', cut: 'Cuts', intermission: 'An intermission starts', straight: 'Follows straight on' }[j.mode];
  return `${does} at ${fmtTime(j.at)} of the movie`;
}

// "41 blends, 12 cuts.": all of them in a line.
export function joinLine(films) {
  const n = {};
  for (const f of films.slice(1)) if (f.joined) n[f.joined.mode] = (n[f.joined.mode] || 0) + 1;
  const names = { blend: ['blend', 'blends'], cut: ['cut', 'cuts'], intermission: ['intermission', 'intermissions'], straight: ['follows as it is', 'follow as they are'] };
  const said = Object.entries(names).filter(([k]) => n[k]).map(([k, [one, more]]) => `${n[k]} ${n[k] === 1 ? one : more}`);
  return said.length ? `${said.join(', ')}.` : 'They are made when the movie is prepared.';
}

// The films with one point of the join into film `i` moved by some seconds, from where the
// scenes really change now: the end of the one before it, or its own start. While the join is
// being made again that is not known, and it moves on from the saved point. `after`: the
// seconds a film plays past its saved end.
export function nudged(films, i, side, by, after = 0) {
  const k = side === 'start' ? i : i - 1;
  const j = films[i].joined?.old ? null : films[i].joined;
  const seen = side === 'start' ? j?.begin : j?.end && j.end - after;
  const was = seen ?? films[k][side];
  const to = Math.min(Math.max(0.1, was + by), (films[k].duration || Infinity) - 0.1);
  return films.map((f, x) => (x === k ? { ...f, [side]: Math.round(to * 1000) / 1000 } : f));
}

const near = (a, b) => (a == null || b == null ? (a ?? null) === (b ?? null) : Math.abs(a - b) < 0.05);

// An episode's own points with the empty ones filled in from what FansCut suggests.
export function withSuggested(f) {
  const s = f.suggested;
  return s ? { ...f, start: f.start || s.start, credits: f.credits ?? s.credits } : f;
}

// Would accepting the suggestions change it?
export const isOpen = (f) => {
  const to = withSuggested(f);
  return !near(to.start || null, f.start || null) || !near(to.credits, f.credits);
};

// Whether the user should look at this one before the others: something is odd, and they
// have not picked points of their own.
export const toCheck = (f) => f.moved || Boolean(f.suggested?.look
  && (!f.start || near(f.start, f.suggested.start)) && (f.credits == null || near(f.credits, f.suggested.credits)));

// A show's episodes as [season, [[episode, its place in the movie]]], in playing order.
export function bySeason(films) {
  const out = [];
  films.forEach((f, i) => {
    if (out.at(-1)?.[0] !== f.season) out.push([f.season, []]);
    out.at(-1)[1].push([f, i]);
  });
  return out;
}

// Notes that most episodes have, said once: [text, how many have it].
export function sharedNotes(notes, episodes) {
  const count = new Map();
  for (const n of notes) count.set(n.text, (count.get(n.text) || 0) + 1);
  return [...count].filter(([, n]) => n > 3 && n > episodes / 2);
}

export const seasonName = (n) => (n === 0 ? 'Specials' : `Season ${n}`);

// Where an episode belongs among others: specials come last.
export function placeOf(films, episode) {
  const rank = (id) => (/^S0+E/.test(id) ? `T${id}` : id);
  const at = films.findIndex((f) => f.episode && rank(f.episode) > rank(episode));
  return at < 0 ? films.length : at;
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

// What a cut is: 'movie', 'short', 'song' or 'trailer'. Up to 0.1.14 only its category said it's a trailer.
// In Plex the last two go under their film, which takes them only from its own folder.
export const cutType = (doc) => doc?.type || (/\b(teaser|trailer)\b/i.test(doc?.category || '') ? 'trailer' : 'movie');
export const underHow = (title) => `FansCut puts a copy in the folder of ${title} for that.`;

// Where it stands with its better copies: '' (not known yet), 'none', 'partly' and 'made' (off,
// with some or all of them there), 'making', 'failed', 'waiting' (some are missing and nobody is
// at it), 'ready' (all are there and it is being prepared), 'playing', or 'leaving'.
export function sharperStep(s) {
  if (!s) return '';
  if (!s.on) return s.playing ? 'leaving' : !s.made ? 'none' : s.made < s.of ? 'partly' : 'made';
  if (['queued', 'running'].includes(s.job?.status)) return 'making';
  if (s.job?.status === 'failed') return 'failed';
  if (s.made < s.of) return 'waiting';
  return s.playing ? 'playing' : 'ready';
}

export const copies = (n, what = '') => `${n} ${what}${n === 1 ? 'copy' : 'copies'}`;

// For the steps with a line of their own; the switch says the others.
export function sharperLine(s) {
  const some = `${s.made} of ${s.of} better copies made`;
  return {
    partly: some, waiting: some, making: s.job?.message || 'Waiting to start', failed: s.job?.message || 'It failed',
  }[sharperStep(s)] || '';
}

// "C:\…\virtual\sharper": where a folder is, without all that is between.
export function shortPath(path) {
  const by = path.includes('\\') ? '\\' : '/';
  const all = path.split(by);
  return all.length > 5 ? [all[0], '…', ...all.slice(-2)].join(by) : path;
}

// Moments of a film to look at, as shares of its length: none near its credits.
export const MOMENTS = [0.3, 0.55, 0.42, 0.7, 0.18, 0.62];
// What is picked, for an address: nothing is said too, since leaving it out means what is saved.
export const wayQuery = (ways, detail) => new URLSearchParams([...(ways.length ? ways : ['']).map((w) => ['way', w]), ['detail', String(detail || 0)]]).toString();
// A picture after so many steps; 0 is the film's own.
export const lookUrl = (id, { ways, detail, film, t, stage }) => `/api/virtual/${encodeURIComponent(id)}/sharper/look?${wayQuery(ways, detail)}&film=${film}&t=${t}&stage=${stage}`;

// The picked ways of a page's steps, step by step in the order they run.
export const pickedSteps = (steps, ways) => steps.map((x) => ({ ...x, way: x.ways.find((w) => ways.includes(w.id)) })).filter((x) => x.way);
// Another way for one step, or none (`id` empty).
export function withWay(steps, ways, step, id) {
  const now = steps.map((x) => (x.id === step ? id : x.ways.find((w) => ways.includes(w.id))?.id));
  return now.filter(Boolean);
}

// Linux: lets other users, such as Plex's own, open a drive that this user turned on.
export const LET_PLEX_IN = 'echo user_allow_other | sudo tee -a /etc/fuse.conf';
