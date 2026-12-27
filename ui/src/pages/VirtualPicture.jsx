// A better picture for a virtual movie (/virtual/:id/picture): what can be done to it as a list
// of steps to turn on, and what each of them does to a picture of the film.
import { useState } from 'react';
import { Link, useParams } from 'react-router';
import { api } from '../lib/api.js';
import { useAct, useCrumbRoot, usePageTitle, usePoll } from '../lib/hooks.js';
import { fmtTime } from '../lib/time.js';
import { MOMENTS, copies, fmtBytes, lookUrl, pickedSteps, sharperStep, shortPath, wayQuery, withWay } from '../lib/virtual.js';
import { Info, PageTitle } from '../components/Info.jsx';
import { Crumbs, Seg, enc, hm } from '../components/kit.jsx';
import { ConfirmButton, ErrorBox, Loading, Notice, Progress } from '../components/ui.jsx';
import { Switch } from '../components/v2.jsx';
import { useApi } from '../lib/store.js';
import { Copy } from './VirtualPlex.jsx';
import { HOME, SharperStatus, SharperSwitch, nounOf, useVirtual } from './Virtual.jsx';
import './Virtual.css';

const going = (tool) => ['queued', 'running'].includes(tool.job?.status);

// A tool that isn't there yet: one button, or the way by hand where FansCut has no button for it.
// `more`: others are there already.
function Tool({ tool, folder, get, reload, busy, more }) {
  const link = <a href={tool.home} target="_blank" rel="noreferrer">{tool.name}</a>;
  return (
    <div className={more ? 'tool step' : 'tool'}>
      <span className="tool-name"><b>{tool.name}</b><span className="muted">{tool.about}</span></span>
      {going(tool) && <span className="tool-go" role="status"><Progress value={tool.job.progress} /><span className="tiny muted">{tool.job.message || 'Waiting to start'}</span></span>}
      {!going(tool) && tool.auto && !tool.why && (
        <span className="row">
          <button type="button" className={more ? 'btn' : 'btn btn-primary'} disabled={busy} onClick={() => get(tool.id)}>Get it, {fmtBytes(tool.size)}</button>
          <Info about={tool.name}>FansCut downloads {link} from its makers and keeps it in its own folder. {tool.terms}. You need it only once.</Info>
        </span>
      )}
      {tool.job?.status === 'failed' && <span className="state state-look">{tool.job.message}</span>}
      {tool.why && <span className="state state-look">{tool.why}</span>}
      {!tool.auto && (
        <ol className="virt-steps">
          <li><a className="btn" href={tool.home} target="_blank" rel="noreferrer">Open its page</a> and take the file for your system, under Assets</li>
          <li>Unpack it into this folder<Copy label="the folder" text={folder} /></li>
          <li><button type="button" className="btn" disabled={busy} onClick={reload}>It is there now</button></li>
        </ol>
      )}
    </div>
  );
}

// The same picture twice, on top of each other. Dragging anywhere on it moves the line between
// them: the range input lies over the whole picture. The two before stay until new ones are there.
function Compare({ urls, names, close, shape, at, setAt }) {
  const [shown, setShown] = useState(null); // { urls, names } that are there
  const [seen, setSeen] = useState({}); // url -> 'ok' or 'bad'
  const next = urls.join(' ');
  const waits = shown?.urls.join(' ') !== next;
  const bad = urls.some((u) => seen[u] === 'bad');
  const mark = (url, how) => () => {
    const now = { ...seen, [url]: how };
    setSeen(now);
    if (urls.every((u) => now[u] === 'ok')) setShown({ urls, names });
  };
  const two = shown && [['cmp-old', 0], ['cmp-new', 1]].filter(([, i]) => shown.urls[i]);
  return (
    <div className={close ? 'cmp cmp-close' : 'cmp'} style={{ '--at': shown?.urls.length === 1 ? '100%' : `${at}%`, aspectRatio: shape.join(' / ') }}>
      {two?.map(([side, i]) => <span key={side} className={side}><img src={shown.urls[i]} alt="" /><b>{shown.names[i]}</b></span>)}
      {shown?.urls.length === 2 && (
        <>
          <input type="range" min="0" max="100" value={at} aria-label={`${shown.names[0]} or ${shown.names[1]}`} onChange={(e) => setAt(Number(e.target.value))} />
          <span className="cmp-knob" aria-hidden="true">
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round"><path d="M8 7l-5 5 5 5M16 7l5 5-5 5" /></svg>
          </span>
        </>
      )}
      {waits && <span className="cmp-next">{urls.map((u) => <img key={u} src={u} alt="" onLoad={mark(u, 'ok')} onError={mark(u, 'bad')} />)}</span>}
      {waits && <span className="cmp-wait" role="status"><span>{bad ? 'This picture could not be drawn' : 'Drawing it'}</span></span>}
    </div>
  );
}

function Look({ v, s, on }) {
  const [film, setFilm] = useState(0);
  const [n, setN] = useState(0);
  const [at, setAt] = useState(50);
  const [show, setShow] = useState('close');
  const [only, setOnly] = useState(''); // one step, or all of them
  const t = Math.round((s.films[film]?.duration || 0) * MOMENTS[n % MOMENTS.length]);
  const k = on.findIndex((x) => x.id === only);
  const [from, to] = k < 0 ? [0, on.length] : [k, k + 1];
  const url = (stage) => lookUrl(v.id, { ways: s.ways, detail: s.detail, film, t, stage });
  const hdr = on[to - 1]?.id === 'hdr';
  return (
    <div className="cmp-side">
      <Compare
        urls={on.length ? [url(from), url(to)] : [url(0)]}
        names={on.length ? [from ? 'Before' : 'Original', on.length > 1 && k < 0 ? 'All steps' : on[to - 1].name] : ['Original']}
        close={show === 'close'} shape={s.from} at={at} setAt={setAt}
      />
      {hdr && !window.matchMedia?.('(dynamic-range: high)').matches && <span className="tiny state state-look">This screen can’t show HDR, so it looks different on your TV</span>}
      <div className="row wrap">
        <select className="input" aria-label={`Which ${nounOf(v)}`} value={film} onChange={(e) => setFilm(Number(e.target.value))}>
          {s.films.map((f, i) => <option key={f.id} value={i}>{f.title}</option>)}
        </select>
        <button type="button" className="btn" title={`Now at ${fmtTime(t)}`} onClick={() => setN(n + 1)}>Another moment</button>
        <Seg label="Show" options={[['close', 'Close up'], ['whole', 'Whole']]} value={show} onChange={setShow} />
        {on.length > 1 && <Seg label="What it shows" options={[['', 'All steps'], ...on.map((x) => [x.id, x.name])]} value={k < 0 ? '' : only} onChange={setOnly} />}
      </div>
    </div>
  );
}

function Step({ step, s, pick, children }) {
  const way = step.ways.find((w) => s.ways.includes(w.id));
  const from = s.tools.find((x) => !x.found && x.steps.includes(step.id));
  const turn = () => pick(way ? '' : (step.ways.find((w) => w.usual) || step.ways[0]).id);
  return (
    <div className="step">
      <div className="step-head">
        <Switch on={way} onChange={turn} label={step.name} disabled={!step.ways.length} />
        <b>{step.name}</b>
        <Info about={step.name}>{step.about}{step.id === 'sharper' && step.ways.length > 0 && <> To add another model for Real-ESRGAN, put its .param and .bin files into {s.tools_folder}</>}</Info>
      </div>
      {!step.ways.length && <span className="tiny muted">{from ? `Comes with ${from.name}` : 'Needs an NVIDIA RTX graphics card'}</span>}
      {way && (
        <>
          <div className="ways" role="radiogroup" aria-label={`${step.name}: how`}>
            {step.ways.map((w) => <button key={w.id} type="button" role="radio" aria-checked={w === way} className="way" title={w.about} onClick={() => pick(w.id)}>{w.name}</button>)}
          </div>
          <span className="tiny muted">{way.about}</span>
        </>
      )}
      {way && children}
    </div>
  );
}

function Detail({ v, s, pick }) {
  if (s.details.length < 2) return null;
  return (
    <div className="row">
      <label className="tiny muted" htmlFor="s-detail">Drawn from</label>
      <select id="s-detail" className="input" value={s.detail} onChange={(e) => pick(Number(e.target.value))}>
        {s.details.map((d) => <option key={d.lines} value={d.lines}>{d.lines} lines{d.lines === s.measured ? ' (best)' : ''}</option>)}
      </select>
      <Info about="this">Many files were stretched from a smaller picture. FansCut measured about {s.measured} lines of real detail in these {nounOf(v)}s. Drawing from those looks cleanest.</Info>
    </div>
  );
}

function Folder({ s, save, busy }) {
  const [text, setText] = useState(null);
  if (text == null) {
    return (
      <div className="row wrap">
        <span className="mono" title={s.folder}>{shortPath(s.folder)}</span>
        <button type="button" className="btn btn-sm" onClick={() => setText('')}>Change</button>
        <span className="tiny muted">{fmtBytes(s.free)} free</span>
      </div>
    );
  }
  return (
    <form className="row wrap" onSubmit={(e) => { e.preventDefault(); save(text.trim()); setText(null); }}>
      <input id="s-folder" className="inp mono" value={text} placeholder={s.folder} aria-label="Folder for the copies" onChange={(e) => setText(e.target.value)} />
      <button type="submit" className="btn btn-sm btn-primary" disabled={busy || !text.trim()}>Save</button>
      <button type="button" className="btn btn-sm" onClick={() => setText(null)}>Cancel</button>
      {(s.made > 0 || s.unused.count > 0) && <span className="tiny state state-look">Move the copies you have there yourself</span>}
    </form>
  );
}

function Saved({ v, s, save, clean, busy }) {
  return (
    <div className="saved">
      <div className="row"><span className="lab">Saved in</span><Info about="the folder">Every copy is a whole {nounOf(v)} that any player can open. They stay on your computer when you play the originals. All of the path: {s.folder}</Info></div>
      <Folder s={s} save={save} busy={busy} />
      {s.unused.count > 0 && (
        <div className="row wrap">
          <span className="tiny muted">{copies(s.unused.count, 'unused ')}, {fmtBytes(s.unused.size)}</span>
          <ConfirmButton confirmText="Delete? They take hours to make" disabled={busy} onConfirm={clean}>Delete</ConfirmButton>
        </div>
      )}
    </div>
  );
}

function Go({ v, s, on, start, busy }) {
  const left = s.of - s.made;
  const quick = on.every((x) => x.way.fast);
  // each step takes about as long as the films
  const hours = hm(s.films.reduce((n, f) => n + f.duration, 0) * (left / (s.of || 1)) * on.length / 60);
  return (
    <div className="sharper-go">
      {left > 0 && s.size > s.free * 0.95 && <span className="state state-look">Needs {fmtBytes(s.size)}, more than is free</span>}
      {left > 0 && on.length > 0 && (
        <span className="row">
          <span className="muted">{fmtBytes(s.size)}{quick ? `, about ${hours}` : ''}</span>
          <Info about="making them">{quick ? 'The time is for a fast graphics card, and every step adds to it. ' : 'What you picked takes many times longer than the fast ones. '}It runs in the background, and goes on by itself when you close FansCut and open it again. The originals play until every copy is made.</Info>
        </span>
      )}
      <button type="button" className="btn btn-primary" disabled={busy || !on.length || v.state === 'preparing'} onClick={start}>
        {left || !on.length ? `Make ${copies(left || s.of, 'better ')}` : 'Play these copies'}
      </button>
    </div>
  );
}

export function VirtualPicture() {
  const { id } = useParams();
  const main = useVirtual(id);
  const crumb = useCrumbRoot(HOME);
  const { act, msg, busy, clear } = useAct();
  const [mine, setMine] = useState(null); // picked here, not saved yet
  const saved = useApi(`/virtual/${enc(id)}/sharper`);
  const picked = useApi(mine ? `/virtual/${enc(id)}/sharper?${wayQuery(mine.ways, mine.detail)}` : null);
  const q = mine ? picked : saved;
  const v = main.data;
  const s = q.data || (saved.data && { ...saved.data, ...mine }); // until the other choice is worked out
  const step = sharperStep(v?.sharper);
  const coming = Boolean(s?.tools.some(going));
  usePoll(q.reload, coming ? 1500 : 5000, Boolean(v && (v.state === 'preparing' || step === 'making' || coming)));
  usePageTitle(v ? `Better picture for ${v.title}` : null);
  if (!v || !s) {
    const error = main.error || q.error;
    return <div className="page">{error ? <ErrorBox error={error} onRetry={() => { main.reload(); q.reload(); }} /> : <Loading />}</div>;
  }

  const again = () => Promise.all([main.reload(), saved.reload(), mine && picked.reload()]);
  const put = (body) => api(`/virtual/${enc(id)}/sharper`, { method: 'PUT', body });
  const turn = (on) => act(async () => { await put({ on }); await again(); });
  const start = () => act(async () => {
    await put({ on: true, ways: s.ways, detail: s.detail });
    setMine(null);
    await again();
    window.scrollTo(0, 0);
  });
  const folder = (to) => act(async () => { await api('/settings', { method: 'PUT', body: { sharpen: { folder: to } } }); await again(); });
  const get = (tool) => act(async () => { await api(`/picture-tools/${enc(tool)}`, { method: 'POST' }); await again(); });
  const clean = () => act(async () => { const gone = await api(`/virtual/${enc(id)}/sharper`, { method: 'DELETE' }); await again(); return gone; }, (gone) => `Deleted ${copies(gone.deleted)}`);
  const pick = (x) => setMine({ ways: s.ways, detail: s.detail, ...x });
  const on = pickedSteps(s.steps, s.ways);
  const there = s.steps.some((x) => x.ways.length);
  const missing = s.tools.filter((x) => !x.found);
  // when some are made, the line on top has the button, unless another choice was picked here
  const other = s.ways.join() !== v.sharper.ways.join() || s.detail !== v.sharper.detail;
  return (
    <div className="page virt">
      <Crumbs items={[crumb.root, [v.title, `/virtual/${enc(id)}`], ['Better picture']]} />
      <header className="virt-head">
        <div><PageTitle info={`Your graphics card makes a better copy of every ${nounOf(v)}. Your own files stay as they are. Sound and subtitles are the same.`}>Better picture</PageTitle></div>
        <SharperSwitch v={v} turn={turn} busy={busy} />
      </header>
      <Notice msg={msg} onClose={clear} />
      <ErrorBox error={q.error} onRetry={q.reload} />
      <SharperStatus v={v} turn={turn} busy={busy} />
      {v.state === 'preparing' && <div className="virt-status" role="status"><Progress value={v.job?.progress} /><span className="muted">{v.job?.message || 'Waiting to start'}</span></div>}
      {s.why && <div className="virt-status"><span className="state state-look">{s.why}</span>{!s.from && <Link className="btn btn-sm" to={`/virtual/${enc(id)}`}>Back to {v.title}</Link>}</div>}
      {!there && <div className="tools">{missing.map((x) => <Tool key={x.id} tool={x} folder={s.tools_folder} get={get} reload={again} busy={busy} />)}</div>}
      {there && s.from && (
        <div className="cmp-row">
          {s.why ? <span /> : <Look v={v} s={s} on={on} />}
          <div className="sharper-side">
            {s.steps.map((x) => (
              <Step key={x.id} step={x} s={s} pick={(way) => pick({ ways: withWay(s.steps, s.ways, x.id, way) })}>
                {x.id === 'sharper' && <Detail v={v} s={s} pick={(detail) => pick({ detail })} />}
              </Step>
            ))}
            {missing.map((x) => <Tool key={x.id} tool={x} folder={s.tools_folder} get={get} reload={again} busy={busy} more />)}
            {(step === 'none' || other) && !s.why && <Go v={v} s={s} on={on} start={start} busy={busy} />}
            <Saved v={v} s={s} save={folder} clean={clean} busy={busy} />
          </div>
        </div>
      )}
    </div>
  );
}
