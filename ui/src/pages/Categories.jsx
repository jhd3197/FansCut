// Categories (/categories): FansCut's own lists of films that belong together, and yours,
// kept as collections in Plex and Jellyfin. One of them: /categories/:id.
import { useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router';
import { api } from '../lib/api.js';
import { categoryCover, categoryGroups, placeLine, shelvesOn, sizeLine } from '../lib/categories.js';
import { useAct, useCrumbRoot, useFrom, usePageTitle, usePoll } from '../lib/hooks.js';
import { cutTo } from '../lib/virtual.js';
import { ArtPoster, Poster, Search, Section, enc } from '../components/kit.jsx';
import { Hero, Top } from '../components/Top.jsx';
import { PictureButton } from '../components/PictureButton.jsx';
import { ConfirmButton, ErrorBox, Loading, MoreMenu, Notice, Progress } from '../components/ui.jsx';
import { useApi } from '../lib/store.js';
import './Virtual.css';
import './Categories.css';

const ACTIVE = ['queued', 'running'];
const put = (id, body) => api(`/categories/${enc(id)}`, { method: 'PUT', body });

function Cover({ c }) {
  const [failed, setFailed] = useState(null);
  const src = categoryCover(c);
  if (failed === src || (!c.films?.length && !c.films && !c.made)) return <Poster title={c.name} />;
  return <span className="pst"><img src={src} alt="" loading="lazy" decoding="async" onError={() => setFailed(src)} /></span>;
}

function Tile({ c, shelves, turnOn, busy }) {
  const from = useFrom();
  const [text, cls] = placeLine(c);
  const names = shelves.map(([, name]) => name).join(' and ');
  return (
    <div className="vset">
      <Link className="tile" to={`/categories/${enc(c.id)}`} state={from}>
        <Cover c={c} />
        <span className="cap">
          <b className="cap-title">{c.name}</b>
          <span className="meta">{sizeLine(c)}</span>
          {text && <span className={`tiny ${cls}`}>{text}</span>}
        </span>
      </Link>
      {!c.plex && !c.jellyfin && shelves.length > 0 && (
        <button type="button" className="btn btn-sm" disabled={busy} aria-label={`Add ${c.name} to ${names}`} onClick={() => turnOn(c)}>Add to {names}</button>
      )}
    </div>
  );
}

function NewCategory({ act, busy }) {
  const nav = useNavigate();
  const [name, setName] = useState(null); // null: only the button
  if (name == null) return <button type="button" className="btn btn-primary" onClick={() => setName('')}>New category</button>;
  const make = (e) => {
    e.preventDefault();
    act(async () => { const c = await api('/categories', { method: 'POST', body: { name } }); nav(`/categories/${enc(c.id)}`); });
  };
  return (
    <form className="row" onSubmit={make} onKeyDown={(e) => { if (e.key === 'Escape') setName(null); }}>
      <input className="inp" autoFocus aria-label="Name of the new category" placeholder="Its name" maxLength={120} value={name} onChange={(e) => setName(e.target.value)} />
      <button type="submit" className="btn btn-primary" disabled={busy || !name.trim()}>Make it</button>
    </form>
  );
}

export function Categories() {
  usePageTitle('Categories');
  const q = useApi('/categories');
  const { act, msg, busy, clear } = useAct();
  const [find, setFind] = useState('');
  const job = q.data?.job;
  const active = ACTIVE.includes(job?.status);
  usePoll(q.reload, 2000, active);
  if (!q.data) return <div className="page">{q.error ? <ErrorBox error={q.error} onRetry={q.reload} /> : <Loading />}</div>;
  const shelves = shelvesOn(q.data.shelves);
  const g = categoryGroups(q.data.categories, find);
  const turnOn = (c) => act(() => put(c.id, Object.fromEntries(shelves.map(([k]) => [k, true]))));
  const tiles = (list) => <div className="grid">{list.map((c) => <Tile key={c.id} c={c} shelves={shelves} turnOn={turnOn} busy={busy} />)}</div>;
  return (
    <div className="page">
      <Top name="Categories" tabs="library">
        <Search value={find} onChange={setFind} label="Find a category" />
        <NewCategory act={act} busy={busy} />
        {g.on.length > 0 && <MoreMenu items={[[active ? 'Updating' : 'Update them now', () => act(() => api('/categories/sync', { method: 'POST' })), { disabled: busy || active }]]} />}
      </Top>
      <Notice msg={msg} onClose={clear} />
      <ErrorBox error={q.error} onRetry={q.reload} />
      {!shelves.length && <span className="muted"><Link to="/settings">Connect Plex or Jellyfin</Link> to have them there.</span>}
      {active && <div className="virt-status" role="status"><Progress value={job.progress} /><span className="muted">{job.message || 'Waiting to start'}</span></div>}
      {g.on.length > 0 && <Section id="c-on" title="In your player" count={g.on.length}>{tiles(g.on)}</Section>}
      {g.ready.length > 0 && <Section id="c-ready" title="From your library" count={g.ready.length}>{tiles(g.ready)}</Section>}
      {g.few.length > 0 && (
        <Section id="c-few" title="Not enough films" count={g.few.length}>
          <ul className="cat-few">{g.few.map((c) => <li key={c.id}><Link to={`/categories/${enc(c.id)}`}>{c.name}</Link></li>)}</ul>
        </Section>
      )}
      {find && !g.on.length && !g.ready.length && !g.few.length && <span className="muted">No category called “{find}”.</span>}
    </div>
  );
}

// -- one of them ------------------------------------------------------------------------

function Switch({ id, on, disabled, onChange, children, note, problem }) {
  return (
    <div className="cat-switch">
      <button type="button" role="switch" className="toggle" aria-checked={on} aria-labelledby={id} disabled={disabled} onClick={() => onChange(!on)} />
      <span>
        <span id={id}>{children}</span>
        {note && <span className="tiny muted">{note}</span>}
        {problem && <span className="tiny c-warn">{problem}</span>}
      </span>
    </div>
  );
}

const inPlaces = (c, k) => {
  const places = c.places[k];
  if (!c[k]) return null;
  return places ? `${c.kept[k]} in ${places.join(', ')}` : 'Being added';
};

function Where({ c, change, busy }) {
  const shelves = c.shelves;
  return (
    <div className="cat-switches">
      {[['plex', 'Plex'], ['jellyfin', 'Jellyfin']].map(([k, name]) => (
        <Switch key={k} id={`c-${k}`} on={c[k]} disabled={busy || (!shelves[k] && !c[k])} onChange={(on) => change({ [k]: on })}
          note={shelves[k] ? (c.problems[k] ? null : inPlaces(c, k)) : <>Set it up in <Link to="/settings">Settings</Link></>} problem={c.problems[k]}>
          Collection in {name}
        </Switch>
      ))}
      {c.plex && <Switch id="c-home" on={c.home} disabled={busy} onChange={(on) => change({ home: on })}>Row on the Plex home page</Switch>}
    </div>
  );
}

function Film({ f, label, onClick, busy }) {
  return (
    <div className="vset">
      <Link className="tile" to={`/movies/${enc(f.key)}`}>
        <ArtPoster keys={f.art ? [f.art] : []} fallback={<Poster title={f.title} />} />
        <span className="cap"><span><b>{f.title}</b>{f.year ? <span className="muted"> {f.year}</span> : null}</span></span>
      </Link>
      <button type="button" className="btn btn-sm" disabled={busy} aria-label={`${label}: ${f.title}`} onClick={onClick}>{label}</button>
    </div>
  );
}

function AddFilms({ c, change, busy }) {
  const { data } = useApi('/library/movies', { quiet: true });
  const [find, setFind] = useState('');
  const q = find.trim().toLowerCase();
  const inside = new Set(c.films.map((f) => f.key));
  const found = q.length < 2 ? [] : (data?.movies || [])
    .filter((m) => !m.version_of && !inside.has(m.key) && m.title.toLowerCase().includes(q))
    .sort((a, b) => a.title.toLowerCase().indexOf(q) - b.title.toLowerCase().indexOf(q)).slice(0, 8);
  return (
    <div className="cat-add">
      <Search value={find} onChange={setFind} label="Find a film to add" />
      {found.length > 0 && (
        <ul>{found.map((m) => (
          <li key={m.key}><button type="button" className="btn btn-sm" disabled={busy} onClick={() => { change({ add: [m.key] }); setFind(''); }}>Add {m.title}{m.year ? ` (${m.year})` : ''}</button></li>
        ))}</ul>
      )}
      {q.length > 1 && data && !found.length && <span className="tiny muted">Not in your library.</span>}
    </div>
  );
}

export function CategoryPage() {
  const { id } = useParams();
  const nav = useNavigate();
  const from = useFrom();
  const q = useApi(`/categories/${enc(id)}`);
  const all = useApi('/categories', { quiet: true });
  const crumb = useCrumbRoot(['Categories', '/categories']);
  const { act, msg, busy, clear } = useAct();
  const [name, setName] = useState(null); // while it is being changed
  const c = q.data;
  const active = ACTIVE.includes(all.data?.job?.status);
  usePoll(() => { q.reload(); all.reload(); }, 2000, active);
  usePageTitle(c?.name);
  if (!c) return <div className="page">{q.error ? <><Top crumbs={[crumb.root, ['Not found']]} /><ErrorBox error={q.error} onRetry={q.reload} /></> : <Loading />}</div>;

  const change = (body) => act(async () => { await put(id, body); await q.reload(); });
  const cover = (init) => act(async () => { await api(`/categories/${enc(id)}/cover`, init); await q.reload(); });
  const rename = () => { if (name != null && name.trim() !== c.name) change({ name }); setName(null); };
  const remove = () => act(async () => { await api(`/categories/${enc(id)}`, { method: 'DELETE' }); nav('/categories'); }, `Deleted ${c.name}`);
  const made = c.kind === 'cuts';
  return (
    <div className="page">
      <Top crumbs={[crumb.root]} />
      <Hero title={c.name} art={<Cover c={{ ...c, films: c.films.length }} />} meta={made ? 'All FansCut made for you' : sizeLine({ films: c.films.length, made: c.made.length })}>
        <Where c={c} change={change} busy={busy} />
      </Hero>
      <Notice msg={msg} onClose={clear} />

      {c.made.length > 0 && (
        <Section id="c-made" title="Made by FansCut" count={c.made.length}>
          <ul className="cat-few">{c.made.map((m) => <li key={`${m.kind}${m.id}`}>{m.id ? <Link to={cutTo(m)} state={from}>{m.title}</Link> : m.title}</li>)}</ul>
        </Section>
      )}
      {!made && (
        <Section id="c-films" title="Films" count={c.films.length} end={<AddFilms c={c} change={change} busy={busy} />}>
          {c.films.length > 0
            ? <div className="grid">{c.films.map((f) => <Film key={f.key} f={f} label="Leave out" busy={busy} onClick={() => change({ drop: [f.key] })} />)}</div>
            : <span className="muted">No films yet.</span>}
        </Section>
      )}
      {c.without.length > 0 && (
        <Section id="c-without" title="Left out" count={c.without.length}>
          <div className="grid">{c.without.map((f) => <Film key={f.key} f={f} label="Put back" busy={busy} onClick={() => change({ add: [f.key] })} />)}</div>
        </Section>
      )}
      <Section id="c-look" title="Name and poster">
        {!made && (
          <span className="row wrap">
            <input className="inp" aria-label="Name" maxLength={120} value={name ?? c.name} onChange={(e) => setName(e.target.value)} onBlur={rename} onKeyDown={(e) => { if (e.key === 'Enter') rename(); }} />
            {c.kind === 'list' && c.own_name && <button type="button" className="btn btn-sm" disabled={busy} onClick={() => change({ name: '' })}>Use its first name</button>}
          </span>
        )}
        <div className="row wrap">
          {c.films.length > 0 && <Link className="btn btn-sm" to={`/categories/${enc(id)}/cover`}>Design a poster</Link>}
          <PictureButton disabled={busy} onPick={(file) => cover({ method: 'PUT', body: file })} />
          {c.own_cover && <button type="button" className="btn btn-sm" disabled={busy} onClick={() => cover({ method: 'DELETE' })}>Back to the collage</button>}
        </div>
      </Section>
      {c.kind === 'own' && <div><ConfirmButton className="btn btn-danger" confirmText="Delete it, and its collections? The films stay" disabled={busy} onConfirm={remove}>Delete this category</ConfirmButton></div>}
    </div>
  );
}
