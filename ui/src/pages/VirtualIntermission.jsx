// What plays between two films of a virtual movie (/virtual/:id/intermission): fifty drawn
// scenes, each with the name of the film that comes next, or a plain card. The browser draws
// them (lib/intermissions) and FansCut keeps them.
import { useEffect, useRef, useState } from 'react';
import { useNavigate, useParams } from 'react-router';
import { api } from '../lib/api.js';
import { useAct, useCrumbRoot, usePageTitle } from '../lib/hooks.js';
import { byGroup } from '../lib/virtual.js';
import { canDraw, drawPlain, drawScenes, loadCards } from '../lib/intermissions/draw.js';
import { thumb } from '../lib/intermissions/thumbs.js';
import { Crumbs, Section, enc } from '../components/kit.jsx';
import { ErrorBox, Loading, Notice, Progress } from '../components/ui.jsx';
import { useApi } from '../lib/store.js';
import './Virtual.css';

const STILL = 4.4; // seconds in, where every scene shows its best
const calm = () => window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;

// The scene as it will play, over and over.
function Preview({ style, title, seconds }) {
  const canvas = useRef(null);
  const [draw, setDraw] = useState(null);
  const [error, setError] = useState(null);
  const [playing, setPlaying] = useState(() => !calm());
  const at = useRef(0);
  useEffect(() => {
    let gone = false;
    loadCards().then((fn) => { if (!gone) setDraw(() => fn); }, (e) => { if (!gone) setError(e); });
    return () => { gone = true; };
  }, []);
  useEffect(() => { at.current = playing ? 0 : STILL; }, [style]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!draw || !canvas.current) return undefined;
    const paint = () => (style === 'plain' ? drawPlain(canvas.current, at.current, title, seconds) : draw(canvas.current, style, at.current, title));
    if (!playing) {
      if (at.current < 1) at.current = STILL; // scenes fade in from black
      paint();
      return undefined;
    }
    let frame;
    let last = performance.now();
    const length = style === 'plain' ? seconds : 12;
    const step = (now) => {
      at.current = (at.current + (now - last) / 1000) % length;
      last = now;
      paint();
      frame = requestAnimationFrame(step);
    };
    frame = requestAnimationFrame(step);
    return () => cancelAnimationFrame(frame);
  }, [draw, style, title, seconds, playing]);
  return (
    <div className="scene-view">
      <canvas ref={canvas} width="1280" height="544" role="img" aria-label={`Preview of the intermission before ${title}`} />
      {error && <span className="scene-note">The preview could not load</span>}
      <button type="button" className="btn btn-sm scene-play" onClick={() => setPlaying((p) => !p)}>{playing ? 'Pause' : 'Play'}</button>
    </div>
  );
}

function Tile({ s, picked, used, onPick }) {
  return (
    <button type="button" className="scene" aria-pressed={picked} onClick={() => onPick(s.id)}>
      {s.id === 'plain' ? <span className="scene-plain" aria-hidden="true"><b>Intermission</b><span>Next: the film</span></span>
        : <img src={thumb(s.id)} alt="" width="480" height="204" loading="lazy" decoding="async" />}
      <span>{s.name}{used && <span className="muted"> · in use</span>}</span>
    </button>
  );
}

function Chooser({ v, styles, reload }) {
  const nav = useNavigate();
  const { act, msg, busy, clear } = useAct();
  const next = v.films.slice(1);
  const [style, setStyle] = useState(v.style);
  const [title, setTitle] = useState(next[0].title);
  const [done, setDone] = useState(null); // how much is drawn, 0 to 1
  const stop = useRef(null);
  useEffect(() => () => stop.current?.abort(), []);
  const used = v.intermission ? v.style : null;
  const all = [{ id: 'plain', name: 'Plain card' }, ...styles];
  const name = all.find((s) => s.id === style)?.name;

  const use = () => act(async () => {
    stop.current = new AbortController();
    const { signal } = stop.current;
    try {
      if (style !== 'plain') {
        const { titles } = await api(`/virtual/${enc(v.id)}/undrawn?style=${enc(style)}`);
        setDone(0);
        await drawScenes(style, titles, { signal, onProgress: setDone });
      }
      if (signal.aborted) return;
      await api(`/virtual/${enc(v.id)}`, { method: 'PUT', body: { style, intermission: true } });
      await reload();
      nav(`/virtual/${enc(v.id)}`);
      window.scrollTo(0, 0);
    } finally {
      if (!signal.aborted) setDone(null);
    }
  });

  return (
    <>
      <Notice msg={msg} onClose={clear} />
      <div className="scene-top">
        <Preview style={style} title={title} seconds={v.intermission_seconds} />
        <div className="scene-side">
          <h2>{name}</h2>
          <label className="lab" htmlFor="scene-film">Shown before</label>
          <select id="scene-film" className="inp" value={title} onChange={(e) => setTitle(e.target.value)}>
            {next.map((f) => <option key={f.id} value={f.title}>{f.title}</option>)}
          </select>
          {done != null ? (
            <div role="status" className="scene-drawing">
              <Progress value={done} />
              <span className="muted">Drawing {next.length === 1 ? 'it' : `${next.length} of them, one for each film`}. Keep this page open.</span>
            </div>
          ) : (
            <button type="button" className="btn btn-primary" disabled={busy || style === used || (style !== 'plain' && !canDraw())} onClick={use}>
              {style === used ? 'In use' : `Use ${name}`}
            </button>
          )}
          {!canDraw() && <span className="tiny c-warn">This browser can’t draw the scenes. Open the page in a current Chrome, Edge, Firefox or Safari.</span>}
        </div>
      </div>
      <div className="scenes">
        <Tile s={all[0]} picked={style === 'plain'} used={used === 'plain'} onPick={setStyle} />
      </div>
      {byGroup(styles).map(([group, list]) => (
        <Section key={group} id={`g-${group}`} title={group}>
          <div className="scenes">
            {list.map((s) => <Tile key={s.id} s={s} picked={style === s.id} used={used === s.id} onPick={setStyle} />)}
          </div>
        </Section>
      ))}
    </>
  );
}

export function VirtualIntermission() {
  const { id } = useParams();
  const q = useApi(`/virtual/${enc(id)}`);
  const known = useApi('/virtual/intermissions');
  const crumb = useCrumbRoot(['Virtual movies', '/virtual']);
  const v = q.data;
  usePageTitle(v ? `Between the ${v.series ? 'episodes' : 'films'} of ${v.title}` : null);
  if (!v || !known.data) {
    const failed = q.error ? q : known.error ? known : null;
    return <div className="page">{failed ? <ErrorBox error={failed.error} onRetry={failed.reload} /> : <Loading />}</div>;
  }
  return (
    <div className="page virt">
      <Crumbs items={[crumb.root, [v.title, `/virtual/${enc(id)}`], [`Between ${v.series ? 'episodes' : 'films'}`]]} />
      <header className="virt-head">
        <div>
          <h1>Between the {v.series ? 'episodes' : 'films'}</h1>
          <span className="muted">Twelve quiet seconds with the name of the film that comes next.</span>
        </div>
      </header>
      <Chooser v={v} styles={known.data.styles} reload={q.reload} />
    </div>
  );
}
