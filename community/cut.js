// What a shared cut may hold. The rules are the ones of FansCut's own reader
// (fanscut/timeline/recipe.py and effects.py), but stricter: a field that is not named here
// is refused, and so is text with a link in it. FansCut checks every cut again on arrival.

export class Refused extends Error {}
const no = (where, why) => { throw new Refused(`${where}: ${why}`); };

// -- rules: each takes (value, where) and returns the clean value -------------------------

const CONTROL = /[\u0000-\u001f\u007f-\u009f\u200b-\u200f\u202a-\u202e\u2066-\u2069]/;
const LINK = /:\/\/|\bwww\.|\b[a-z0-9-]+\.(com|net|org|io|xyz|info|ru|cn|top|shop|site|online|link|gg|tv|app)\b/i;
const PLAIN_LINK = /:\/\/|\bwww\./i; // for titles: "FearDot.com" is a film

const text = (max, { empty = false, link = LINK } = {}) => (v, where) => {
  if (typeof v !== 'string' || CONTROL.test(v)) no(where, 'expected plain text');
  const t = v.trim();
  if (!t && !empty) no(where, 'is empty');
  if (t.length > max) no(where, `is over ${max} characters`);
  if (link.test(t)) no(where, 'can’t hold a link');
  return t;
};
const num = (lo, hi) => (v, where) => (typeof v === 'number' && v >= lo && v <= hi ? v : no(where, `expected a number from ${lo} to ${hi}`));
const int = (lo, hi) => (v, where) => (Number.isInteger(v) ? num(lo, hi)(v, where) : no(where, 'expected a whole number'));
const bool = (v, where) => (typeof v === 'boolean' ? v : no(where, 'expected true or false'));
const like = (re, what) => (v, where) => (typeof v === 'string' && re.test(v) ? v : no(where, `expected ${what}`));
const oneOf = (...all) => (v, where) => (all.includes(v) ? v : no(where, `expected one of ${all.join(', ')}`));
const isObject = (v) => v !== null && typeof v === 'object' && !Array.isArray(v);
const list = (rule, most, least = 0) => (v, where) => (Array.isArray(v) && v.length >= least && v.length <= most
  ? v.map((x, i) => rule(x, `${where}[${i}]`)) : no(where, `expected a list of ${least} to ${most}`));
const dict = (key, rule, most) => (v, where) => {
  if (!isObject(v) || Object.keys(v).length > most) no(where, `expected up to ${most} named items`);
  return Object.fromEntries(Object.entries(v).map(([k, x]) => (key.test(k) ? [k, rule(x, `${where}.${k}`)] : no(where, 'has a bad name'))));
};
// `needed` and `may`: {field: rule}
const shape = (needed, may = {}) => (v, where) => {
  if (!isObject(v)) no(where, 'expected an object');
  const extra = Object.keys(v).find((k) => !Object.hasOwn(needed, k) && !Object.hasOwn(may, k));
  if (extra !== undefined) no(where, `has an unknown field ${JSON.stringify(extra.slice(0, 40))}`);
  const out = {};
  for (const [k, rule] of Object.entries(needed)) out[k] = rule(v[k], `${where}.${k}`);
  for (const [k, rule] of Object.entries(may)) if (v[k] !== undefined) out[k] = rule(v[k], `${where}.${k}`);
  return out;
};

// -- a cut file ---------------------------------------------------------------------------

const DAY = 86_400;
const EPISODE = /^S\d{2}E\d{2,3}$/;
const SRC = /^(S\d{2}E\d{2,3}|M\d{1,10}|[A-Z][A-Z0-9_]{1,15})$/;
const ID = /^[a-z0-9][a-z0-9-]{0,39}$/;
const src = like(SRC, 'the name of a source');
const title = text(200, { link: PLAIN_LINK });
const mark = (kind, most) => like(new RegExp(`^${kind}1:[A-Za-z0-9+/]{4,${most}}={0,2}$`), 'a fingerprint');
const marks = shape({}, { a: mark('a', 856), v: mark('v', 684) }); // base64 of 640 and 512 bytes
const fade = { fade_in: num(0, 30), fade_out: num(0, 30) };

const segment = shape({ src, start: num(0, DAY), end: num(0, DAY) }, {
  anchors: shape({}, { start: marks, end: marks }),
  xfade_ms: num(0, 10_000),
  when: like(/^!?[a-z0-9][a-z0-9-]{0,39}$/, 'the name of a choice'),
  audio: shape({}, { src, start: num(0, DAY), ...fade, volume: num(0, 2) }),
  speed: num(0.5, 2),
  hold: num(0, 10),
  video: shape({}, {
    ...fade, crop: list(num(0, 1), 4, 4), mirror: bool,
    grade: shape({}, { exposure: num(-2, 2), saturation: num(0, 2), temperature: num(-50, 50), contrast: num(0.5, 2) }),
  }),
  transition: shape({ type: oneOf('dissolve', 'dip', 'fade', 'join') }, { duration: num(0.04, 5), style: oneOf('best', 'blend', 'cut', 'intermission') }),
  j_cut: num(0, 5),
  l_cut: num(0, 5),
  title: shape({ text: text(80), duration: num(0.5, 10) }, { place: oneOf('end', 'caption') }),
});

const cutFile = shape({
  schema: oneOf(2),
  kind: oneOf('timeline'),
  title: text(80),
  series: shape({ title }, { year: int(0, 3000), tvdb_id: int(1, 1e10), anilist_id: int(1, 1e10), mal_id: int(1, 1e10) }),
  sources: dict(SRC, shape({}, {
    kind: oneOf('movie', 'episode'), tmdb: int(1, 1e10), duration: num(0.001, DAY), note: title, edition: text(50), optional: bool,
  }), 2000),
  parts: list(shape({ title: text(200), segments: list(segment, 5000, 1) }), 200, 1),
}, {
  toggles: list(shape({ id: like(ID, 'a name'), label: text(200), default: bool, needs: list(src, 200) }), 50),
  variants: list(shape({ id: like(ID, 'a name'), label: text(200) }, { toggles: dict(ID, bool, 50), description: text(160, { empty: true }) }), 20),
});

const segmentsOf = (cut) => cut.parts.flatMap((p) => p.segments);

export function checkCut(raw, made) {
  const cut = cutFile(raw, 'cut');
  const segments = segmentsOf(cut);
  if (segments.length > 5000) no('cut', 'has over 5000 scenes');
  for (const [name, s] of Object.entries(cut.sources)) {
    if (EPISODE.test(name) ? s.kind === 'movie' : s.kind !== 'movie' || !s.tmdb) no(`cut.sources.${name}`, 'needs a TMDB id for a film, and SxxEyy for an episode');
  }
  for (const s of segments) {
    if (!cut.sources[s.src] || (s.audio?.src && !cut.sources[s.audio.src])) no('cut', `uses ${s.src}, which is not one of its sources`);
    if (s.end <= s.start) no('cut', 'has a scene that ends before it starts');
  }
  if (made === 'joined' && (segments.length < 2 || new Set(segments.map((s) => s.src)).size < segments.length)) no('cut', 'joins fewer than two films, or one of them twice');
  return cut;
}

// -- what the list says about it ----------------------------------------------------------

// `type` is only there for a teaser: a FansCut that doesn't know it still lists the cut.
const about = shape({ cut: (v) => v, made: oneOf('joined', 'scenes') }, { by: text(40, { empty: true }), note: text(300, { empty: true }), type: oneOf('teaser') });

// {cut, entry} of what was sent, or Refused.
export function read(body) {
  const { by = '', note = '', made, type, cut: raw } = about(body, 'share');
  if (type && made === 'joined') no('share.type', 'films joined into one are not a teaser');
  const cut = checkCut(raw, made);
  const segments = segmentsOf(cut);
  const used = new Set(segments.flatMap((s) => [s.src, s.audio?.src]).filter(Boolean));
  const films = new Map();
  let episodes = 0;
  for (const name of used) {
    const s = cut.sources[name];
    if (s.kind !== 'movie') { episodes += 1; continue; }
    films.set(s.tmdb, { tmdb: s.tmdb, title: s.note || cut.series.title, ...(s.edition && { edition: s.edition }), ...(s.optional && { optional: true }) });
  }
  if (films.size > 200) no('cut', 'uses over 200 films');
  const { title: show, year, tvdb_id: tvdb } = cut.series;
  return {
    cut,
    entry: {
      name: cut.title, by, note, made, ...(type && { type }),
      count: segments.length,
      seconds: Math.round(segments.reduce((n, s) => n + (s.end - s.start) / (s.speed || 1) + (s.hold || 0), 0)),
      sources: [...(episodes ? [{ title: show, ...(year && { year }), ...(tvdb && { tvdb }), episodes }] : []), ...films.values()],
    },
  };
}
