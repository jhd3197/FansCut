// The poster of a cut that has none and whose films' posters aren't here either: one of the
// intermission scenes, made by scripts/intermissions/render.mjs --posters. The title goes on it.
const ART = import.meta.glob('./posters/*.webp', { eager: true, query: '?url', import: 'default' });

const BY_GENRE = [
  [/\bwestern/i, ['saddle', 'outlaw', 'paintedsky']],
  [/\banime\b/i, ['secondwind', 'ronin', 'skyrail']],
  [/\bhorror/i, ['vespers', 'cutaway', 'threshold']],
  [/\bfantasy/i, ['dragonfire', 'spellbound', 'firefly']],
  [/\b(sci-?fi|science fiction)\b/i, ['jumpgate', 'orbit']],
  [/\badventure/i, ['landfall', 'blacksail', 'sunvault']],
  [/\b(crime|thriller|mystery|superhero(es)?|action)\b/i, ['silhouette', 'nightwatch']],
  [/\b(racing|sports?)\b/i, ['apex']],
  [/\bmusic/i, ['vinyl']],
];
const ANY = ['house', 'popcorn', 'daybreak', 'windowseat', 'atrium', 'northlight', 'bluehour', 'tide', 'timepiece', 'fold', 'skyrail'];
const LIGHT = ['popcorn', 'landfall', 'saddle']; // these take a dark title

export function hash(text) {
  let h = 2166136261;
  for (const c of String(text)) h = Math.imul(h ^ c.charCodeAt(0), 16777619);
  return h >>> 0;
}

// The same title always gets the same scene, one that fits what it is about.
export function drawnPoster(title, genres = []) {
  const about = [...(genres || []), title].join(' / ');
  const scenes = BY_GENRE.find(([re]) => re.test(about))?.[1] || ANY;
  const scene = scenes[hash(title) % scenes.length];
  return { scene, src: ART[`./posters/${scene}.webp`], light: LIGHT.includes(scene) };
}

// How large the title can be, in % of the poster's width: as large as fits on up to three lines.
export function titleSize(title) {
  const words = String(title).trim().split(/\s+/);
  let best = 0;
  for (let width = Math.max(...words.map((w) => w.length)); ; width += 1) {
    let lines = 1, used = -1;
    for (const w of words) {
      if (used + 1 + w.length > width) { lines += 1; used = w.length; } else used += 1 + w.length;
    }
    best = Math.max(best, Math.min(18, 86 / (width * 0.57), 36 / lines));
    if (lines === 1) return Math.round(best * 10) / 10;
  }
}
