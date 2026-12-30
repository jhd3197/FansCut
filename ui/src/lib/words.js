// @ts-check
// Small words for counts, as people say them.
const NUMBERS = ['none', 'one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight', 'nine', 'ten', 'eleven', 'twelve'];
const cap = (s) => s.charAt(0).toUpperCase() + s.slice(1);

export const inWords = (n) => NUMBERS[n] ?? n.toLocaleString('en');

// "One film", "Three films": how a sentence starts.
export const filmsInWords = (n, what = 'film') => cap(`${inWords(n)} ${what}${n === 1 ? '' : 's'}`);

// "You have all three." for a cut whose films are all here.
export const haveAll = (n) => (n === 1 ? 'You have it.' : n === 2 ? 'You have both.' : `You have all ${inWords(n)}.`);

// "A", "A and B", "A, B and C"
export const listed = (names) => (names.length < 2 ? names.join('') : `${names.slice(0, -1).join(', ')} and ${names[names.length - 1]}`);

// "episode 4", "episodes 1 to 19 and 21" for S01E01 and so on. Later seasons keep their codes,
// as they are in the names of the files.
export function episodesInWords(codes) {
  const all = codes.map((c) => /^S(\d+)E(\d+)$/.exec(c)?.slice(1).map(Number)).filter(Boolean).sort(([a, b], [c, d]) => a - c || b - d);
  const first = all.every(([s]) => s === 1);
  const runs = [];
  for (const [s, e] of all) {
    const run = runs[runs.length - 1];
    if (run && run.s === s && run.to + 1 === e) run.to = e;
    else runs.push({ s, from: e, to: e });
  }
  const two = (n) => String(n).padStart(2, '0');
  const name = (s, e) => (first ? String(e) : `S${two(s)}E${two(e)}`);
  const said = listed(runs.map(({ s, from, to }) => (from === to ? name(s, from) : `${name(s, from)} to ${name(s, to)}`)));
  return `episode${all.length === 1 ? '' : 's'} ${said}`;
}

// What a cut (GET /cuts/look) can't be made without and isn't here: "Tide Pool and Low Tide", or
// "episodes 1 to 3 of Harbor Lights".
export function needed(view) {
  const gone = view.films.filter((f) => !f.have && !f.optional);
  if (!view.show) return listed(gone.map((f) => f.title));
  return `${episodesInWords(gone.map((f) => f.src))}${view.show.title && ` of ${view.show.title}`}`;
}

// A short description as a sentence, whether its writer closed it or not.
export const sentence = (text) => (text ? (/[.!?…]$/.test(text.trim()) ? text.trim() : `${text.trim()}.`) : '');
