// A virtual movie (/virtual/:id): several films, or a show's episodes, played as one, straight
// from their own files. And its pickers, one page per film: where it ends
// (/virtual/:id/credits/:n) and, for an episode, where it starts (/virtual/:id/start/:n).
import { useEffect, useRef, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router';
import { api } from '../lib/api.js';
import { useAct, useCrumbRoot, usePageTitle, usePoll } from '../lib/hooks.js';
import { fmtTime, parseTime } from '../lib/time.js';
import { COARSE, LOOK, bySeason, choiceOf, coarseTimes, copies, copyLabels, coverUrl, driveUrl, endLine, episodeLine, fileUrl, fineTimes, fixable, fmtBytes, isOpen, moved, placeOf, seasonName, sharedNotes, sharperLine, sharperStep, startTimes } from '../lib/virtual.js';
import { Info } from '../components/Info.jsx';
import { ArtPoster, Crumbs, Poster, Section, Seg, enc, hm } from '../components/kit.jsx';
import { PictureButton } from '../components/PictureButton.jsx';
import { downloadJson, recipeFileName } from '../components/Recipe.jsx';
import { ConfirmButton, ErrorBox, Loading, MoreMenu, Notice, Progress } from '../components/ui.jsx';
import { useApi } from '../lib/store.js';
import { useScenes } from '../lib/intermissions/useScenes.js';
import { thumb } from '../lib/intermissions/thumbs.js';
import { sharePath } from '../lib/community.js';
import { ShareAsk } from './Community.jsx';
import { Copy } from '../components/Copy.jsx';
import { InPlex, PlexButton, usePlex } from './VirtualPlex.jsx';
import './Virtual.css';

export const HOME = ['Virtual movies', '/virtual'];
export const plural = (n, one) => `${n} ${one}${n === 1 ? '' : 's'}`;
export const put = (id, body) => api(`/virtual/${enc(id)}`, { method: 'PUT', body });
export const picks = (films) => films.map(choiceOf);
export const nounOf = (v) => (v.series ? 'episode' : 'film');

// -- status ---------------------------------------------------------------------------

function Status({ v, onRetry, busy, save, fix }) {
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
    const which = new Set(v.problems.filter((p) => p.film != null).map((p) => p.film));
    const odd = which.size;
    const [ids, room] = fixable(v.films);
    return (
      <div className="virt-status">
        <span className="state state-look">{odd ? `${plural(odd, nounOf(v))} can’t be joined as ${odd === 1 ? 'it is' : 'they are'}` : `These ${nounOf(v)}s can’t be joined like this`}</span>
        {v.problems.filter((p) => p.film == null).map((p) => <span key={p.text}>{p.text}</span>)}
        {v.served && <span className="tiny muted">The last version that worked still plays.</span>}
        {ids.length > 0 && !['queued', 'running'].includes(v.copying?.status) && (
          <button type="button" className="btn btn-sm btn-primary" disabled={busy} onClick={() => fix(ids)}>
            {ids.length === 1 ? 'Make a copy that fits' : `Make copies that fit of ${ids.length}`}, up to {fmtBytes(room)}
          </button>
        )}
        {odd > 1 && v.films.length - odd > 1 && (
          <button type="button" className={`btn btn-sm${ids.length ? '' : ' btn-primary'}`} disabled={busy}
            onClick={() => save({ films: picks(v.films.filter((_, i) => !which.has(i))) })}>Leave them out</button>
        )}
        {again}
      </div>
    );
  }
  return (
    <div className="virt-status">
      <span className="state state-look">{v.state === 'failed' ? v.job?.message || 'Preparing it failed' : `${v.series ? 'An episode' : 'A film'} changed since it was prepared`}</span>
      {again}
    </div>
  );
}

// How far FansCut is with the copies of the films that don't fit.
function Copying({ v, onFix, busy }) {
  if (!v.copying) return null;
  if (v.copying.status === 'failed') {
    return v.state !== 'blocked' ? null : (
      <div className="virt-status">
        <span className="state state-look">{v.copying.message || 'Making the copies failed'}</span>
        <button type="button" className="btn btn-sm" disabled={busy} onClick={() => onFix([])}>Try again</button>
      </div>
    );
  }
  return (
    <div className="virt-status" role="status">
      <Progress value={v.copying.progress} />
      <span className="muted">{v.copying.message || 'Waiting to make the copies'}</span>
      <span className="tiny muted">The {nounOf(v)}s’ own files stay as they are.</span>
    </div>
  );
}

// How far FansCut is with finding where a show's episodes start and end.
export function Looking({ v, onLook, busy }) {
  if (!v.looking) return null;
  if (v.looking.status === 'failed') {
    return (
      <div className="virt-status">
        <span className="state state-look">{v.looking.message || 'Finding starts and ends failed'}</span>
        <button type="button" className="btn btn-sm" disabled={busy} onClick={onLook}>Look again</button>
      </div>
    );
  }
  return (
    <div className="virt-status" role="status">
      <Progress value={v.looking.progress} />
      <span className="muted">{v.looking.message || 'Waiting to look for starts and ends'}</span>
    </div>
  );
}

// The better copies while they are made, or when some are missing.
export function SharperStatus({ v, turn, busy }) {
  const s = v.sharper;
  const step = sharperStep(s);
  if (!['making', 'failed', 'waiting', 'partly'].includes(step)) return null;
  const button = (text, on) => <button type="button" className="btn btn-sm" disabled={busy} onClick={() => turn(on)}>{text}</button>;
  return (
    <div className="virt-status" role={step === 'making' ? 'status' : undefined}>
      {step === 'making' && <Progress value={s.job.progress} />}
      <span className={step === 'failed' ? 'state state-look' : 'muted'}>{sharperLine(s)}</span>
      {step === 'making' ? button('Stop', false) : button(step === 'failed' ? 'Try again' : 'Make the rest', true)}
      {step === 'failed' && button('Turn off', false)}
      {step === 'making' && <Info about="making them">{s.playing ? 'The copies made before play meanwhile.' : 'The originals play until every copy is made.'} You can close FansCut: it goes on the next time it starts. Copies that are made stay when you stop.</Info>}
    </div>
  );
}

// Which files play, once there is a better copy of each.
export function SharperSwitch({ v, turn, busy }) {
  const step = sharperStep(v.sharper);
  if (!['made', 'ready', 'playing', 'leaving'].includes(step)) return null;
  return (
    <span className="row wrap">
      {['ready', 'leaving'].includes(step) && <span className="tiny muted" role="status">Changing over</span>}
      <Seg label="Plays" options={[[false, 'Originals'], [true, 'Better copies']]} value={v.sharper.on} onChange={(on) => { if (!busy && on !== v.sharper.on) turn(on); }} />
    </span>
  );
}

// -- films ----------------------------------------------------------------------------

function FilmRow({ v, f, i, save, busy, fix }) {
  const nav = useNavigate();
  const last = i === v.films.length - 1;
  const problem = v.problems.find((p) => p.film === i);
  const to = `/virtual/${enc(v.id)}/credits/${i + 1}`;
  const reorder = (by) => save({ films: picks(moved(v.films, i, by)) });
  const drop = () => save({ films: picks(v.films.filter((_, k) => k !== i)) });
  // another copy of the film: where it starts and ends stays only if it is as long
  const play = (c) => save({ films: v.films.map((x, k) => choiceOf(k !== i ? x : {
    ...x, file: c?.name || '', ...(c && Math.abs(c.duration - f.duration) < 1 ? {} : { start: null, credits: null }),
  })) });
  const notes = v.notes.filter((n) => n.film === i);
  const copies = copyLabels(f.copies, (s) => hm(s / 60));
  return (
    <li className={`virt-film${f.episode ? ' virt-episode' : ''}`}>
      <span className="virt-n">{i + 1}</span>
      {!f.episode && (
        <span className="virt-thumb">
          <ArtPoster keys={f.art ? [f.art] : []} fallback={<Poster title={f.title} />} />
        </span>
      )}
      <span className="virt-name">
        <Link to={f.episode ? `/series/${enc(f.key)}/episode/${enc(f.episode)}` : `/movies/${enc(f.key)}`}>{f.title}</Link>
        <span className="tiny muted">
          {[f.year, f.duration && hm(f.duration / 60)].filter(Boolean).join(' · ')} · {f.episode ? episodeLine(f, i === 0, last, v.credits_seconds) : endLine(f, last, v.credits_seconds)}
        </span>
        {problem && <span className="tiny c-warn">{problem.text.replace(/^./, (c) => c.toUpperCase())}.</span>}
        {f.fix?.why && <span className="tiny muted">No copy of it can be made to fit: {f.fix.why}.</span>}
        {notes.map((n) => <span key={n.text} className="tiny muted">{n.text}</span>)}
      </span>
      {problem && v.films.length > 2
        ? <button type="button" className="btn btn-sm" disabled={busy} onClick={drop}>Leave it out</button>
        : last || f.episode || !f.on_disk ? <span />
          : <Link className="btn btn-sm" to={to} aria-label={`${f.credits == null ? 'Pick' : 'Change'} where the credits of ${f.title} start`}>{f.credits == null ? 'Pick credits' : 'Change'}</Link>}
      <span className="more">
        <MoreMenu className="btn btn-sm btn-quiet" items={[
          f.fix?.size && [`Make a copy that fits, up to ${fmtBytes(f.fix.size)}`, () => fix([f.id]), { disabled: busy }],
          f.on_disk && ['Pick where it starts', () => nav(`/virtual/${enc(v.id)}/start/${i + 1}`)],
          f.episode && f.on_disk && !last && ['Pick where it ends', () => nav(to)],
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

function Films({ v, ...rest }) {
  if (!v.series) return <ol className="virt-films">{v.films.map((f, i) => <FilmRow key={f.id} v={v} f={f} i={i} {...rest} />)}</ol>;
  const shared = new Map(sharedNotes(v.notes, v.films.length));
  const own = { ...v, notes: v.notes.filter((n) => !shared.has(n.text)) };
  return (
    <>
      {[...shared].map(([text, n]) => <span key={text} className="muted">{plural(n, 'episode')}: {text}</span>)}
      {bySeason(v.films).map(([season, list]) => (
        <div key={`${season}-${list[0][1]}`} className="virt-season">
          <h3>{seasonName(season)}</h3>
          <ol className="virt-films">{list.map(([f, i]) => <FilmRow key={f.id} v={own} f={f} i={i} {...rest} />)}</ol>
        </div>
      ))}
    </>
  );
}

// Episodes of the show that are not in it: the specials, and what was left out.
function AddEpisode({ v, save, busy }) {
  if (!v.left_out?.length) return null;
  const add = (e) => {
    const films = picks(v.films);
    films.splice(placeOf(films, e.episode), 0, choiceOf(e));
    save({ films });
  };
  return (
    <MoreMenu label="Add an episode" className="btn btn-sm"
      items={v.left_out.slice(0, 60).map((e) => [e.title, () => add(e), { disabled: busy }])} />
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
      {v.covers.filter((c) => !v.series || c.id === 'own').map((c) => choice(c.id, c.name, <span className="pst"><img src={coverUrl(v, c.id)} alt="" loading="lazy" decoding="async" /></span>))}
      {[...new Map(v.films.map((f) => [f.key, f])).values()].map((f) => choice(`film:${f.key}`, f.episode ? 'The show’s own' : f.title, <ArtPoster keys={f.art ? [f.art] : []} fallback={<Poster title={f.episode ? v.title : f.title} />} />))}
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
      <span className="lab" id="v-int">Intermission between {nounOf(v)}s</span>
      <span className="row">
        <button type="button" role="switch" className="toggle" aria-labelledby="v-int" aria-checked={v.intermission}
          onClick={() => save({ intermission: !v.intermission })} />
        {v.intermission && plain && <Seconds key={v.intermission_seconds} id="v-int-s" min={3} max={120} value={v.intermission_seconds} onSave={(n) => save({ intermission_seconds: n })} />}
      </span>
      {!v.intermission && <span className="tiny muted">{v.series ? 'Each episode leads into the next: a blend or a cut once you use its points.' : `The next ${nounOf(v)} starts right away.`}</span>}
      <Link className="tiny" to={`/virtual/${enc(v.id)}/joins`}>See each join</Link>
      {v.intermission && (
        <Link className="scene scene-now" to={`/virtual/${enc(v.id)}/intermission`}>
          {plain ? <span className="scene-plain" aria-hidden="true"><b>Intermission</b><span>Next: {v.films[1]?.title}</span></span>
            : <img src={thumb(v.style)} alt="" width="480" height="204" />}
          <span>{name} <span className="scene-change">Change</span></span>
        </Link>
      )}
      {v.intermission && drawing?.done != null && (
        <span role="status" className="scene-drawing"><Progress value={drawing.done} /><span className="tiny muted">Drawing them, one for each {nounOf(v)}. Keep this page open.</span></span>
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
        <label className="lab" htmlFor="v-credits">Credits before the next {nounOf(v)}</label>
        <Seconds key={v.credits_seconds} id="v-credits" min={0} max={600} value={v.credits_seconds} onSave={(n) => save({ credits_seconds: n })} />
        <span className="tiny muted">{v.series ? 'Counted from where each episode ends.' : 'Counted from where you say the credits start.'}</span>
      </div>
      <Between v={v} save={save} drawing={drawing} />
    </div>
  );
}

// -- how to watch it ------------------------------------------------------------------

function Watch({ v, plex }) {
  const settings = useApi('/settings', { quiet: true });
  const auth = settings.data?.server?.auth === 'api_key';
  // on Windows "localhost" is tried over IPv6 first, which makes every read slower
  const origin = window.location.origin.replace('//localhost', '//127.0.0.1');
  return (
    <div className="virt-ways">
      <div>
        <h3>In Plex</h3>
        <InPlex v={v} plex={plex} origin={origin} auth={auth} />
      </div>
      <div>
        <h3>In Jellyfin or VLC</h3>
        <p className="muted" style={{ margin: '6px 0 0' }}>VLC opens this address as a network stream. For Jellyfin, save it as the only line of a .strm file in a library folder.</p>
        <Copy label="the address" text={fileUrl(origin, v.file)} />
        {auth && <p className="tiny muted">The address needs your key, which these players can’t send. Use the drive for Plex instead.</p>}
      </div>
      <p className="tiny muted" style={{ margin: 0 }}>It plays while FansCut is running. All your virtual movies are in one folder: <a href={driveUrl(origin)} target="_blank" rel="noreferrer">open it</a>.</p>
    </div>
  );
}

// -- how to share it --------------------------------------------------------------------

function Share({ v, act, busy }) {
  const [making, setMaking] = useState(false);
  const community = useApi('/community', { quiet: true }).data;
  const shared = community?.cuts.some((c) => c.mine && c.here?.id === v.id);
  const save = () => act(async () => {
    setMaking(true);
    try { downloadJson(recipeFileName(v.title), await api(`/virtual/${enc(v.id)}/cut`)); } finally { setMaking(false); }
  }, 'Saved the cut file');
  return (
    <>
      <span className="muted">
        Someone else can make the same movie from their own {nounOf(v)}s, whatever release they have. No video is sent.
      </span>
      <div className="row wrap">
        {community?.up && <Link className="btn btn-sm" to={sharePath('virtual', v.id)}>{shared ? 'Shared with the community' : 'Share with the community'}</Link>}
        <button type="button" className="btn btn-sm" disabled={busy || making} onClick={save}>{making ? 'Reading each cut' : 'Save as a cut file'}</button>
        {making && <span className="muted" role="status">About a minute for a long show, the first time.</span>}
      </div>
    </>
  );
}

// -- the page -------------------------------------------------------------------------

export function useVirtual(id) {
  const q = useApi(`/virtual/${enc(id)}`);
  const going = [q.data?.looking, q.data?.copying, q.data?.sharper?.job].some((job) => ['queued', 'running'].includes(job?.status));
  usePoll(q.reload, q.data?.state === 'preparing' ? 1500 : 4000, going || q.data?.state === 'preparing');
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
  const plex = usePlex(id, v);
  usePageTitle(v?.title);
  if (!v) return <div className="page">{q.error ? <><Crumbs items={[crumb.root, ['Not found']]} /><ErrorBox error={q.error} onRetry={q.reload} /></> : <Loading />}</div>;

  const save = (body) => act(async () => { await put(id, body); await q.reload(); });
  const retry = () => act(async () => { await api(`/virtual/${enc(id)}/prepare`, { method: 'POST' }); await q.reload(); });
  const remove = () => act(async () => { await api(`/virtual/${enc(id)}`, { method: 'DELETE' }); nav('/virtual'); }, `Deleted ${v.title}`);
  const fix = (films) => act(async () => { await api(`/virtual/${enc(id)}/copies`, { method: 'POST', body: { films } }); await q.reload(); });
  const look = () => act(async () => { await api(`/virtual/${enc(id)}/points`, { method: 'POST' }); await q.reload(); });
  const todo = v.series ? -1 : v.films.findIndex((f, i) => f.credits == null && f.on_disk && i < v.films.length - 1);
  const sharpen = (on) => act(async () => { await api(`/virtual/${enc(id)}/sharper`, { method: 'PUT', body: { on } }); await q.reload(); });
  const sharp = v.sharper.playing;
  const converted = sharp ? 0 : v.films.filter((f) => f.converted).length;
  const open = v.series ? v.films.filter(isOpen).length : 0;
  return (
    <div className="page virt">
      <Crumbs items={[crumb.root, [v.title]]} />
      <header className="virt-head">
        <a className="pst virt-cover" href="#v-cover" aria-label="Change the cover"><img src={coverUrl(v)} alt="" /></a>
        <div>
          <h1>{v.title}</h1>
          <span className="muted">{plural(v.films.length, nounOf(v))} played as one movie, {sharp ? 'from better copies.' : 'straight from their own files.'} {converted > 0 && `${converted} of them from a converted copy.`}{!sharp && !converted && v.state === 'ready' && 'Nothing is copied.'}</span>
        </div>
        <PlexButton v={v} plex={plex} />
        {todo >= 0 && v.state !== 'blocked' && <Link className={plex.state?.ready ? 'btn' : 'btn btn-primary'} to={`/virtual/${enc(id)}/credits/${todo + 1}`}>Pick where credits start</Link>}
        {v.series && <Link className="btn" to={`/virtual/${enc(id)}/joins`}>Joins</Link>}
        {v.series && <Link className={`btn${open && !plex.state?.ready ? ' btn-primary' : ''}`} to={`/virtual/${enc(id)}/points`}>{open ? 'Leave out openings and credits' : 'Starts and ends'}</Link>}
      </header>
      <Notice msg={msg || plex.msg} onClose={() => { clear(); plex.clear(); }} />
      <ErrorBox error={q.error} onRetry={q.reload} />
      <ShareAsk only={{ kind: 'virtual', id }} now={plex.step} />
      <Status v={v} onRetry={retry} busy={busy} save={save} fix={fix} />
      <Copying v={v} onFix={fix} busy={busy} />
      <Looking v={v} onLook={look} busy={busy} />
      {['making', 'failed'].includes(sharperStep(v.sharper)) && <SharperStatus v={v} turn={sharpen} busy={busy} />}
      {v.warnings.length > 0 && (
        <ul className="muted" style={{ margin: 0, paddingLeft: 18 }}>{v.warnings.map((w) => <li key={w}>{w}</li>)}</ul>
      )}

      <Section id="v-films" title={v.series ? 'Episodes' : 'Films'} count={v.films.length}
        end={v.series ? <AddEpisode v={v} save={save} busy={busy} /> : <AddFilm v={v} save={save} busy={busy} />}>
        <Films v={v} save={save} busy={busy} fix={fix} />
      </Section>
      <Section id="v-between" title={`Between ${nounOf(v)}s`}><Options key={v.title} v={v} save={save} drawing={drawing} /></Section>
      {v.served && (
        <Section id="v-sharper" title="Picture">
          <div className="row wrap">
            <SharperSwitch v={v} turn={sharpen} busy={busy} />
            <Link className="btn" to={`/virtual/${enc(id)}/picture`}>{{ none: 'Make it look better', playing: 'Compare', made: 'Compare' }[sharperStep(v.sharper)] || 'Better picture'}</Link>
            <Info about="a better picture">Your graphics card cleans up the {nounOf(v)}s, draws them sharper or gives them HDR colours. You see an example first.</Info>
          </div>
        </Section>
      )}
      <Section id="v-cover" title="Cover">
        <span className="muted">Made from the {v.series ? 'show’s own poster' : 'films’ own posters'}. Plex shows a new one after Update in Plex, Jellyfin once it scans the library again.</span>
        <div className="row wrap">
          <Link className="btn btn-sm" to={`/virtual/${enc(id)}/cover`}>Design a poster</Link>
          <PictureButton disabled={busy} onPick={(file) => act(async () => { await api(`/virtual/${enc(id)}/cover`, { method: 'PUT', body: file }); await q.reload(); })} />
        </div>
        <Cover v={v} save={save} busy={busy} />
      </Section>
      {v.served && <Section id="v-watch" title="Watch it"><Watch v={v} plex={plex} /></Section>}
      {v.served && <Section id="v-share" title="Share it"><Share v={v} act={act} busy={busy} /></Section>}
      <div><ConfirmButton className="btn btn-danger" confirmText={v.sharper.made ? `Delete it with its ${copies(v.sharper.made, 'better ')}? The ${nounOf(v)}s stay` : `Delete it? The ${nounOf(v)}s stay`} disabled={busy} onConfirm={remove}>Delete this virtual movie</ConfirmButton></div>
    </div>
  );
}

// -- picking where a film ends, or an episode starts ---------------------------------------

export const stillUrl = (v, n) => `/api/virtual/${enc(v.id)}/films/${n}/frame`; // of the copy that plays

// One still of a film. The server reads them from the file one by one, and says no when
// too many are asked for at once: try again a few times before giving up.
export function Still({ still, t }) {
  const [tries, setTries] = useState(0);
  const timer = useRef(null);
  useEffect(() => () => clearTimeout(timer.current), []);
  const again = () => { timer.current = setTimeout(() => setTries((n) => n + 1), 1500 * (tries + 1)); };
  return tries > 3 ? <span className="pick-none">No picture</span>
    : <img src={`${still}?t=${t}${tries ? `&try=${tries}` : ''}`} alt="" loading="lazy" onError={again} />;
}

function Frame({ still, t, on, onPick }) {
  return (
    <button type="button" className="pick-frame" aria-pressed={on} aria-label={fmtTime(t)} onClick={onPick}>
      <Still still={still} t={t} />
      {fmtTime(t)}
    </button>
  );
}

const ROUGH = 'A player can only begin and stop at certain pictures, so it can be a few seconds more.';
// What a picker is for: the field it saves, which frames it offers, and its words.
const CREDITS = {
  field: 'credits', step: COARSE, look: LOOK, before: COARSE, fine: 2, times: coarseTimes,
  title: 'Where do the credits start?', label: 'Credits start', example: '2:31:43', whole: 'Play it in full',
  far: 'Click the first frame with credits', farther: 'Look 15 minutes earlier', reach: 'up to the end of the film',
  near: 'The half minute before it, every 2 seconds. Click the first frame where the credits show.',
  empty: 'Until you pick a frame, the film plays its full credits.',
  says: (t, v, film) => `The film stops at ${fmtTime(Math.min(t + v.credits_seconds, film.duration))}. Scenes after that, like one after the credits, are not shown.`,
};
const EPISODE = { step: 10, look: 240, before: 10, fine: 1 };
const END = {
  ...CREDITS, ...EPISODE,
  title: 'Where does this episode end?', label: 'It ends at', example: '21:28',
  far: 'Click the first frame after the story', farther: 'Look 4 minutes earlier', reach: 'up to the end of the episode',
  near: 'The 10 seconds before it. Click the first frame that should not play.',
  empty: 'Until you pick a frame, it plays its full credits.',
  says: (t, v, film) => `The next episode follows at ${fmtTime(Math.min(t + v.credits_seconds, film.duration))}. ${ROUGH}`,
};
const START = {
  ...END, field: 'start', times: startTimes,
  title: 'Where does this episode start?', label: 'It starts at', example: '1:24', whole: 'Play it from its beginning',
  far: 'Click the first frame of the story', farther: 'Look 4 minutes further', reach: 'from its beginning',
  near: 'The 10 seconds before it. Click the first frame that should play.',
  empty: 'Until you pick a frame, it plays from its beginning.',
  says: (t) => `It starts at ${fmtTime(t)}, without what comes before. ${ROUGH}`,
};

function Picker({ v, film, n, side }) {
  const nav = useNavigate();
  const { act, msg, busy, clear } = useAct();
  const had = film[side.field] || film.suggested?.[side.field] || null;
  const from = had == null ? 0 : side.field === 'start' ? had : film.duration - had;
  const [back, setBack] = useState(Math.max(1, Math.ceil(from / side.look)) * side.look);
  const [near, setNear] = useState(had);
  const [at, setAt] = useState(had);
  const [text, setText] = useState(had == null ? '' : fmtTime(had, 1));
  const close = useRef(null);
  const coarse = side.times(film.duration, back, side.step);
  const pick = (t) => { setAt(t); setText(fmtTime(t, 1)); };
  const look = (t) => {
    setNear(t);
    pick(t);
    requestAnimationFrame(() => close.current?.scrollIntoView?.({ block: 'start', behavior: 'smooth' }));
  };
  const still = stillUrl(v, n);
  const typed = parseTime(text);
  const good = typed != null && typed > 0 && typed < film.duration;
  const next = v.series || side.field === 'start' ? -1 : v.films.findIndex((f, i) => i > n && i < v.films.length - 1 && f.credits == null && f.on_disk);

  const save = (value) => act(async () => {
    const now = await api(`/virtual/${enc(v.id)}`); // this page's copy may miss the last save
    await put(v.id, { films: now.films.map((f) => choiceOf(f.id === film.id ? { ...f, [side.field]: value } : f)) });
    nav(next >= 0 ? `/virtual/${enc(v.id)}/credits/${next + 1}` : `/virtual/${enc(v.id)}${v.series ? '/points' : ''}`);
    window.scrollTo(0, 0);
  });
  const nearest = near == null ? null : coarse.reduce((a, t) => (Math.abs(t - near) < Math.abs(a - near) ? t : a), coarse[0]);

  return (
    <>
      <Notice msg={msg} onClose={clear} />
      <Section id="p-far" title={side.far}
        end={back < film.duration ? <button type="button" className="btn btn-sm" onClick={() => setBack((b) => b + side.look)}>{side.farther}</button> : null}>
        <span className="muted">One frame every {side.step} seconds, {side.reach}.</span>
        <div className="pick-frames">
          {coarse.map((t) => <Frame key={t} still={still} t={t} on={t === nearest} onPick={() => look(t)} />)}
        </div>
      </Section>
      {near != null && (
        <div ref={close} style={{ scrollMarginTop: 80 }}>
          <Section id="p-near" title="Now the exact one">
            <span className="muted">{side.near}</span>
            <div className="pick-frames">
              {fineTimes(near, film.duration, side.before, side.fine).map((t) => <Frame key={t} still={still} t={t} on={t === at} onPick={() => pick(t)} />)}
            </div>
          </Section>
        </div>
      )}
      <div className="pick-save">
        <span className="muted">
          {good ? side.says(typed, v, film) : side.empty}
        </span>
        <label className="lab" htmlFor="p-time">{side.label}</label>
        <input id="p-time" aria-label={side.label} className="inp mono" value={text} placeholder={side.example} aria-invalid={Boolean(text) && !good}
          onChange={(e) => { setText(e.target.value); setAt(parseTime(e.target.value)); }} />
        <button type="button" className="btn" disabled={busy} onClick={() => save(null)}>{side.whole}</button>
        <button type="button" className="btn btn-primary" disabled={busy || !good} onClick={() => save(typed)}>
          {next >= 0 ? 'Save, next film' : 'Save'}
        </button>
      </div>
    </>
  );
}

export const VirtualCredits = () => <PickPage end />;
export const VirtualStart = () => <PickPage />;

function PickPage({ end = false }) {
  const { id, n } = useParams();
  const q = useApi(`/virtual/${enc(id)}`);
  const crumb = useCrumbRoot(HOME);
  const i = Number(n) - 1;
  const v = q.data;
  const film = v?.films[i];
  const side = !end ? START : film?.episode ? END : CREDITS;
  usePageTitle(film ? `${{ start: 'Start', credits: film.episode ? 'End' : 'Credits' }[side.field]} of ${film.title}` : null);
  if (!v) return <div className="page">{q.error ? <ErrorBox error={q.error} onRetry={q.reload} /> : <Loading />}</div>;
  const crumbs = [crumb.root, [v.title, `/virtual/${enc(id)}`], ...(v.series ? [['Starts and ends', `/virtual/${enc(id)}/points`]] : [])];
  const why = !film ? `This movie has no such ${nounOf(v)} any more.`
    : end && i === v.films.length - 1 ? `The last ${nounOf(v)} always plays to its end, credits included.`
      : !film.on_disk || !film.duration ? `This ${nounOf(v)}’s file can’t be read right now.` : null;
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
          <h1>{film.episode ? side.title : side.title.replace('episode', 'film')}</h1>
          <span className="muted">{film.title} · {nounOf(v)} {i + 1} of {v.films.length}</span>
        </div>
      </header>
      <Picker key={`${film.id} ${side.field}`} v={v} film={film} n={i} side={side} />
    </div>
  );
}
