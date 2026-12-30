// @ts-check
// Scenes over a sound: a song or a speech from one film runs on while the pictures change.
// Kept free of React so it can be tested.
//
// A cut file has no field for this. A scene that is laid over a sound is a segment with
// `audio: {src, start}`, and the sound carries on because each start follows the last one.
// So an edit here never moves the sound: it swaps the picture of a stretch, or moves the
// moment one picture changes to the next.

/**
 * @typedef {{src?: string, start?: number, fade_in?: number, fade_out?: number, volume?: number}} Audio
 * @typedef {{src: string, start: number, end: number, desc?: string, when?: string, speed?: number,
 *   hold?: number, audio?: Audio, video?: any, transition?: any, title?: any, j_cut?: number,
 *   l_cut?: number, xfade_ms?: number, anchors?: any, note?: string}} Segment
 * @typedef {{from: number, to: number, src: string, start: number, end: number, covered: number}} Run
 */

const NEAR = 0.05; // two times closer than this are the same moment (a cut file rounds to 1 ms)
export const SHORTEST = 0.2; // a shorter scene is a flash, so the edges next to it close up
const round3 = (/** @type {number} */ v) => Math.round(v * 1000) / 1000;
const near = (/** @type {number} */ a, /** @type {number} */ b) => Math.abs(a - b) <= NEAR;

/** Seconds a segment takes in the cut: speed and a held last frame count. @param {Segment} s */
export const segLength = (s) => Math.max(0, (s.end ?? 0) - (s.start ?? 0)) / (s.speed || 1) + (s.hold || 0);

/** What is heard under a segment, and from which moment. @param {Segment} s */
export const heard = (s) => (s.audio?.src
  ? { src: s.audio.src, start: s.audio.start || 0 }
  : { src: s.src, start: s.start });

/** Does it show another picture than the one its sound belongs to? @param {Segment} s */
export const isCovered = (s) => Boolean(s.audio?.src)
  && !(s.audio?.src === s.src && near(s.audio?.start || 0, s.start));

/** Where in its file the sound under a segment stops. @param {Segment} s */
const heardEnd = (s) => (s.audio?.src ? (s.audio.start || 0) + segLength(s) : s.end);

/**
 * The stretch of one unbroken sound that segment `i` is in; null when there is no such
 * segment. `covered` counts the scenes laid over it.
 * @param {Segment[]} segs @param {number} i @returns {Run | null}
 */
export function soundRun(segs, i) {
  if (!segs?.[i]) return null;
  const joined = (/** @type {number} */ k) => {
    const [a, b] = [segs[k - 1], segs[k]];
    return heard(a).src === heard(b).src && near(heardEnd(a), heard(b).start);
  };
  let from = i;
  let to = i;
  while (from > 0 && joined(from)) from -= 1;
  while (to < segs.length - 1 && joined(to + 1)) to += 1;
  const first = heard(segs[from]);
  return { from, to, src: first.src, start: first.start, end: heardEnd(segs[to]),
    covered: segs.slice(from, to + 1).filter(isCovered).length };
}

/** Every sound of a list of segments that has scenes laid over it. @param {Segment[]} segs */
export function soundRuns(segs) {
  /** @type {Run[]} */
  const out = [];
  for (let i = 0; i < (segs || []).length;) {
    const run = /** @type {Run} */ (soundRun(segs, i));
    if (run.covered) out.push(run);
    i = run.to + 1;
  }
  return out;
}

/** The piece of a segment from `a` to `b` seconds after it starts. @param {Segment} s @param {number} a @param {number} b @returns {Segment} */
function piece(s, a, b) {
  const whole = segLength(s);
  const [opens, closes] = [a <= 0.001, b >= whole - 0.001];
  if (opens && closes) return s;
  const speed = s.speed || 1;
  const play = (s.end - s.start) / speed; // after this, the last frame is held
  const last = Math.min(b, play);
  const first = Math.min(a, last - 0.05);
  const out = structuredClone(s);
  out.start = round3(s.start + Math.max(first, 0) * speed);
  out.end = round3(s.start + last * speed);
  const hold = round3((b - a) - (last - Math.max(first, 0)));
  if (hold > 0.001) out.hold = hold; else delete out.hold;
  if (out.audio?.src) out.audio.start = round3((s.audio?.start || 0) + a);
  delete out.anchors; // they were made for the old edges
  if (!opens) { // it no longer starts the way the whole one did
    for (const k of /** @type {const} */ (['transition', 'j_cut', 'l_cut', 'xfade_ms'])) delete out[k];
    if (out.title?.place !== 'end') delete out.title;
    if (out.audio) delete out.audio.fade_in;
    if (out.video) delete out.video.fade_in;
  }
  if (!closes) {
    if (out.title?.place === 'end') delete out.title;
    if (out.audio) delete out.audio.fade_out;
    if (out.video) delete out.video.fade_out;
  }
  return tidy(out);
}

/** Without the objects that ended up empty. @param {Segment} s @returns {Segment} */
function tidy(s) {
  if (s.audio && !Object.keys(s.audio).length) delete s.audio;
  if (s.video && !Object.keys(s.video).length) delete s.video;
  return s;
}

/** The crop the cut already uses for this film: black bars stay off a new scene too. @param {Segment[]} all @param {string} src */
const cropOf = (all, src) => all.find((s) => s.src === src && s.video?.crop)?.video.crop;

/**
 * Lay a scene over the sound that segment `i` belongs to: from `at` seconds into that sound,
 * for `length` seconds. What was there makes way, the sound stays as it is.
 * @param {Segment[]} segs @param {number} i @param {number} at @param {number} length
 * @param {{src: string, start: number, desc?: string, duration?: number}} scene
 * @param {Segment[]} [all] every segment of the cut, to copy the film's crop from
 * @returns {{segs: Segment[], index: number, next: number, error?: undefined} | {error: string}}
 *   `next`: seconds into the sound where the new scene ends
 */
export function layScene(segs, i, at, length, scene, all = segs) {
  const run = soundRun(segs, i);
  if (!run) return { error: 'Pick the sound first' };
  const mine = segs.slice(run.from, run.to + 1);
  /** @type {number[]} */
  const edges = [0];
  for (const s of mine) edges.push(round3(edges[edges.length - 1] + segLength(s)));
  const total = edges[edges.length - 1];
  const start = round3(scene.start);
  let a = round3(Math.max(0, at)); // whole milliseconds all the way: rounding later would add up
  if (a > total - SHORTEST) return { error: 'That is past the end of the sound' };
  let b = Math.min(total, a + length);
  if (scene.duration) b = Math.min(b, a + scene.duration - start);
  b = round3(b);
  // no flash of the old picture is left next to the new one
  a = edges.find((e) => e <= a + 0.001 && a - e < SHORTEST) ?? a;
  const close = edges.find((e) => e >= b - 0.001 && e - b < SHORTEST);
  if (close != null && !(scene.duration && start + close - a > scene.duration)) b = close;
  if (b - a < SHORTEST) return { error: `A scene needs at least ${SHORTEST} seconds` };

  const under = mine.find((_s, k) => edges[k + 1] > a + 0.001) || mine[0];
  const crop = cropOf(all, scene.src);
  /** @type {Audio} */
  const audio = { src: run.src, start: round3(run.start + a) };
  if (under.audio?.volume != null) audio.volume = under.audio.volume;
  if (a <= 0 && mine[0].audio?.fade_in) audio.fade_in = mine[0].audio.fade_in;
  const last = mine[mine.length - 1];
  if (b > total - 0.001 && last.audio?.fade_out) audio.fade_out = last.audio.fade_out;
  /** @type {Segment} */
  const laid = { src: scene.src, start, end: round3(start + b - a), audio };
  if (scene.desc) laid.desc = scene.desc;
  if (crop) laid.video = { crop: [...crop] };
  if (under.when) laid.when = under.when;
  if (a <= 0 && mine[0].xfade_ms) laid.xfade_ms = mine[0].xfade_ms; // how the sound itself comes in

  /** @type {Segment[]} */
  const out = [];
  let index = -1;
  mine.forEach((s, k) => {
    const [from, to] = [edges[k], edges[k + 1]];
    if (from < a - 0.001) out.push(piece(s, 0, Math.min(to, a) - from));
    if (to > a + 0.001 && index < 0) { index = out.length; out.push(laid); }
    if (to > b + 0.001) out.push(piece(s, Math.max(from, b) - from, to - from));
  });
  return { segs: [...segs.slice(0, run.from), ...out, ...segs.slice(run.to + 1)],
    index: run.from + index, next: round3(b) };
}

/** Nothing but a stretch of film and its own sound, so two that touch can be one again. @param {Segment} s */
const isBare = (s) => !s.audio?.src && !s.speed && !s.hold && !s.title && !s.transition && !s.j_cut
  && !s.l_cut && Object.keys(s.video || {}).every((k) => k === 'crop');

/**
 * Take a laid scene off again: the picture that belongs to the sound comes back.
 * @param {Segment[]} segs @param {number} i @param {Segment[]} [all]
 * @returns {{segs: Segment[], index: number}}
 */
export function takeOff(segs, i, all = segs) {
  const s = segs[i];
  if (!s || !isCovered(s)) return { segs, index: i };
  const { src, start } = heard(s);
  /** @type {Segment} */
  const own = { src, start: round3(start), end: round3(start + segLength(s)) };
  const { fade_in, fade_out, volume } = /** @type {Audio} */ (s.audio);
  own.audio = {};
  if (fade_in) own.audio.fade_in = fade_in;
  if (fade_out) own.audio.fade_out = fade_out;
  if (volume != null) own.audio.volume = volume;
  const crop = cropOf(all, src);
  if (crop) own.video = { crop: [...crop] };
  if (s.when) own.when = s.when;
  if (s.xfade_ms) own.xfade_ms = s.xfade_ms;
  const out = [...segs];
  out[i] = tidy(own);
  let index = i;
  const joins = (/** @type {Segment | undefined} */ a, /** @type {Segment | undefined} */ b) => a && b
    && isBare(a) && isBare(b) && a.src === b.src && near(a.end, b.start) && a.when === b.when
    && (!a.desc || !b.desc || a.desc === b.desc) // two scenes of the cut stay two
    && !a.audio?.fade_out && !b.audio?.fade_in && (a.audio?.volume ?? 1) === (b.audio?.volume ?? 1);
  const merge = (/** @type {number} */ k) => {
    const [a, b] = [out[k], out[k + 1]];
    const one = structuredClone(a);
    one.end = b.end;
    if (!a.desc && b.desc) one.desc = b.desc;
    if (b.audio?.fade_out) one.audio = { ...one.audio, fade_out: b.audio.fade_out };
    delete one.anchors;
    out.splice(k, 2, one);
  };
  if (joins(out[index - 1], out[index])) { index -= 1; merge(index); }
  if (joins(out[index], out[index + 1])) merge(index);
  return { segs: out, index };
}

/**
 * Change where a scene starts or ends while the sound stays put. `start` of a laid scene
 * picks another moment of its film, as long as before. `end` moves the cut to the next
 * scene, which gives or takes the time. The picture of the sound itself can't pick another
 * moment, so its `start` moves the cut before it.
 * @param {Segment[]} segs @param {number} i @param {'start' | 'end'} edge @param {number} value
 * @returns {Segment[]}
 */
export function setEdge(segs, i, edge, value) {
  const run = soundRun(segs, i);
  const s = segs[i];
  if (!run || !s) return segs;
  value = round3(value);
  if (edge === 'start' && isCovered(s)) {
    const out = [...segs];
    const start = Math.max(0, value);
    out[i] = { ...s, start: round3(start), end: round3(start + s.end - s.start) };
    delete out[i].anchors;
    return out;
  }
  if (edge === 'start') {
    if (i > run.from) return moveCut(segs, i - 1, value - s.start, run);
    const by = Math.max(-s.start, Math.min(value - s.start, segLength(s) - SHORTEST)); // the sound starts there now
    const out = [...segs];
    out[i] = { ...s, start: round3(s.start + by) };
    if (s.audio?.src) out[i].audio = { ...s.audio, start: round3((s.audio.start || 0) + by) };
    delete out[i].anchors;
    return out;
  }
  return moveCut(segs, i, (value - s.end) / (s.speed || 1), run);
}

/** Move the cut after segment `i` by `by` seconds. @param {Segment[]} segs @param {number} i @param {number} by @param {Run} run */
function moveCut(segs, i, by, run) {
  const s = segs[i];
  const next = i < run.to ? segs[i + 1] : null;
  let d = Math.max(by, SHORTEST - segLength(s));
  if (next) {
    d = Math.min(d, segLength(next) - SHORTEST);
    d = Math.max(d, -next.start / (next.speed || 1)); // its film has nothing before 0:00
  }
  d = round3(d);
  const out = [...segs];
  out[i] = { ...s, end: round3(s.end + d * (s.speed || 1)) };
  delete out[i].anchors;
  if (next) {
    out[i + 1] = { ...next, start: round3(next.start + d * (next.speed || 1)) };
    if (next.audio?.src) out[i + 1].audio = { ...next.audio, start: round3((next.audio.start || 0) + d) };
    delete out[i + 1].anchors;
  }
  return out;
}

/**
 * A new speed or a held frame: the scene still covers the same stretch of the sound, so it
 * uses less or more of its film.
 * @param {Segment} s with its new speed or hold @param {number} length @returns {Segment}
 */
export function keepLength(s, length) {
  const hold = Math.min(s.hold || 0, Math.max(0, length - 0.05));
  const out = { ...s, end: round3(s.start + (length - hold) * (s.speed || 1)) };
  if (hold) out.hold = round3(hold);
  return out;
}

/**
 * Move a scene to another place over the same sound. Null when `to` is not over it: then the
 * scene takes its sound along, as any segment does.
 * @param {Segment[]} segs @param {number} from @param {number} to @returns {Segment[] | null}
 */
export function moveOverSound(segs, from, to) {
  const run = soundRun(segs, from);
  if (!run || !run.covered || to < run.from || to > run.to) return null;
  const mine = segs.slice(run.from, run.to + 1);
  const fade_in = mine[0].audio?.fade_in;
  const fade_out = mine[mine.length - 1].audio?.fade_out;
  const [moved] = mine.splice(from - run.from, 1);
  mine.splice(to - run.from, 0, moved);
  let at = run.start;
  const out = mine.map((s, k) => {
    const audio = { ...s.audio, src: run.src, start: round3(at) };
    delete audio.fade_in;
    delete audio.fade_out;
    if (k === 0 && fade_in) audio.fade_in = fade_in;
    if (k === mine.length - 1 && fade_out) audio.fade_out = fade_out;
    at += segLength(s);
    return { ...s, audio };
  });
  return [...segs.slice(0, run.from), ...out, ...segs.slice(run.to + 1)];
}

/**
 * How the whole sound comes in, goes out and how loud it is.
 * @param {Segment[]} segs @param {number} i @param {'fade_in' | 'fade_out' | 'volume'} field
 * @param {number | null} value @returns {Segment[]}
 */
export function setLevel(segs, i, field, value) {
  const run = soundRun(segs, i);
  if (!run) return segs;
  const neutral = value == null || Number.isNaN(value) || value === (field === 'volume' ? 1 : 0);
  return segs.map((s, k) => {
    if (k < run.from || k > run.to) return s;
    if (field === 'fade_in' && k !== run.from) return s;
    if (field === 'fade_out' && k !== run.to) return s;
    const audio = { ...s.audio };
    if (neutral) delete audio[field]; else audio[field] = value;
    return tidy({ ...s, audio });
  });
}

/** How the whole sound is set now. @param {Segment[]} segs @param {Run} run */
export const levels = (segs, run) => ({
  fade_in: segs[run.from].audio?.fade_in ?? 0,
  fade_out: segs[run.to].audio?.fade_out ?? 0,
  volume: segs[run.from].audio?.volume ?? 1,
});

/**
 * Where the next scene goes: the first stretch from `after` on that still shows the sound's
 * own picture. Null when all of it is covered.
 * @param {Segment[]} segs @param {Run} run @param {number} [after] seconds into the sound
 */
export function nextOpen(segs, run, after = 0) {
  let at = 0;
  for (const s of segs.slice(run.from, run.to + 1)) {
    const end = at + segLength(s);
    if (!isCovered(s) && end > after + SHORTEST) {
      const from = Math.max(at, after);
      return { at: round3(from), length: round3(end - from) };
    }
    at = end;
  }
  return null;
}

// The app makes previews of 10 seconds. Pieces are a little shorter, so one never runs out
// before the next one takes over.
export const CLIP = 9.5;

/**
 * What to play for a sound with its scenes, before anything is built: the pictures one after
 * another, and the sound in pieces. `at` and `length` are seconds in the sound, `from` is the
 * moment in the film, `rate` how fast its picture plays, and after `moves` seconds it holds
 * its last frame.
 * @param {Segment[]} segs @param {Run} run
 */
export function playList(segs, run) {
  /** @type {{seg: number, src: string, from: number, at: number, length: number, moves: number, rate: number}[]} */
  const pictures = [];
  let at = 0;
  segs.slice(run.from, run.to + 1).forEach((s, k) => {
    const [rate, length] = [s.speed || 1, segLength(s)];
    const play = length - (s.hold || 0); // the player holds the last frame by itself
    for (let done = 0; done < play - 0.001;) {
      const step = Math.min(CLIP / rate, play - done);
      const last = done + step >= play - 0.001;
      pictures.push({ seg: run.from + k, src: s.src, from: round3(s.start + done * rate), at: round3(at + done),
        length: round3(last ? length - done : step), moves: round3(step), rate });
      done += step;
    }
    at += length;
  });
  /** @type {{src: string, from: number, at: number, length: number}[]} */
  const sounds = [];
  for (let t = 0; t < at - 0.001; t += CLIP) {
    sounds.push({ src: run.src, from: round3(run.start + t), at: round3(t), length: round3(Math.min(CLIP, at - t)) });
  }
  return { pictures, sounds, length: round3(at) };
}

/** The preview that starts at `from`: the app makes them from 5 seconds before the time asked for. @param {number} from */
export const clipTime = (from) => round3(from + 5);
