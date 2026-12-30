// @ts-check
// Categories: how the page sorts them, and what it says about one.

export const categoryCover = (c) => `/api/categories/${encodeURIComponent(c.id)}/cover?v=${c.cover_v}`;

const SHELVES = [['plex', 'Plex'], ['jellyfin', 'Jellyfin']];
export const shelvesOn = (shelves) => SHELVES.filter(([k]) => shelves?.[k]);

const count = (n, one) => `${n} ${one}${n === 1 ? '' : 's'}`;

// "12 films", "12 films and 1 virtual movie or cut"
export function sizeLine(c) {
  const parts = [];
  if (c.films || !c.made) parts.push(count(c.films, 'film'));
  if (c.made) parts.push(`${c.made} made by FansCut`);
  return parts.join(', ');
}

// Under a category's name: where it is, or what is in the way. [text, status class]
export function placeLine(c) {
  const wrong = Object.values(c.problems)[0];
  if (wrong) return [wrong, 'c-warn'];
  const on = SHELVES.filter(([k]) => c[k]);
  const there = on.filter(([k]) => c.kept[k]).map(([, name]) => name);
  if (there.length) return [`In ${there.join(' and ')}`, 'c-ready'];
  return on.length ? ['Being added', 'muted'] : ['', ''];
}

// The page's sections; `find` narrows by name.
export function categoryGroups(categories, find = '') {
  const q = find.trim().toLowerCase();
  const out = { on: [], ready: [], few: [] };
  for (const c of categories) {
    if (q && !c.name.toLowerCase().includes(q)) continue;
    if (c.plex || c.jellyfin) out.on.push(c);
    else if (c.kind === 'own' || (c.kind === 'cuts' ? c.made > 0 : c.films > 1)) out.ready.push(c);
    else out.few.push(c);
  }
  const size = (c) => (c.kind === 'list' ? c.films : Infinity); // what is yours comes first
  out.ready.sort((a, b) => (size(a) === size(b) ? 0 : size(b) - size(a)));
  return out;
}
