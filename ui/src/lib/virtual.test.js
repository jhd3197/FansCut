import { describe, expect, it } from 'vitest';
import { byGroup, coarseTimes, copyLabels, coverUrl, endLine, fileUrl, fineTimes, fmtBytes, mountCommand, moved, plexStep, reasons, setGroups, wingetCommand } from './virtual.js';

describe('frames to pick from', () => {
  it('looks at the last 15 minutes every 30 s, and further back when asked', () => {
    const t = coarseTimes(9654.2);
    expect(t).toHaveLength(30);
    expect(t[0]).toBe(8754.2);
    expect(t[29]).toBe(9624.2);
    expect(coarseTimes(9654.2, 1800)).toHaveLength(60);
    expect(coarseTimes(100)).toEqual([10, 40, 70]);
  });

  it('then every 2 s up to the frame that was picked', () => {
    const t = fineTimes(9114.2, 9654.2);
    expect(t[0]).toBe(9084.2);
    expect(t).toContain(9114.2);
    expect(t[t.length - 1]).toBe(9116.2);
    expect(fineTimes(10, 20)[0]).toBe(0);
  });
});

describe('endLine', () => {
  it('says how a film ends', () => {
    expect(endLine({ credits: 9103 }, false, 15)).toBe('Stops at 2:31:58, 15 s into the credits');
    expect(endLine({ credits: 9103 }, false, 0)).toBe('Stops at 2:31:43, as the credits start');
    expect(endLine({ credits: null }, false, 15)).toBe('Plays its full credits');
    expect(endLine({ credits: 9103 }, true, 15)).toBe('Plays to its end');
  });
});

describe('getting it into a player', () => {
  it('escapes the file address', () => {
    expect(fileUrl('http://nas:6464', 'A & B/A & B.mkv')).toBe('http://nas:6464/api/virtual/drive/A%20%26%20B/A%20%26%20B.mkv');
  });

  it('writes the mount command, and never the key itself', () => {
    const cmd = mountCommand({ windows: true, origin: 'http://127.0.0.1:6464', auth: false });
    expect(cmd).toMatch(/^rclone mount :http: V: --http-url http:\/\/127\.0\.0\.1:6464\/api\/virtual\/drive\/ --read-only/);
    expect(cmd).not.toContain('X-Api-Key');
    expect(mountCommand({ windows: false, origin: 'http://nas:6464', auth: true })).toContain('/mnt/fanscut --http-url http://nas:6464/api/virtual/drive/ --http-headers "X-Api-Key,YOUR_KEY"');
  });

  it('shows sizes and moves films', () => {
    expect([fmtBytes(66.86e9), fmtBytes(14.2e6), fmtBytes(9000), fmtBytes(null)]).toEqual(['66.9 GB', '14 MB', '9 KB', '–']);
    expect(moved(['a', 'b', 'c'], 1, -1)).toEqual(['b', 'a', 'c']);
    expect(moved(['a', 'b', 'c'], 2, 1)).toEqual(['a', 'b', 'c']);
  });
});

it('names the files of a film by what differs', () => {
  const hp = "Harry Potter and the Sorcerer's Stone (2001)";
  const min = (s) => `${Math.floor(s / 60)} m`;
  expect(copyLabels([{ name: `${hp} - Latino.mkv`, duration: 9140 }, { name: `${hp}.mkv`, duration: 9530 }], min)).toEqual(['Latino, 152 m', 'the 158 m file']);
  expect(copyLabels([{ name: 'Dune Extended.mkv' }, { name: 'Dune Edited.mkv' }], min)).toEqual(['Extended', 'Edited']);
  expect(copyLabels([], min)).toEqual([]);
});

describe('the drawn intermissions', () => {
  it('are shown by group, in the order they come', () => {
    const list = [{ id: 'a', group: 'Calm' }, { id: 'b', group: 'Horror' }, { id: 'c', group: 'Calm' }];
    expect(byGroup(list).map(([g, l]) => [g, l.map((s) => s.id)])).toEqual([['Calm', ['a', 'c']], ['Horror', ['b']]]);
  });
});

describe('series in the library', () => {
  const film = (title, key) => ({ title, key });
  const mp4 = (n) => ({ film: n, text: 'its file is MP4: only MKV films can be joined so far' });

  it('says shortly why a series cannot be joined', () => {
    const films = [film('One', 'a'), film('Gone', null), film('Two', 'b'), film('Three', 'c')];
    expect(reasons({ films, problems: [mp4(0), mp4(1), mp4(2)] })).toBe('All 3 are MP4 files');
    expect(reasons({ films, problems: [mp4(0)] })).toBe('1 is an MP4 file');
    // the number counts the films you have, so 2 is Three
    expect(reasons({ films, problems: [mp4(0), mp4(1), { film: 2, text: 'it has HDR10' }] })).toBe('2 are MP4 files. Three: it has HDR10');
    expect(reasons({ films, problems: [{ film: null, text: 'No two fit.' }] })).toBe('No two fit');
  });

  it('sorts what can be joined and finds by film', () => {
    const set = (name, state, films, more = {}) => ({ name, state, films, joined: null, problems: [], fits: [], ...more });
    const sets = [
      set('Gaps', 'ready', [film('A', 'a'), film('B', 'b'), film('C', null)]),
      set('Done', 'ready', [film('D', 'd'), film('E', 'e')], { joined: { id: 'x', title: 'Done', films: 2 } }),
      set('Grown', 'ready', [film('L', 'l'), film('M', 'm'), film('N', 'n')], { joined: { id: 'y', title: 'Grown', films: 2 } }),
      set('Whole', 'ready', [film('F', 'f'), film('G', 'g')]),
      set('Files', 'blocked', [film('H', 'h'), film('I', 'i')]),
      set('New', 'unchecked', [film('J', 'j'), film('K', 'k')]),
    ];
    const g = setGroups(sets);
    expect(g.ready.map((s) => s.name)).toEqual(['Grown', 'Whole', 'Gaps']);
    expect([g.some.length, g.blocked.length, g.unchecked.length]).toEqual([0, 1, 1]);
    expect(setGroups(sets, ' f ').ready.map((s) => s.name)).toEqual(['Whole']);
  });

  it('says where a movie stands with Plex', () => {
    const added = { library: 'FansCut movies' };
    expect(plexStep(undefined)).toBe('');
    expect(plexStep({ job: null, added: null })).toBe('new');
    expect(plexStep({ job: { status: 'queued' }, added })).toBe('adding');
    expect(plexStep({ job: { status: 'failed' }, added: null })).toBe('failed');
    expect(plexStep({ job: { status: 'done' }, added, old: true })).toBe('old');
    expect(plexStep({ job: { status: 'done' }, added, old: false })).toBe('added');
    expect(wingetCommand('Rclone.Rclone')).toBe('winget install --exact --id Rclone.Rclone');
  });

  it('gives a cover an address that changes with it', () => {
    expect(coverUrl({ id: 'v1', cover_v: 'abc' })).toBe('/api/virtual/v1/cover?v=abc');
    expect(coverUrl({ id: 'v1', cover_v: 'abc' }, 'film:a b')).toBe('/api/virtual/v1/cover?v=abc&style=film%3Aa%20b');
  });
});
