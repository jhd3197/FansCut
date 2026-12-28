import { describe, expect, it } from 'vitest';
import { askOf, enough, fits, fromRepo, lengthOf, placeOf, sharePath, sizeOf, whatOf } from './community.js';

const cut = {
  made: 'joined', count: 2, name: 'All the Tides', by: 'Ana', note: 'No break', sources: [{ tmdb: 1, title: 'Tide Pool', have: 1 }, { tmdb: 2, title: 'Tide Pool Two', have: 0 }],
};

describe('words for shared cuts', () => {
  it('says what a cut is and how long', () => {
    expect(whatOf(cut)).toBe('2 films in one');
    expect(whatOf({ made: 'joined', count: 61, sources: [{ title: 'Harbor Lights', episodes: 61 }] })).toBe('61 episodes in one');
    expect(whatOf({ made: 'scenes', count: 1, sources: [] })).toBe('1 scene');
    expect(whatOf({ made: 'scenes', teaser: true, count: 36, sources: [] })).toBe('Teaser, 36 scenes');
    expect([20, 3540, 3600, 67020].map(lengthOf)).toEqual(['1 m', '59 m', '1 h', '18 h 37 m']);
    expect(sizeOf(8123)).toBe('8 KB');
  });

  it('asks about a movie in Plex and about a built cut', () => {
    expect(askOf({ title: 'Tides', count: 8, noun: 'film', plays: true })).toEqual(['Tides plays in Plex.', 'Anyone who owns the same 8 films can add it in one press. Your files stay here.']);
    expect(askOf({ title: 'Storms', count: 1, noun: 'scene', plays: false })[0]).toBe('Storms is built.');
    expect(askOf({ title: 'Storms', count: 1, noun: 'scene', plays: false })[1]).toMatch(/^Anyone who owns the same films can/);
  });

  it('finds a cut by its name, its maker or a film in it', () => {
    expect(['tides', 'ANA', 'pool two', '', 'ana break'].map((q) => fits(cut, q))).toEqual([true, true, true, true, true]);
    expect(fits(cut, 'ana storm')).toBe(false);
    expect([fits(cut, 'teaser'), fits({ ...cut, teaser: true }, 'teaser')]).toEqual([false, true]);
  });

  it('says where each film starts and stops', () => {
    const t = (s) => `${s}s`;
    expect(placeOf({ start: null, end: null }, t)).toBe('plays in full');
    expect(placeOf({ start: null, end: 9 }, t)).toBe('stops at 9s');
    expect(placeOf({ start: 2, end: null }, t)).toBe('from 2s');
    expect(placeOf({ start: 2, end: 9 }, t)).toBe('2s to 9s');
    expect(placeOf({ scenes: 3 }, t)).toBe('3 scenes');
  });

  it('knows when some of it is enough', () => {
    expect(enough(cut)).toBe(false); // one film is no joined movie
    expect(enough({ ...cut, made: 'scenes' })).toBe(true);
    expect(enough({ ...cut, sources: [{ title: 'x', episodes: 9, have: 6 }] })).toBe(true);
  });

  it('links to the share page of either kind', () => {
    expect(sharePath('virtual', 'a')).toBe('/virtual/a/share');
    expect(sharePath('timeline', 'b')).toBe('/cuts/b/share');
  });

  it('shows a cut from a GitHub repo in the same list', () => {
    const row = fromRepo({ id: 'repo:me/took', name: 'Took', source: 'me/took', tagline: 'One film', sources: [], status: 'partly', needs: 'You don’t have Tide Pool', installed: null, poster: '' });
    expect([row.by, row.needs, row.to, row.here]).toEqual(['me', 'You don’t have Tide Pool', '/discover/repo%3Ame%2Ftook', null]);
  });
});
