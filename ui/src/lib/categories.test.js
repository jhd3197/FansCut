import { describe, expect, it } from 'vitest';
import { categoryGroups, placeLine, shelvesOn, sizeLine } from './categories.js';

const c = (id, more = {}) => ({ id, name: id, kind: 'list', films: 0, made: 0, plex: false, jellyfin: false, kept: {}, problems: {}, ...more });
const ids = (list) => list.map((x) => x.id);

describe('categories', () => {
  it('sorts them by what can be done with them', () => {
    const g = categoryGroups([c('cuts', { kind: 'cuts', made: 1 }), c('Rainy', { kind: 'own' }), c('Magic', { films: 9 }),
      c('Heists', { films: 40 }), c('Sharks', { films: 1 }), c('Space', { films: 3, plex: true })]);
    expect(ids(g.on)).toEqual(['Space']);
    expect(ids(g.ready)).toEqual(['cuts', 'Rainy', 'Heists', 'Magic']);
    expect(ids(g.few)).toEqual(['Sharks']);
    expect(ids(categoryGroups([c('Magic', { films: 9 }), c('Heists', { films: 9 })], ' HEI').ready)).toEqual(['Heists']);
    expect(ids(categoryGroups([c('cuts', { kind: 'cuts' })]).few)).toEqual(['cuts']);
  });
  it('says where one is, or what is in the way', () => {
    expect(placeLine(c('a'))).toEqual(['', '']);
    expect(placeLine(c('a', { plex: true }))[0]).toBe('Being added');
    expect(placeLine(c('a', { plex: true, jellyfin: true, kept: { plex: 3, jellyfin: 3 } }))[0]).toBe('In Plex and Jellyfin');
    expect(placeLine(c('a', { plex: true, kept: { plex: 3 }, problems: { plex: 'Plex is away' } }))).toEqual(['Plex is away', 'c-warn']);
  });
  it('counts films and what FansCut made', () => {
    expect(sizeLine(c('a', { films: 1 }))).toBe('1 film');
    expect(sizeLine(c('a', { films: 8, made: 1 }))).toBe('8 films, 1 made by FansCut');
    expect(sizeLine(c('a', { made: 2 }))).toBe('2 made by FansCut');
    expect(shelvesOn({ plex: true, jellyfin: false })).toEqual([['plex', 'Plex']]);
  });
});
