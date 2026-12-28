import { describe, expect, it } from 'vitest';
import {
  clipTime, heard, isCovered, keepLength, layScene, levels, moveOverSound, nextOpen, playList, segLength, setEdge,
  setLevel, soundRun, soundRuns, takeOff,
} from './sound.js';

// a song of 60 s in film ONE, with scenes from TWO and SIX laid over it
const song = () => [{ src: 'ONE', start: 100, end: 160, audio: { fade_in: 1, fade_out: 2 } }];
const lay = (segs, at, length, start = 500, src = 'TWO') => layScene(segs, 0, at, length, { src, start }).segs;
const pictures = (segs) => segs.map((s) => `${s.src} ${s.start}-${s.end}`);

// the sound never moves: one stretch from 100 to 160, without a jump
function whole(segs, end = 160) {
  const run = soundRun(segs, 0);
  expect(run).toMatchObject({ from: 0, to: segs.length - 1, src: 'ONE', start: 100 });
  expect(run.end).toBeCloseTo(end, 3);
  let t = 100;
  for (const s of segs) { expect(heard(s).start).toBeCloseTo(t, 3); t += segLength(s); }
  expect(segs[0].audio.fade_in).toBe(1);
  expect(segs[segs.length - 1].audio.fade_out).toBe(2);
  expect(segs.slice(1).some((s) => s.audio?.fade_in)).toBe(false);
  expect(segs.slice(0, -1).some((s) => s.audio?.fade_out)).toBe(false);
}

describe('laying scenes over a sound', () => {
  it('swaps the picture of a stretch and leaves the sound whole', () => {
    const r = layScene(song(), 0, 10, 5, { src: 'TWO', start: 500, desc: 'The gold' });
    expect(pictures(r.segs)).toEqual(['ONE 100-110', 'TWO 500-505', 'ONE 115-160']);
    expect(r.segs[1]).toEqual({ src: 'TWO', start: 500, end: 505, desc: 'The gold', audio: { src: 'ONE', start: 110 } });
    expect([r.index, r.next]).toEqual([1, 15]);
    whole(r.segs);
  });

  it('covers scenes that were laid before, at the start, across and to the end', () => {
    let segs = lay(lay(song(), 0, 10), 10, 10, 700, 'SIX');
    expect(pictures(segs)).toEqual(['TWO 500-510', 'SIX 700-710', 'ONE 120-160']);
    segs = lay(segs, 5, 10, 900);
    expect(pictures(segs)).toEqual(['TWO 500-505', 'TWO 900-910', 'SIX 705-710', 'ONE 120-160']);
    segs = lay(segs, 50, 99, 30);
    expect(pictures(segs)[4]).toBe('TWO 30-40'); // it can't go on after the sound
    whole(segs);
  });

  it('leaves no flash of the old picture next to a new one', () => {
    const segs = lay(lay(song(), 0, 10), 10.1, 4.95);
    expect(pictures(segs).slice(0, 2)).toEqual(['TWO 500-510', 'TWO 500-505.05']);
    expect(lay(song(), 0.1, 59.85)).toHaveLength(1);
    whole(segs);
  });

  it('takes the crop, volume and toggle that are already there', () => {
    const all = [{ src: 'TWO', start: 0, end: 5, video: { crop: [0, 0.1, 1, 0.8], mirror: true } }];
    const mine = [{ ...song()[0], when: 'extras', audio: { volume: 0.5 } }];
    const { segs } = layScene(mine, 0, 10, 5, { src: 'TWO', start: 500 }, all);
    expect(segs[1]).toMatchObject({ when: 'extras', video: { crop: [0, 0.1, 1, 0.8] }, audio: { volume: 0.5 } });
    expect(segs[1].video.mirror).toBeUndefined();
  });

  it('says why it can not', () => {
    expect(layScene([], 0, 0, 5, { src: 'TWO', start: 0 }).error).toBeTruthy();
    expect(layScene(song(), 0, 60, 5, { src: 'TWO', start: 0 }).error).toMatch(/past the end/);
    expect(layScene(song(), 0, 5, 5, { src: 'TWO', start: 99.9, duration: 100 }).error).toMatch(/at least/);
    expect(layScene(song(), 0, 5, 9, { src: 'TWO', start: 97, duration: 100 }).next).toBe(8); // the film ends there
  });

  it('works inside a cut: only the picked sound changes', () => {
    const cut = [{ src: 'ONE', start: 0, end: 20 }, ...song(), { src: 'SIX', start: 5, end: 9 }];
    const { segs, index } = layScene(cut, 1, 10, 5, { src: 'TWO', start: 500 });
    expect(pictures(segs)).toEqual(['ONE 0-20', 'ONE 100-110', 'TWO 500-505', 'ONE 115-160', 'SIX 5-9']);
    expect(index).toBe(2);
    expect(soundRuns(segs)).toEqual([{ from: 1, to: 3, src: 'ONE', start: 100, end: 160, covered: 1 }]);
    expect(soundRuns(cut)).toEqual([]);
  });

  it('drops what belonged to the edges of a scene it cuts in two', () => {
    const cut = [{ ...song()[0], title: { text: 'A', duration: 2 }, xfade_ms: 200, anchors: { start: {} }, video: { fade_in: 1, fade_out: 1 } }];
    const { segs } = layScene(cut, 0, 10, 5, { src: 'TWO', start: 500 });
    expect(segs[0]).toMatchObject({ title: { text: 'A' }, xfade_ms: 200, video: { fade_in: 1 } });
    expect(segs[0].video.fade_out).toBeUndefined();
    expect(Object.keys(segs[2]).sort()).toEqual(['audio', 'end', 'src', 'start', 'video']);
    expect(segs[0].anchors).toBeUndefined();
  });

  it('leaves an end title at the end', () => {
    const title = { text: 'A', duration: 2, place: 'end' };
    const { segs } = layScene([{ ...song()[0], title }], 0, 10, 5, { src: 'TWO', start: 500 });
    expect(segs.map((s) => s.title)).toEqual([undefined, undefined, title]);
  });
});

describe('changing a scene that lies over a sound', () => {
  const three = () => lay(lay(song(), 10, 5), 15, 5, 700, 'SIX'); // ONE, TWO, SIX, ONE

  it('takes a scene off, and what was one stretch is one again', () => {
    const segs = lay(song(), 10, 5);
    expect(takeOff(segs, 1)).toEqual({ segs: song(), index: 0 });
    const off = takeOff(three(), 1);
    expect(pictures(off.segs)).toEqual(['ONE 100-115', 'SIX 700-705', 'ONE 120-160']);
    whole(off.segs);
    expect(takeOff(song(), 0)).toEqual({ segs: song(), index: 0 });
  });

  it('does not join two scenes the cut lists apart', () => {
    const cut = [{ src: 'ONE', start: 100, end: 110, desc: 'Before' }, { src: 'ONE', start: 110, end: 130, desc: 'After' }];
    const segs = layScene(cut, 0, 6, 4, { src: 'TWO', start: 500 }).segs;
    expect(takeOff(segs, 1).segs).toEqual(cut);
  });

  it('picks another moment without moving anything else', () => {
    const segs = setEdge(three(), 1, 'start', 520);
    expect(pictures(segs)).toEqual(['ONE 100-110', 'TWO 520-525', 'SIX 700-705', 'ONE 120-160']);
    whole(segs);
  });

  it('moves the cut to the next scene', () => {
    const later = setEdge(three(), 1, 'end', 507);
    expect(pictures(later)).toEqual(['ONE 100-110', 'TWO 500-507', 'SIX 702-705', 'ONE 120-160']);
    whole(later);
    const own = setEdge(three(), 3, 'start', 118); // the sound's own picture starts sooner
    expect(pictures(own)).toEqual(['ONE 100-110', 'TWO 500-505', 'SIX 700-703', 'ONE 118-160']);
    whole(own);
    const far = setEdge(three(), 1, 'end', 900); // no further than the next scene lasts
    expect(segLength(far[2])).toBeCloseTo(0.2);
    whole(far);
    whole(setEdge(three(), 1, 'end', 100));
    const early = setEdge(lay(lay(song(), 10, 5), 15, 5, 1), 1, 'end', 502); // it has 1 s before its start
    expect(pictures(early)[2]).toBe('TWO 0-6');
    whole(early);
  });

  it('makes the sound itself start or stop somewhere else at its ends', () => {
    const longer = setEdge(three(), 3, 'end', 170);
    whole(longer, 170);
    const sooner = setEdge(three(), 0, 'start', 95);
    expect(soundRun(sooner, 0)).toMatchObject({ start: 95, end: 160, covered: 2 });
  });

  it('moves a scene to another place over the sound', () => {
    const segs = moveOverSound(three(), 1, 2);
    expect(pictures(segs)).toEqual(['ONE 100-110', 'SIX 700-705', 'TWO 500-505', 'ONE 120-160']);
    whole(segs);
    whole(moveOverSound(three(), 3, 0));
    expect(moveOverSound(song(), 0, 0)).toBeNull(); // nothing is laid over it
    expect(moveOverSound([...three(), { src: 'SIX', start: 0, end: 5 }], 1, 4)).toBeNull();
  });

  it('keeps its place when it plays slower or holds its last frame', () => {
    const slow = keepLength({ ...three()[1], speed: 0.5 }, 5);
    expect(slow).toMatchObject({ start: 500, end: 502.5 });
    expect(segLength(slow)).toBe(5);
    const held = keepLength({ ...three()[1], hold: 2 }, 5);
    expect([held.end, segLength(held)]).toEqual([503, 5]);
    expect(segLength(keepLength({ ...three()[1], hold: 9 }, 5))).toBeCloseTo(5);
  });

  it('sets how the whole sound comes in, goes out and how loud it is', () => {
    let segs = setLevel(three(), 2, 'volume', 0.5);
    segs = setLevel(setLevel(segs, 1, 'fade_in', 3), 1, 'fade_out', 0);
    expect(levels(segs, soundRun(segs, 0))).toEqual({ fade_in: 3, fade_out: 0, volume: 0.5 });
    expect(segs.map((s) => s.audio.volume)).toEqual([0.5, 0.5, 0.5, 0.5]);
    expect(segs[3].audio).toEqual({ volume: 0.5 });
    expect(setLevel(segs, 0, 'volume', 1)[1].audio).toEqual({ src: 'ONE', start: 110 });
  });

  it('survives any order of edits', () => {
    let seed = 7;
    const rnd = (n) => { seed = (seed * 16807) % 2147483647; return (seed / 2147483647) * n; };
    for (let round = 0; round < 200; round += 1) {
      let segs = song();
      for (let step = 0; step < 25; step += 1) {
        const i = Math.floor(rnd(segs.length));
        const what = Math.floor(rnd(5));
        if (what < 2) segs = layScene(segs, i, rnd(60), rnd(9), { src: rnd(1) < 0.2 ? 'ONE' : 'TWO', start: rnd(900) }).segs || segs;
        else if (what === 2) segs = takeOff(segs, i).segs;
        else if (what === 3) segs = moveOverSound(segs, i, Math.floor(rnd(segs.length))) || segs;
        else if (i < segs.length - 1) segs = setEdge(segs, i, 'end', segs[i].end + rnd(6) - 3);
        whole(segs);
        for (const s of segs) expect(s.end - s.start).toBeGreaterThan(0.1);
      }
    }
  });
});

describe('what to do and play next', () => {
  it('finds the next stretch without a scene', () => {
    let segs = lay(song(), 0, 10);
    expect(nextOpen(segs, soundRun(segs, 0))).toEqual({ at: 10, length: 50 });
    expect(nextOpen(segs, soundRun(segs, 0), 30)).toEqual({ at: 30, length: 30 });
    segs = lay(segs, 10, 50);
    expect(nextOpen(segs, soundRun(segs, 0))).toBeNull();
    expect(segs.every(isCovered)).toBe(true);
  });

  it('plays pictures and sound in pieces that fit a preview', () => {
    const segs = lay(lay(song(), 20, 25), 45, 5, 700, 'SIX');
    const { pictures: shown, sounds: played, length } = playList(segs, soundRun(segs, 0));
    expect(length).toBe(60);
    for (const list of [shown, played]) {
      let t = 0;
      for (const p of list) { expect(p.at).toBeCloseTo(t, 2); expect(p.length).toBeLessThanOrEqual(9.5); t += p.length; }
      expect(t).toBeCloseTo(60, 2);
    }
    expect(shown.filter((p) => p.seg === 1).map((p) => p.from)).toEqual([500, 509.5, 519]);
    expect(played[1]).toEqual({ src: 'ONE', from: 109.5, at: 9.5, length: 9.5 });
    expect(clipTime(109.5)).toBe(114.5); // the app starts a preview 5 s before the time asked for
  });

  it('plays a slow scene slowly, and holds its last frame', () => {
    const [first, second, ...rest] = playList([{ src: 'TWO', start: 0, end: 6, speed: 0.5, hold: 1, audio: { src: 'ONE', start: 5 } }],
      { from: 0, to: 0, src: 'ONE', start: 5, end: 18, covered: 1 }).pictures;
    expect(first).toMatchObject({ from: 0, at: 0, length: 13, rate: 0.5 });
    expect([second, rest]).toEqual([undefined, []]);
  });
});
