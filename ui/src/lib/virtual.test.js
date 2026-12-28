import { describe, expect, it } from 'vitest';
import { byGroup, bySeason, choiceOf, coarseTimes, copies, copyLabels, coverUrl, endLine, episodeLine, fileUrl, fineTimes, fixable, fmtBytes, haveOf, isOpen, joinLine, joinText, leftOut, lookUrl, mountCommand, moved, needsCopies, nudged, pickedSteps, placeOf, plays, plexStep, reasons, setGroups, sharedNotes, sharperLine, sharperStep, shortPath, startTimes, toCheck, virtualState, wayQuery, wingetCommand, withSuggested, withWay } from './virtual.js';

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

describe('ready-made cuts', () => {
  it('say how much of them is here', () => {
    expect(haveOf({ have: 61, count: 61, episodes: true })).toBe('All 61 episodes');
    expect(haveOf({ have: 2, count: 3, episodes: false })).toBe('2 of 3 films');
    expect(plays(['Harbor Lights'])).toBe('Plays Harbor Lights from your library');
    expect(plays(['A', 'B'])).toBe('Plays A and B from your library');
    expect(plays(['A', 'B', 'C'])).toBe('Plays A and 2 more from your library');
    expect(leftOut(['A', 'B'])).toBe('Not in your library, so left out: A, B');
    expect(leftOut(['A', 'B', 'C', 'D', 'E'], 2)).toBe('Not in your library, so left out: A, B and 3 more');
  });
});

describe('joins', () => {
  const films = [
    { id: 'a', credits: 1288, duration: 1400 },
    { id: 'b', start: 80, credits: 1290, duration: 1400, joined: { mode: 'blend', at: 1287.4, end: 1287.4, begin: 81.25 } },
    { id: 'c', start: 90, duration: 1400, joined: { mode: 'straight', at: 2500 } },
    { id: 'd', duration: 1400 },
  ];

  it('says what each one does, and all of them in a line', () => {
    expect(joinText(films[1])).toBe('Blends at 21:27 of the movie');
    expect(joinText(films[2])).toBe('Follows straight on at 41:40 of the movie');
    expect(joinText(films[3])).toBe('Not made yet');
    expect(joinLine(films)).toBe('1 blend, 1 follows as it is.');
    expect(joinLine([films[0], films[1], films[1]])).toBe('2 blends.');
    expect(joinLine([films[0], films[3]])).toBe('They are made when the movie is prepared.');
  });

  it('moves a point from where the scenes really change', () => {
    expect(nudged(films, 1, 'credits', -1)[0].credits).toBe(1286.4);
    expect(nudged(films, 1, 'credits', -1, 15)[0].credits).toBe(1271.4);
    expect(nudged(films, 1, 'start', 1)[1].start).toBe(82.25);
    expect(nudged(films, 2, 'start', -1)[2].start).toBe(89); // no clip: from the saved point
    expect(nudged(films, 2, 'start', -200)[2].start).toBe(0.1);
    // being made again: from what was saved the last time, not from the old clip
    const saved = films.map((f, i) => (i === 0 ? { ...f, credits: 1290.5 } : f.joined ? { ...f, joined: { ...f.joined, old: true } } : f));
    expect(nudged(saved, 1, 'credits', 1)[0].credits).toBe(1291.5);
    expect(nudged(films, 2, 'credits', 500)[1].credits).toBe(1399.9);
  });

  it('is saved with its film', () => {
    expect(choiceOf({ key: 'k', episode: 'S01E02', join: 'cut' })).toMatchObject({ episode: 'S01E02', join: 'cut' });
    expect(choiceOf({ key: 'k', join: '', start: 4 })).toEqual({ key: 'k', credits: null, file: '', start: 4 });
  });
});

describe('fixable', () => {
  it('names the films a copy can be made of, and the room for all', () => {
    const f = (id, fix) => ({ id, fix });
    expect(fixable([f('a', null), f('b', { size: 300, why: '' }), f('c', { size: null, why: 'HDR' }), f('d', { size: 20 })])).toEqual([['b', 'd'], 320]);
    expect(fixable([f('a', null), { id: 'x' }])).toEqual([[], 0]);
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
  const avi = (n) => ({ film: n, text: 'its file is AVI: only MKV and MP4 films can be joined so far' });

  it('says shortly why a series cannot be joined', () => {
    const films = [film('One', 'a'), film('Gone', null), film('Two', 'b'), film('Three', 'c')];
    expect(reasons({ films, problems: [avi(0), avi(1), avi(2)] })).toBe('All 3 are AVI files');
    expect(reasons({ films, problems: [avi(0)] })).toBe('1 is an AVI file');
    // the number counts the films you have, so 2 is Three
    expect(reasons({ films, problems: [avi(0), avi(1), { film: 2, text: 'it has HDR10' }] })).toBe('2 are AVI files. Three: it has HDR10');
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
      set('Large', 'blocked', [film('O', 'o'), film('P', 'p')], { copies: { films: ['p'], size: 9e9 } }),
      set('Small', 'blocked', [film('Q', 'q'), film('R', 'r')], { copies: { films: ['q'], size: 2e9 } }),
      set('New', 'unchecked', [film('J', 'j'), film('K', 'k')]),
    ];
    const g = setGroups(sets);
    expect(g.ready.map((s) => s.name)).toEqual(['Grown', 'Whole', 'Gaps']);
    expect([g.some.length, g.blocked.length, g.unchecked.length]).toEqual([0, 1, 1]);
    expect(g.copy.map((s) => s.name)).toEqual(['Small', 'Large']);
    expect(needsCopies(g.copy[0].copies)).toBe('1 film needs a copy that fits, up to 2.0 GB');
    expect(needsCopies({ films: ['a', 'b'], size: 9.14e9 })).toBe('2 films need a copy that fits, up to 9.1 GB');
    expect(needsCopies({ films: ['a', 'a'], size: 1.2e9 }, 'episode')).toBe('2 episodes need a copy that fits, up to 1.2 GB');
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

describe('a show as one movie', () => {
  const ep = (episode, more = {}) => ({ key: 'folder:Harbor Lights', episode, season: Number(episode.slice(1, 3)), start: null, credits: null, ...more });
  const hint = { start: 84, credits: 1288.9, look: '' };

  it('offers finer frames, from its beginning or up to its end', () => {
    expect(startTimes(1300, 240, 10)).toHaveLength(24);
    expect(startTimes(25, 240, 10)).toEqual([0, 10, 20]);
    expect(coarseTimes(1300, 240, 10)[0]).toBe(1060);
    expect(fineTimes(84, 1300, 10, 1)).toEqual([74, 75, 76, 77, 78, 79, 80, 81, 82, 83, 84, 85]);
  });

  it('says how an episode plays', () => {
    expect(episodeLine(ep('S01E01', { credits: 1288.9 }), true, false, 0)).toBe('Plays from its beginning · stops at 21:28');
    expect(episodeLine(ep('S01E02', { start: 84, credits: 1288.9 }), false, false, 5)).toBe('Starts at 1:24 · stops at 21:33');
    expect(episodeLine(ep('S01E02'), false, false, 0)).toBe('Plays its opening · and its full credits');
    expect(episodeLine(ep('S01E03', { start: 84 }), false, true, 0)).toBe('Starts at 1:24 · to its end');
  });

  it('fills in only what is empty, and saves nothing else of an entry', () => {
    const mine = ep('S01E02', { start: 90, suggested: hint, title: 'x', id: 'y' });
    expect(isOpen(mine)).toBe(true);
    expect(choiceOf(withSuggested(mine))).toEqual({ key: 'folder:Harbor Lights', episode: 'S01E02', start: 90, credits: 1288.9, file: '' });
    expect(isOpen(withSuggested(mine))).toBe(false);
    expect(isOpen(ep('S01E02', { suggested: null }))).toBe(false);
    expect(choiceOf({ key: 'radarr:1', credits: 0, title: 'x' })).toEqual({ key: 'radarr:1', credits: 0, file: '' });
  });

  it('asks to check an odd one until it has points of its own', () => {
    const odd = { ...hint, look: 'No opening found.' };
    expect(toCheck(ep('S01E02', { suggested: odd }))).toBe(true);
    expect(toCheck(ep('S01E02', { suggested: odd, start: 84, credits: 1288.9 }))).toBe(true);
    expect(toCheck(ep('S01E02', { suggested: odd, start: 97 }))).toBe(false);
    expect(toCheck(ep('S01E02', { suggested: hint }))).toBe(false);
    expect(toCheck(ep('S01E02', { moved: true, suggested: null }))).toBe(true);
  });

  it('says a note that most episodes have only once', () => {
    const notes = [0, 1, 2, 3].map((film) => ({ film, text: 'edge' })).concat({ film: 2, text: 'early' });
    expect(sharedNotes(notes, 6)).toEqual([['edge', 4]]);
    expect(sharedNotes(notes, 20)).toEqual([]);
  });

  it('groups by season and puts an added episode where it belongs', () => {
    const films = ['S01E01', 'S01E03', 'S02E01'].map((e) => ep(e));
    expect(bySeason(films).map(([s, list]) => [s, list.map(([, i]) => i)])).toEqual([[1, [0, 1]], [2, [2]]]);
    expect(placeOf(films, 'S01E02')).toBe(1);
    expect(placeOf(films, 'S00E01')).toBe(3);
    expect(placeOf([...films, ep('S00E02')], 'S02E02')).toBe(3);
  });
});

describe('better copies', () => {
  const s = (over) => ({ on: false, made: 0, of: 61, playing: false, job: null, ...over });
  const job = (status, message = '') => ({ status, message });

  it('knows where they stand', () => {
    expect(sharperStep(undefined)).toBe('');
    expect(sharperStep(s())).toBe('none');
    expect(sharperStep(s({ made: 12 }))).toBe('partly');
    expect(sharperStep(s({ made: 61 }))).toBe('made');
    expect(sharperStep(s({ made: 61, playing: true }))).toBe('leaving'); // it is prepared without them
    expect(sharperStep(s({ on: true, made: 12, job: job('running') }))).toBe('making');
    expect(sharperStep(s({ on: true, job: job('failed') }))).toBe('failed');
    expect(sharperStep(s({ on: true, made: 12 }))).toBe('waiting');
    expect(sharperStep(s({ on: true, made: 61 }))).toBe('ready');
    expect(sharperStep(s({ on: true, made: 61, playing: true }))).toBe('playing');
  });

  it('says so', () => {
    expect(sharperLine(s())).toBe('');
    expect(sharperLine(s({ made: 12 }))).toBe('12 of 61 better copies made');
    expect(sharperLine(s({ on: true, job: job('running', 'S01E02 · 2 of 61') }))).toBe('S01E02 · 2 of 61');
    expect(sharperLine(s({ on: true, job: job('queued') }))).toBe('Waiting to start');
    expect(sharperLine(s({ on: true, made: 61, playing: true }))).toBe(''); // the switch shows it
    expect(copies(1, 'better ')).toBe('1 better copy');
    expect(copies(3)).toBe('3 copies');
    expect(shortPath('C:\\Users\\me\\FansCut\\data\\virtual\\sharper')).toBe('C:\\…\\virtual\\sharper');
    expect(shortPath('/srv/fanscut/data/virtual/sharper')).toBe('/…/virtual/sharper');
    expect(shortPath('D:\\copies')).toBe('D:\\copies');
  });

  it('swaps what does a step', () => {
    const steps = [{ id: 'clean', ways: [{ id: 'a' }, { id: 'b' }] }, { id: 'sharper', ways: [{ id: 'c' }] }];
    expect(withWay(steps, ['c'], 'clean', 'b')).toEqual(['b', 'c']);
    expect(withWay(steps, ['a', 'c'], 'clean', 'b')).toEqual(['b', 'c']);
    expect(withWay(steps, ['a', 'c'], 'sharper', '')).toEqual(['a']);
    expect(pickedSteps(steps, ['c']).map((x) => [x.id, x.way.id])).toEqual([['sharper', 'c']]);
  });

  it('asks for a picture', () => {
    expect(lookUrl('a1', { ways: ['soft', 'my model'], detail: 480, film: 2, t: 90, stage: 1 }))
      .toBe('/api/virtual/a1/sharper/look?way=soft&way=my+model&detail=480&film=2&t=90&stage=1');
    expect(wayQuery([], undefined)).toBe('way=&detail=0'); // nothing is picked, which is said too
  });
});

describe('virtualState', () => {
  const says = (c) => virtualState({ served: false, going: false, problems: 0, ...c })[0];
  it('says how a movie is doing', () => {
    expect(says({ served: true })).toBe('Ready to play');
    expect(says({ going: true })).toBe('Getting ready');
    expect(says({ problems: 1 })).toBe('Films don’t fit together');
    expect(says({})).toBe('Not made yet');
    expect(says({ served: true, going: true })).toBe('Ready to play'); // the last version plays meanwhile
  });
});
