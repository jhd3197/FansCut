// Scenes over a sound, in the editor: pick a song or a speech from x to y, then lay scenes
// over it. The sound stays whole whatever you do to the pictures (lib/sound.js).
import { useEffect, useRef, useState } from 'react';
import { fmtTime } from '../lib/time.js';
import { clipTime, heard, isCovered, layScene, levels, nextOpen, playList, segLength, setLevel, soundRun, soundRuns } from '../lib/sound.js';
import { TimeInput } from './TimeInput.jsx';
import { Num } from './SegmentFx.jsx';
import { enc } from './kit.jsx';
import './SoundPanel.css';

const NEW_LENGTH = 60;
const SCENE_LENGTH = 4;

function SourceSelect({ label, value, onChange, sources, name }) {
  return (
    <select className="sel" aria-label={label} value={value} onChange={(e) => onChange(e.target.value)}>
      {sources.map((s) => <option key={s} value={s}>{name(s) === s ? s : `${s} · ${name(s)}`}</option>)}
    </select>
  );
}

// Step 1: which sound, from where to where.
function PickSound({ doc, sources, name, durationOf, viewer, viewerT, look, onPick, onOpen }) {
  const [src, setSrc] = useState(viewer?.src || sources[0] || '');
  const [from, setFrom] = useState(viewer ? Math.round(viewerT * 10) / 10 : 0);
  const [to, setTo] = useState(null); // null: a minute, until you say where it ends
  const end = to ?? Math.min(from + NEW_LENGTH, durationOf(src) || Infinity);
  const wrong = end <= from ? 'It has to end after it starts'
    : durationOf(src) && end > durationOf(src) ? `${src} is only ${fmtTime(durationOf(src))} long` : null;
  const here = viewer?.src === src;
  const existing = doc.parts.flatMap((p, pi) => soundRuns(p.segments).map((run) => ({ pi, run })));
  return (
    <div className="snd">
      <p className="snd-say">Pick a song or a speech. It keeps playing while the scenes you lay over it change.</p>
      <div className="snd-row">
        <label className="snd-f snd-wide"><span>Sound from</span>
          <SourceSelect label="Sound from" value={src} sources={sources} name={name} onChange={(s) => { setSrc(s); setTo(null); }} /></label>
        <div className="snd-f"><span>Starts</span>
          <span className="snd-pair"><TimeInput label="Sound starts" value={from} onCommit={setFrom} />
            <button type="button" className="bt" disabled={!here} title="Use the time in the viewer" onClick={() => setFrom(Math.round(viewerT * 10) / 10)}>Viewer</button></span></div>
        <div className="snd-f"><span>Ends</span>
          <span className="snd-pair"><TimeInput label="Sound ends" value={end} onCommit={setTo} />
            <button type="button" className="bt" disabled={!here} title="Use the time in the viewer" onClick={() => setTo(Math.round(viewerT * 10) / 10)}>Viewer</button></span></div>
        <div className="snd-do">
          <button type="button" className="bt" disabled={!src} onClick={() => look(src, from)}>Hear the start</button>
          <button type="button" className="bt" disabled={!src || Boolean(wrong)} onClick={() => look(src, end)}>Hear the end</button>
          <button type="button" className="bt bp" disabled={!src || Boolean(wrong)} onClick={() => onPick({ src, start: from, end })}>Use this sound</button>
        </div>
      </div>
      {wrong && <p className="snd-say" role="alert" style={{ color: 'var(--danger)' }}>{wrong}</p>}
      {existing.length > 0 && (
        <div className="snd-row" style={{ alignItems: 'center' }}>
          <span className="snd-say">Already in this cut:</span>
          {existing.map(({ pi, run }) => (
            <button key={`${pi}-${run.from}`} type="button" className="bt" onClick={() => onOpen(pi, run.from)}>
              ♪ {run.src} {fmtTime(run.start)}–{fmtTime(run.end)}</button>
          ))}
        </div>
      )}
    </div>
  );
}

// Step 2: scenes over it, one after another.
function LayScenes({ doc, sel, sources, name, durationOf, viewer, viewerT, look, onChange, onPlay, onNew, place }) {
  const [draft, setDraft] = useState(null); // what you filled in, for the segment it was filled in on
  const segs = doc.parts[sel.pi].segments;
  const run = soundRun(segs, sel.si);
  const seg = segs[sel.si];
  const offset = segs.slice(run.from, sel.si).reduce((a, s) => a + segLength(s), 0);
  const total = segs.slice(run.from, run.to + 1).reduce((a, s) => a + segLength(s), 0);
  const all = doc.parts.flatMap((p) => p.segments);
  const key = `${sel.pi}:${sel.si}`;
  const other = viewer && viewer.src !== run.src ? viewer.src : sources.find((s) => s !== run.src) || run.src;
  const start = isCovered(seg)
    ? { src: seg.src, start: seg.start, at: offset, length: segLength(seg), desc: seg.desc || '' }
    : { src: draft?.src || other, start: draft?.start ?? 0, at: offset, length: Math.min(draft?.length || SCENE_LENGTH, segLength(seg)), desc: '' };
  const form = { ...(draft?.key === key ? draft : start), ...(place?.key === key ? { at: place.at } : {}) };
  const set = (patch) => setDraft({ ...form, ...patch, key });
  const level = levels(segs, run);
  const open = nextOpen(segs, run);
  const [error, setError] = useState(null);

  const lay = () => {
    const r = layScene(segs, sel.si, form.at, form.length || 0,
      { src: form.src, start: form.start, desc: form.desc.trim() || undefined, duration: durationOf(form.src) }, all);
    setError(r.error || null);
    if (r.error) return;
    const now = soundRun(r.segs, r.index);
    const next = Math.min(r.index + 1, now.to); // go on where this scene ends
    const from = form.start + (r.next - form.at);
    setDraft({ key: `${sel.pi}:${next}`, src: form.src, start: Math.round(from * 10) / 10, at: next > r.index ? r.next : form.at, length: form.length, desc: '' });
    onChange(sel.pi, r.segs, { pi: sel.pi, si: next }, form.src);
  };
  const sets = (field, v) => onChange(sel.pi, setLevel(segs, sel.si, field, v), sel, null, field);
  const replaces = isCovered(seg) && Math.abs(form.at - offset) < 0.05;
  return (
    <div className="snd">
      <div className="snd-row" style={{ alignItems: 'center' }}>
        <b className="snd-name">♪ {name(run.src)}</b>
        <span className="mono snd-say">{fmtTime(run.start)}–{fmtTime(run.end)} · {fmtTime(total)}</span>
        <span className="snd-say">{run.covered === 0 ? 'no scenes over it yet' : `${run.covered} ${run.covered === 1 ? 'scene' : 'scenes'} over it`}{run.covered > 0 && !open ? ', all covered' : ''}</span>
        <span className="snd-do">
          <button type="button" className="bt" onClick={() => onPlay(sel.pi, run, 0)}>▶ Play it</button>
          <button type="button" className="bt" onClick={() => onPlay(sel.pi, run, offset)} disabled={offset < 0.05} title="Play from the selected scene">▶ From here</button>
          <button type="button" className="bt" onClick={onNew}>Another sound</button>
        </span>
      </div>
      <div className="snd-row">
        <label className="snd-f snd-wide"><span>Scene from</span>
          <SourceSelect label="Scene from" value={form.src} sources={sources} name={name}
            onChange={(s) => { set({ src: s, start: 0 }); look(s, 0); }} /></label>
        <div className="snd-f"><span>Its moment</span>
          <span className="snd-pair"><TimeInput label="Scene moment" value={form.start} onCommit={(v) => { set({ start: v }); look(form.src, v); }} />
            <button type="button" className="bt" disabled={viewer?.src !== form.src} title="Use the time in the viewer" onClick={() => set({ start: Math.round(viewerT * 10) / 10 })}>Viewer</button>
            <button type="button" className="bt" onClick={() => look(form.src, form.start)}>Show</button></span></div>
        <div className="snd-f"><span>Over the sound at</span>
          <TimeInput label="Place in the sound" value={form.at} width={92} onCommit={(v) => set({ at: v })} /></div>
        <div className="snd-f"><span>For</span>
          <Num label="Scene seconds" value={form.length == null ? form.length : Math.round(form.length * 100) / 100} min={0.2} max={600} step={0.1} unit="s" onChange={(v) => set({ length: v })} /></div>
        <label className="snd-f snd-wide"><span>What it is</span>
          <input className="sel" aria-label="Scene description" placeholder="e.g. The gold" value={form.desc} onChange={(e) => set({ desc: e.target.value })} /></label>
        <div className="snd-do"><button type="button" className="bt bp" onClick={lay}>{replaces ? 'Put it in place of this one' : 'Lay it over the sound'}</button></div>
      </div>
      {error && <p className="snd-say" role="alert" style={{ color: 'var(--danger)' }}>{error}</p>}
      <div className="snd-row">
        <div className="snd-f"><span>Fade in</span><Num label="Sound fade in seconds" value={level.fade_in} min={0} max={30} step={0.5} unit="s" onChange={(v) => sets('fade_in', v)} /></div>
        <div className="snd-f"><span>Fade out</span><Num label="Sound fade out seconds" value={level.fade_out} min={0} max={30} step={0.5} unit="s" onChange={(v) => sets('fade_out', v)} /></div>
        <div className="snd-f"><span>Volume</span><Num label="Sound volume percent" value={Math.round(level.volume * 100)} min={0} max={200} step={5} unit="%" onChange={(v) => sets('volume', v == null ? null : v / 100)} /></div>
        <p className="snd-say snd-tip">Where there is no scene you see the picture that belongs to the sound.</p>
      </div>
    </div>
  );
}

export function SoundPanel({ doc, sel, sources, name, durationOf, viewer, viewerT, look, onAdd, onSelect, onChange, onPlay, onClose, place }) {
  const [picking, setPicking] = useState(false);
  const seg = sel ? doc.parts[sel.pi]?.segments[sel.si] : null;
  const pick = picking || !seg;
  const shared = { doc, sources, name, durationOf, viewer, viewerT, look };
  return (
    <section className="pn" aria-label="Scenes over a sound" style={{ margin: '0 6px' }}>
      <div className="ph">
        <span className="on">Scenes over a sound</span>
        {!pick && <span>under the selected scene: {heard(seg).src} {fmtTime(heard(seg).start, 1)}</span>}
        <button type="button" className="bt" style={{ marginLeft: 'auto' }} onClick={onClose} aria-label="Close scenes over a sound">✕</button>
      </div>
      {pick
        ? <PickSound {...shared} onPick={(s) => { setPicking(false); onAdd(s); }} onOpen={(pi, si) => { setPicking(false); onSelect(pi, si); }} />
        : <LayScenes {...shared} sel={sel} onChange={onChange} onPlay={onPlay} onNew={() => setPicking(true)} place={place} />}
    </section>
  );
}

const wait = (ms) => new Promise((done) => { setTimeout(done, ms); });

// One preview of the app, as a file in memory. The app makes 60 a minute at most: when that
// is reached, it is asked again a little later.
async function getClip(tid, src, from, gone) {
  for (let tries = 0; !gone(); tries += 1) {
    const r = await fetch(`/api/timelines/${enc(tid)}/sources/${enc(src)}/preview?t=${clipTime(from)}`);
    if (r.ok) return r.blob();
    if (r.status !== 429 || tries > 20) throw new Error(`No preview of ${src} at ${fmtTime(from)}`);
    await wait(4000);
  }
  return null;
}

// Plays the sound with its scenes before anything is built: the sound without a gap, and the
// small previews of the scenes switching at the right moment.
export function SoundPlayer({ tid, segs, run, from, onHere, onClose }) {
  const [list] = useState(() => {
    const l = playList(segs, run);
    const needed = (p) => p.at + p.length > from + 0.01;
    return { ...l, pictures: l.pictures.filter(needed), sounds: l.sounds.filter(needed), level: levels(segs, run) };
  });
  const [ready, setReady] = useState(0);
  const [urls, setUrls] = useState(null); // one per picture once all of it is here
  const [now, setNow] = useState(from);
  const [error, setError] = useState(null);
  const videos = useRef({});
  const clock = useRef(null); // () => seconds into the sound
  const need = list.pictures.length + list.sounds.length;

  useEffect(() => {
    let dead = false;
    const gone = () => dead;
    const made = [];
    const audio = new AudioContext();
    let timer = null;
    const load = async () => {
      const jobs = [
        ...list.sounds.map((p) => ({ p, sound: true })), ...list.pictures.map((p) => ({ p, sound: false })),
      ];
      const got = new Map();
      let missing = null;
      const work = async () => {
        while (jobs.length && !dead) {
          const { p, sound } = jobs.shift();
          try {
            const blob = await getClip(tid, p.src, p.from, gone);
            if (dead) return;
            if (sound) got.set(p, await audio.decodeAudioData(await blob.arrayBuffer()));
            else { const url = URL.createObjectURL(blob); made.push(url); got.set(p, url); }
          } catch (e) {
            if (sound) throw new Error(`The sound can't be played: ${e.message}. Save the cut first if its source is new.`, { cause: e });
            missing = e.message; // the rest can still play, with a black picture there
          }
          setReady((n) => n + 1);
        }
      };
      await Promise.all([work(), work(), work()]);
      if (dead) return;
      if (missing) setError(`${missing}. Save the cut first if its source is new.`);
      if (audio.state === 'suspended') await audio.resume();
      const begin = audio.currentTime + 0.3;
      const { fade_in, fade_out, volume } = list.level;
      const gain = audio.createGain();
      gain.connect(audio.destination);
      const when = (t) => begin + Math.max(0, t - from);
      const loud = (t) => volume * Math.min(1, fade_in ? t / fade_in : 1, fade_out ? (list.length - t) / fade_out : 1);
      gain.gain.setValueAtTime(loud(from), begin);
      if (fade_in > from) gain.gain.linearRampToValueAtTime(volume, when(fade_in));
      if (fade_out) {
        gain.gain.setValueAtTime(loud(Math.max(from, list.length - fade_out)), when(list.length - fade_out));
        gain.gain.linearRampToValueAtTime(0, when(list.length));
      }
      for (const p of list.sounds) {
        const node = audio.createBufferSource();
        node.buffer = got.get(p);
        node.connect(gain);
        const skip = Math.max(0, from - p.at);
        node.start(when(p.at), skip, p.length - skip);
      }
      clock.current = () => from + Math.max(0, audio.currentTime - begin);
      setUrls(list.pictures.map((p) => got.get(p) || null));
      timer = setInterval(() => {
        const t = clock.current();
        setNow(Math.min(t, list.length));
        if (t >= list.length) clearInterval(timer);
      }, 40);
    };
    load().catch((e) => { if (!dead) setError(e.message); });
    return () => {
      dead = true;
      clearInterval(timer);
      clock.current = null;
      audio.close();
      made.forEach((u) => URL.revokeObjectURL(u));
    };
  }, [tid, list, from]);

  const i = Math.max(0, list.pictures.findLastIndex((p) => p.at <= now + 0.001));
  useEffect(() => { // the picture on screen plays, the one after it waits on its first frame
    const p = list.pictures[i];
    const v = videos.current[i];
    if (!urls || !v || !clock.current) return;
    const at = (clock.current() - p.at) * p.rate;
    v.playbackRate = p.rate;
    if (at > 0.15) v.currentTime = at;
    v.play().catch(() => {});
  }, [i, urls, list]);
  const showing = list.pictures[i];
  useEffect(() => { // a held last frame, and the end
    const v = videos.current[i];
    if (v && showing && (now - showing.at >= showing.moves || now >= list.length)) v.pause();
  }, [now, i, showing, list]);

  return (
    <div className="snd-play">
      {urls && [i, i + 1].map((n) => (list.pictures[n] && urls[n]
        ? <video key={n} ref={(v) => { videos.current[n] = v; }} src={urls[n]} muted playsInline preload="auto" aria-hidden={n !== i}
          style={{ visibility: n === i ? 'visible' : 'hidden' }} /> : null))}
      {!urls && !error && (
        <span className="snd-wait" role="status">Getting the scenes ready: {ready} of {need}<br />
          <small>FansCut makes a small copy of each one. The next time it starts at once.</small></span>
      )}
      {error && <span className={urls ? 'snd-note' : 'snd-wait'} role="alert">{error}</span>}
      <div className="snd-bar">
        <button type="button" className="bt" onClick={onClose}>{now >= list.length ? 'Close' : 'Stop'}</button>
        <span className="mono">{fmtTime(now, 1)} / {fmtTime(list.length)}</span>
        <button type="button" className="bt" disabled={!urls || now >= list.length} onClick={() => onHere(Math.round(now * 10) / 10)}
          title="Stop, and start the next scene at this moment of the sound">Next scene starts here</button>
      </div>
    </div>
  );
}
