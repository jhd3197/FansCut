// A virtual movie (/virtual/:id): several films played as one, straight from their own
// files. And its credits picker (/virtual/:id/credits/:n), one page per film.
import { useEffect, useRef, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router';
import { api } from '../lib/api.js';
import { useAct, useCrumbRoot, usePageTitle, usePoll } from '../lib/hooks.js';
import { fmtTime, parseTime } from '../lib/time.js';
import { COARSE, LOOK, coarseTimes, copyLabels, coverUrl, driveUrl, endLine, fileUrl, fineTimes, fmtBytes, mountCommand, moved } from '../lib/virtual.js';
import { ArtPoster, Crumbs, Poster, Section, Seg, enc, hm } from '../components/kit.jsx';
import { PictureButton } from '../components/PictureButton.jsx';
import { ConfirmButton, ErrorBox, Loading, MoreMenu, Notice, Progress } from '../components/ui.jsx';
import { useApi } from '../lib/store.js';
import { useScenes } from '../lib/intermissions/useScenes.js';
import { thumb } from '../lib/intermissions/thumbs.js';
import './Virtual.css';

const HOME = ['Virtual movies', '/virtual'];
const plural = (n, one) => `${n} ${one}${n === 1 ? '' : 's'}`;
const put = (id, body) => api(`/virtual/${enc(id)}`, { method: 'PUT', body });
const choiceOf = ({ key, credits, file }) => ({ key, credits, file: file || '' });
const picks = (films) => films.map(choiceOf);

// -- status ---------------------------------------------------------------------------

function Status({ v, onRetry, busy }) {
  if (v.state === 'preparing') {
    return (
      <div className="virt-status" role="status">
        <Progress value={v.job?.progress} />
        <span className="muted">{v.job?.message || 'Waiting to start'}</span>
        {v.served && <span className="tiny muted">The last version still plays meanwhile.</span>}
      </div>
    );
  }
  if (v.state === 'ready') {
    return (
      <div className="virt-status">
        <span className="state state-ready">Ready to play</span>
        <span className="mono muted">{hm(v.duration / 60)} · players see {fmtBytes(v.size)} · takes {fmtBytes(v.extra)} on disk</span>
      </div>
    );
  }
  const again = <button type="button" className="btn btn-sm" disabled={busy} onClick={onRetry}>Check again</button>;
  if (v.state === 'blocked') {
    // about one film (shown on its row too), or about all of them (film: null)
    const odd = new Set(v.problems.filter((p) => p.film != null).map((p) => p.film)).size;
    return (
      <div className="virt-status">
        <span className="state state-look">{odd ? `${plural(odd, 'film')} can’t be joined as ${odd === 1 ? 'it is' : 'they are'}` : 'These films can’t be joined like this'}</span>
        {v.problems.filter((p) => p.film == null).map((p) => <span key={p.text}>{p.text}</span>)}
        {v.served && <span className="tiny muted">The last version that worked still plays.</span>}
        {again}
      </div>
    );
  }
  return (
    <div className="virt-status">
      <span className="state state-look">{v.state === 'failed' ? v.job?.message || 'Preparing it failed' : 'A film changed since it was prepared'}</span>
      {again}
    </div>
  );
}

// -- films ----------------------------------------------------------------------------

function FilmRow({ v, f, i, save, busy }) {
  const last = i === v.films.length - 1;
  const problem = v.problems.find((p) => p.film === i);
  const to = `/virtual/${enc(v.id)}/credits/${i + 1}`;
  const reorder = (by) => save({ films: picks(moved(v.films, i, by)) });
  const drop = () => save({ films: picks(v.films.filter((_, k) => k !== i)) });
  // another copy of the film: where its credits start stays only if it is as long
  const play = (c) => save({ films: v.films.map((x, k) => (k !== i ? choiceOf(x) : {
    key: x.key, file: c?.name || '', credits: c && Math.abs(c.duration - f.duration) < 1 ? x.credits : null,
  })) });
  const notes = v.notes.filter((n) => n.film === i);
  const copies = copyLabels(f.copies, (s) => hm(s / 60));
  return (
    <li className="virt-film">
      <span className="virt-n">{i + 1}</span>
      <span className="virt-thumb">
        <ArtPoster keys={f.art ? [f.art] : []} fallback={<Poster title={f.title} bare />} />
      </span>
      <span className="virt-name">
        <Link to={`/movies/${enc(f.key)}`}>{f.title}</Link>
        <span className="tiny muted">{[f.year, f.duration && hm(f.duration / 60)].filter(Boolean).join(' · ')} · {endLine(f, last, v.credits_seconds)}</span>
        {problem && <span className="tiny c-warn">{problem.text.replace(/^./, (c) => c.toUpperCase())}.</span>}
        {notes.map((n) => <span key={n.text} className="tiny muted">{n.text}</span>)}
      </span>
      {problem && v.films.length > 2
        ? <button type="button" className="btn btn-sm" disabled={busy} onClick={drop}>Leave it out</button>
        : last || !f.on_disk ? <span />
          : <Link className="btn btn-sm" to={to} aria-label={`${f.credits == null ? 'Pick' : 'Change'} where the credits of ${f.title} start`}>{f.credits == null ? 'Pick credits' : 'Change'}</Link>}
      <span className="more">
        <MoreMenu className="btn btn-sm btn-quiet" items={[
          ['Move up', () => reorder(-1), { disabled: busy || i === 0 }],
          ['Move down', () => reorder(1), { disabled: busy || last }],
          ['Leave it out', drop, { disabled: busy || v.films.length < 3 }],
          ...(f.copies.length > 1 ? [
            ...f.copies.map((c, k) => [`${c.name === f.playing ? 'Playing' : 'Play'} ${copies[k]}`, () => play(c), { disabled: busy || c.name === f.playing }]),
            ...(f.file ? [['Play the copy that fits best', () => play(null), { disabled: busy }]] : []),
          ] : []),
        ]} />
      </span>
    </li>
  );
}

// Films of the same series that are not in it (left out by mistake, or new).
function AddFilm({ v, save, busy }) {
  const { data } = useApi('/virtual/sets', { quiet: true });
  const inside = new Set(v.films.flatMap((f) => [f.key, f.tmdb]).filter(Boolean));
  const series = (data?.sets || []).filter((s) => s.films.filter((f) => f.key && (inside.has(f.key) || inside.has(f.tmdb))).length > 1);
  const more = [...new Map(series.flatMap((s) => s.films).filter((f) => f.key && !inside.has(f.key) && !inside.has(f.tmdb)).map((f) => [f.key, f])).values()]
    .sort((a, b) => (a.year || 0) - (b.year || 0));
  if (!more.length) return null;
  const add = (m) => {
    const at = v.films.findIndex((f) => (f.year || 0) > (m.year || 0));
    const films = picks(v.films);
    films.splice(at < 0 ? films.length : at, 0, { key: m.key, credits: null });
    save({ films });
  };
  return (
    <MoreMenu label="Add a film" className="btn btn-sm"
      items={more.slice(0, 20).map((m) => [`${m.title}${m.year ? ` (${m.year})` : ''}`, () => add(m), { disabled: busy }])} />
  );
}

// -- cover ----------------------------------------------------------------------------

function Cover({ v, save, busy }) {
  const choice = (id, name, picture) => (
    <button key={id} type="button" className="vcover" aria-pressed={v.cover === id} disabled={busy} onClick={() => save({ cover: id })}>
      {picture}
      <span className="tiny">{name}</span>
    </button>
  );
  return (
    <div className="vcovers">
      {v.covers.map((c) => choice(c.id, c.name, <span className="pst"><img src={coverUrl(v, c.id)} alt="" loading="lazy" decoding="async" /></span>))}
      {v.films.map((f) => choice(`film:${f.key}`, f.title, <ArtPoster keys={f.art ? [f.art] : []} fallback={<Poster title={f.title} bare />} />))}
    </div>
  );
}

// -- options --------------------------------------------------------------------------

// A number saved when you leave the field or press Enter.
function Seconds({ id, value, min, max, onSave, disabled }) {
  const [text, setText] = useState(String(value));
  const commit = () => {
    const n = Math.round(Number(text));
    if (text.trim() === '' || !Number.isFinite(n)) { setText(String(value)); return; }
    const ok = Math.min(max, Math.max(min, n));
    setText(String(ok));
    if (ok !== value) onSave(ok);
  };
  return (
    <span className="row">
      <input id={id} className="inp" type="number" min={min} max={max} style={{ width: 90 }} value={text} disabled={disabled}
        onChange={(e) => setText(e.target.value)} onBlur={commit} onKeyDown={(e) => { if (e.key === 'Enter') commit(); }} />
      <span className="muted">seconds</span>
    </span>
  );
}

function Between({ v, save, drawing }) {
  const styles = useApi('/virtual/intermissions', { quiet: true });
  const plain = v.style === 'plain';
  const name = plain ? 'Plain card' : styles.data?.styles.find((s) => s.id === v.style)?.name;
  return (
    <div className="virt-opt virt-between">
      <span className="lab" id="v-int">Intermission between films</span>
      <span className="row">
        <button type="button" role="switch" className="toggle" aria-labelledby="v-int" aria-checked={v.intermission}
          onClick={() => save({ intermission: !v.intermission })} />
        {v.intermission && plain && <Seconds key={v.intermission_seconds} id="v-int-s" min={3} max={120} value={v.intermission_seconds} onSave={(n) => save({ intermission_seconds: n })} />}
      </span>
      {!v.intermission && <span className="tiny muted">The next film starts right away.</span>}
      {v.intermission && (
        <Link className="scene scene-now" to={`/virtual/${enc(v.id)}/intermission`}>
          {plain ? <span className="scene-plain" aria-hidden="true"><b>Intermission</b><span>Next: {v.films[1]?.title}</span></span>
            : <img src={thumb(v.style)} alt="" width="480" height="204" />}
          <span>{name} <span className="scene-change">Change</span></span>
        </Link>
      )}
      {v.intermission && drawing?.done != null && (
        <span role="status" className="scene-drawing"><Progress value={drawing.done} /><span className="tiny muted">Drawing them, one for each film. Keep this page open.</span></span>
      )}
      {v.intermission && drawing?.error && <span className="tiny c-warn">{drawing.error}</span>}
    </div>
  );
}

function Options({ v, save, drawing }) {
  const [title, setTitle] = useState(v.title);
  const rename = () => {
    if (!title.trim()) setTitle(v.title);
    else if (title.trim() !== v.title) save({ title: title.trim() });
  };
  return (
    <div className="virt-opts">
      <div className="virt-opt">
        <label className="lab" htmlFor="v-title">Name</label>
        <input id="v-title" className="inp" style={{ maxWidth: 'none' }} maxLength={200} value={title}
          onChange={(e) => setTitle(e.target.value)} onBlur={rename} onKeyDown={(e) => { if (e.key === 'Enter') rename(); }} />
        <span className="tiny muted">Players show this as the file’s name.</span>
      </div>
      <div className="virt-opt">
        <label className="lab" htmlFor="v-credits">Credits before the next film</label>
        <Seconds key={v.credits_seconds} id="v-credits" min={0} max={600} value={v.credits_seconds} onSave={(n) => save({ credits_seconds: n })} />
        <span className="tiny muted">Counted from where you say the credits start.</span>
      </div>
      <Between v={v} save={save} drawing={drawing} />
    </div>
  );
}

// -- how to watch it ------------------------------------------------------------------

function Copy({ text, label }) {
  const [done, setDone] = useState(false);
  const copy = async () => {
    try { await navigator.clipboard.writeText(text); setDone(true); setTimeout(() => setDone(false), 1500); } catch { /* not allowed on http: the text can be selected */ }
  };
  return (
    <div className="virt-copy">
      <code>{text}</code>
      <button type="button" className="btn btn-sm" onClick={copy} aria-label={`Copy ${label}`}>{done ? 'Copied' : 'Copy'}</button>
    </div>
  );
}

function Watch({ v }) {
  const settings = useApi('/settings', { quiet: true });
  const [os, setOs] = useState(v.platform === 'nt' ? 'win' : 'unix');
  const auth = settings.data?.server?.auth === 'api_key';
  // on Windows "localhost" is tried over IPv6 first, which makes every read slower
  const origin = window.location.origin.replace('//localhost', '//127.0.0.1');
  const windows = os === 'win';
  const local = /^https?:\/\/(localhost|127\.|\[::1\])/.test(origin);
  return (
    <div className="virt-ways">
      <div>
        <h3>In Plex</h3>
        <ol className="virt-steps">
          <li>
            On the computer that runs Plex, install <a href="https://rclone.org/downloads/" target="_blank" rel="noreferrer">rclone</a>
            {windows ? <> and <a href="https://winfsp.dev/rel/" target="_blank" rel="noreferrer">WinFsp</a>.</> : ' and FUSE.'}
          </li>
          <li>
            <span className="row wrap" style={{ gap: 10 }}>
              Show FansCut’s virtual movies there as a drive. Keep this running while you watch.
              <Seg label="Plex runs on" options={[['win', 'Windows'], ['unix', 'Linux or macOS']]} value={os} onChange={setOs} />
            </span>
            <Copy label="the mount command" text={mountCommand({ windows, origin, auth })} />
            {auth && <span className="tiny muted">Put your viewer key in place of YOUR_KEY.</span>}
            {local && <span className="tiny muted" style={{ display: 'block' }}>If Plex runs on another computer, use this computer’s address in place of 127.0.0.1.</span>}
          </li>
          <li>
            In Plex, add a library of type Other Videos with the folder <code className="mono">{windows ? 'V:\\' : '/mnt/fanscut'}</code>.
            In its advanced settings turn off video previews and credits detection: each would read every film from start to end.
          </li>
          <li>After changing a virtual movie, scan that library again.</li>
        </ol>
      </div>
      <div>
        <h3>In Jellyfin or VLC</h3>
        <p className="muted" style={{ margin: '6px 0 0' }}>VLC opens this address as a network stream. For Jellyfin, save it as the only line of a .strm file in a library folder.</p>
        <Copy label="the address" text={fileUrl(origin, v.file)} />
        {auth && <p className="tiny muted">The address needs your key, which these players can’t send. Use the drive above.</p>}
      </div>
      <p className="tiny muted" style={{ margin: 0 }}>It plays while FansCut is running. All your virtual movies are in one folder: <a href={driveUrl(origin)} target="_blank" rel="noreferrer">open it</a>.</p>
    </div>
  );
}

// -- the page -------------------------------------------------------------------------

function useVirtual(id) {
  const q = useApi(`/virtual/${enc(id)}`);
  usePoll(q.reload, 1500, q.data?.state === 'preparing');
  return q;
}

export function VirtualPage() {
  const { id } = useParams();
  const nav = useNavigate();
  const q = useVirtual(id);
  const crumb = useCrumbRoot(HOME);
  const { act, msg, busy, clear } = useAct();
  const v = q.data;
  const drawing = useScenes(v, q.reload);
  usePageTitle(v?.title);
  if (!v) return <div className="page">{q.error ? <><Crumbs items={[crumb.root, ['Not found']]} /><ErrorBox error={q.error} onRetry={q.reload} /></> : <Loading />}</div>;

  const save = (body) => act(async () => { await put(id, body); await q.reload(); });
  const retry = () => act(async () => { await api(`/virtual/${enc(id)}/prepare`, { method: 'POST' }); await q.reload(); });
  const remove = () => act(async () => { await api(`/virtual/${enc(id)}`, { method: 'DELETE' }); nav('/virtual'); }, `Deleted ${v.title}`);
  const todo = v.films.findIndex((f, i) => f.credits == null && f.on_disk && i < v.films.length - 1);
  return (
    <div className="page virt">
      <Crumbs items={[crumb.root, [v.title]]} />
      <header className="virt-head">
        <a className="pst virt-cover" href="#v-cover" aria-label="Change the cover"><img src={coverUrl(v)} alt="" /></a>
        <div>
          <h1>{v.title}</h1>
          <span className="muted">{plural(v.films.length, 'film')} played as one movie, straight from their own files. Nothing is copied.</span>
        </div>
        {todo >= 0 && v.state !== 'blocked' && <Link className="btn btn-primary" to={`/virtual/${enc(id)}/credits/${todo + 1}`}>Pick where credits start</Link>}
      </header>
      <Notice msg={msg} onClose={clear} />
      <ErrorBox error={q.error} onRetry={q.reload} />
      <Status v={v} onRetry={retry} busy={busy} />
      {v.warnings.length > 0 && (
        <ul className="muted" style={{ margin: 0, paddingLeft: 18 }}>{v.warnings.map((w) => <li key={w}>{w}</li>)}</ul>
      )}

      <Section id="v-films" title="Films" count={v.films.length} end={<AddFilm v={v} save={save} busy={busy} />}>
        <ol className="virt-films">
          {v.films.map((f, i) => <FilmRow key={f.key} v={v} f={f} i={i} save={save} busy={busy} />)}
        </ol>
      </Section>
      <Section id="v-between" title="Between films"><Options key={v.title} v={v} save={save} drawing={drawing} /></Section>
      <Section id="v-cover" title="Cover">
        <span className="muted">Made from the films’ own posters. Plex and Jellyfin show it too, once they scan the library again.</span>
        <div className="row wrap">
          <Link className="btn btn-sm" to={`/virtual/${enc(id)}/cover`}>Design a poster</Link>
          <PictureButton disabled={busy} onPick={(file) => act(async () => { await api(`/virtual/${enc(id)}/cover`, { method: 'PUT', body: file }); await q.reload(); })} />
        </div>
        <Cover v={v} save={save} busy={busy} />
      </Section>
      {v.served && <Section id="v-watch" title="Watch it"><Watch v={v} /></Section>}
      <div><ConfirmButton className="btn btn-danger" confirmText="Delete it? The films stay" disabled={busy} onConfirm={remove}>Delete this virtual movie</ConfirmButton></div>
    </div>
  );
}

// -- picking where credits start ---------------------------------------------------------

// One still of a film. The server reads them from the file one by one, and says no when
// too many are asked for at once: try again a few times before giving up.
function Frame({ still, t, on, onPick, note }) {
  const [tries, setTries] = useState(0);
  const timer = useRef(null);
  useEffect(() => () => clearTimeout(timer.current), []);
  const again = () => { timer.current = setTimeout(() => setTries((n) => n + 1), 1500 * (tries + 1)); };
  return (
    <button type="button" className="pick-frame" aria-pressed={on} aria-label={`${fmtTime(t)}${note ? `, ${note}` : ''}`} onClick={onPick}>
      {tries > 3 ? <span className="pick-none">No picture</span>
        : <img src={`${still}?t=${t}${tries ? `&try=${tries}` : ''}`} alt="" loading="lazy" onError={again} />}
      {fmtTime(t)}
    </button>
  );
}

function Picker({ v, film, n }) {
  const nav = useNavigate();
  const { act, msg, busy, clear } = useAct();
  const [back, setBack] = useState(() => (film.credits != null ? Math.max(LOOK, Math.ceil((film.duration - film.credits) / LOOK) * LOOK) : LOOK));
  const [near, setNear] = useState(film.credits);
  const [at, setAt] = useState(film.credits);
  const [text, setText] = useState(film.credits == null ? '' : fmtTime(film.credits, 1));
  const close = useRef(null);
  const coarse = coarseTimes(film.duration, back);
  const pick = (t) => { setAt(t); setText(fmtTime(t, 1)); };
  const look = (t) => {
    setNear(t);
    pick(t);
    requestAnimationFrame(() => close.current?.scrollIntoView?.({ block: 'start', behavior: 'smooth' }));
  };
  const still = `/api/virtual/${enc(v.id)}/films/${n}/frame`; // of the copy that plays
  const typed = parseTime(text);
  const good = typed != null && typed > 0 && typed < film.duration;
  const next = v.films.findIndex((f, i) => i > n && i < v.films.length - 1 && f.credits == null && f.on_disk);

  const save = (credits) => act(async () => {
    const now = await api(`/virtual/${enc(v.id)}`); // this page's copy may miss the last save
    await put(v.id, { films: now.films.map((f) => choiceOf(f.key === film.key ? { ...f, credits } : f)) });
    nav(next >= 0 ? `/virtual/${enc(v.id)}/credits/${next + 1}` : `/virtual/${enc(v.id)}`);
    window.scrollTo(0, 0);
  });
  const nearest = near == null ? null : coarse.reduce((a, t) => (Math.abs(t - near) < Math.abs(a - near) ? t : a), coarse[0]);

  return (
    <>
      <Notice msg={msg} onClose={clear} />
      <Section id="p-far" title="Click the first frame with credits"
        end={back < film.duration ? <button type="button" className="btn btn-sm" onClick={() => setBack((b) => b + LOOK)}>Look 15 minutes earlier</button> : null}>
        <span className="muted">One frame every {COARSE} seconds, up to the end of the film.</span>
        <div className="pick-frames">
          {coarse.map((t) => <Frame key={t} still={still} t={t} on={t === nearest} onPick={() => look(t)} />)}
        </div>
      </Section>
      {near != null && (
        <div ref={close} style={{ scrollMarginTop: 80 }}>
          <Section id="p-near" title="Now the exact one">
            <span className="muted">The half minute before it, every 2 seconds. Click the first frame where the credits show.</span>
            <div className="pick-frames">
              {fineTimes(near, film.duration).map((t) => <Frame key={t} still={still} t={t} on={t === at} onPick={() => pick(t)} />)}
            </div>
          </Section>
        </div>
      )}
      <div className="pick-save">
        <span className="muted">
          {good ? `The film stops at ${fmtTime(Math.min(typed + v.credits_seconds, film.duration))}. Scenes after that, like one after the credits, are not shown.`
            : 'Until you pick a frame, the film plays its full credits.'}
        </span>
        <label className="lab" htmlFor="p-time">Credits start</label>
        <input id="p-time" aria-label="Credits start" className="inp mono" value={text} placeholder="2:31:43" aria-invalid={Boolean(text) && !good}
          onChange={(e) => { setText(e.target.value); setAt(parseTime(e.target.value)); }} />
        <button type="button" className="btn" disabled={busy} onClick={() => save(null)}>Play it in full</button>
        <button type="button" className="btn btn-primary" disabled={busy || !good} onClick={() => save(typed)}>
          {next >= 0 ? 'Save, next film' : 'Save'}
        </button>
      </div>
    </>
  );
}

export function VirtualCredits() {
  const { id, n } = useParams();
  const q = useApi(`/virtual/${enc(id)}`);
  const crumb = useCrumbRoot(HOME);
  const i = Number(n) - 1;
  const v = q.data;
  const film = v?.films[i];
  usePageTitle(film ? `Credits of ${film.title}` : null);
  if (!v) return <div className="page">{q.error ? <ErrorBox error={q.error} onRetry={q.reload} /> : <Loading />}</div>;
  const crumbs = [crumb.root, [v.title, `/virtual/${enc(id)}`]];
  const why = !film ? 'This movie has no such film any more.'
    : i === v.films.length - 1 ? 'The last film always plays to its end, credits included.'
      : !film.on_disk || !film.duration ? 'This film’s file can’t be read right now.' : null;
  if (why) {
    return (
      <div className="page virt">
        <Crumbs items={[...crumbs, [film?.title || 'Not found']]} />
        <p className="muted">{why} <Link to={`/virtual/${enc(id)}`}>Back to {v.title}</Link></p>
      </div>
    );
  }
  return (
    <div className="page virt">
      <Crumbs items={[...crumbs, [film.title]]} />
      <header className="virt-head">
        <div>
          <h1>Where do the credits start?</h1>
          <span className="muted">{film.title} · film {i + 1} of {v.films.length}</span>
        </div>
      </header>
      <Picker key={film.key} v={v} film={film} n={i} />
    </div>
  );
}
