// Virtual movies (/virtual): the ones you made, and every film series in the library that
// can be joined into one, found by FansCut itself.
import { useEffect, useRef, useState } from 'react';
import { Link, useNavigate } from 'react-router';
import { api } from '../lib/api.js';
import { useAct, useFrom, usePageTitle, usePoll } from '../lib/hooks.js';
import { coverUrl, reasons, setGroups, virtualState } from '../lib/virtual.js';
import { ArtPoster, Poster, Search, Section, enc, hm } from '../components/kit.jsx';
import { ErrorBox, Loading, Notice, Progress } from '../components/ui.jsx';
import { useApi } from '../lib/store.js';
import { toast } from '../lib/toast.js';
import { useJoinFilms } from '../lib/useJoinFilms.js';
import './Virtual.css';

const ACTIVE = ['queued', 'running'];
const FIRST = 24; // tiles before "Show all"

function Mine({ v }) {
  const from = useFrom();
  const [text, cls] = virtualState(v);
  return (
    <Link className="tile" to={`/virtual/${enc(v.id)}`} state={from}>
      <span className="pst"><img src={coverUrl(v)} alt="" loading="lazy" decoding="async" /></span>
      <span className="cap">
        <b className="cap-title">{v.title}</b>
        <span className="meta">{[`${v.films.length} ${v.series ? 'episodes' : 'films'}`, v.duration && hm(v.duration / 60)].filter(Boolean).join(' · ')}</span>
        {text !== 'Ready to play' && <span className={cls}>{text}</span>}
      </span>
    </Link>
  );
}

function SetTile({ s, join, busy, plex }) {
  const from = useFrom();
  const here = s.films.filter((f) => f.key);
  const missing = s.films.filter((f) => !f.key);
  const some = s.state === 'some';
  const use = some ? here.filter((f) => s.fits.includes(f.key)) : here;
  const label = some ? `Join ${use.length} of them` : 'Join';
  const go = (toPlex) => join({ title: s.name, movies: use.map((f) => f.key), intermission: s.intermission }, toPlex);
  return (
    <div className="vset">
      <ArtPoster keys={use.map((f) => f.art)} layout="slices" fallback={<Poster title={s.name} kind="merge" bare />} />
      <div className="cap">
        <b className="cap-title">{s.name}</b>
        <span className="meta">{[missing.length ? `${here.length} of ${s.films.length} films` : `All ${here.length} films`, s.duration && hm(s.duration / 60)].filter(Boolean).join(' · ')}</span>
        {some && <span className="tiny muted">{reasons(s)}</span>}
        {missing.length > 0 && (
          <span className="tiny muted" title={missing.map((f) => f.title).join('\n')}>
            Not in your library: {missing.slice(0, 2).map((f) => f.title).join(', ')}{missing.length > 2 ? ` and ${missing.length - 2} more` : ''}
          </span>
        )}
      </div>
      {s.joined
        ? <Link className="btn btn-sm" to={`/virtual/${enc(s.joined.id)}`} state={from}>Open {s.joined.title}</Link>
        : (
          <div className="vset-do">
            {plex && <button type="button" className="btn btn-sm btn-primary" disabled={busy} aria-label={`Add to Plex: ${s.name}`} onClick={() => go(true)}>Add to Plex</button>}
            <button type="button" className="btn btn-sm" disabled={busy} aria-label={`${label}: ${s.name}`} onClick={() => go(false)}>{label}</button>
          </div>
        )}
    </div>
  );
}

function Tiles({ id, title, note, sets, join, busy, plex }) {
  const [all, setAll] = useState(false);
  if (!sets.length) return null;
  const shown = all ? sets : sets.slice(0, FIRST);
  return (
    <Section id={id} title={title} count={sets.length}
      end={sets.length > FIRST ? <button type="button" className="btn btn-sm" onClick={() => setAll((x) => !x)}>{all ? 'Show fewer' : 'Show all'}</button> : null}>
      {note && <span className="muted">{note}</span>}
      <div className="grid">{shown.map((s) => <SetTile key={s.id} s={s} join={join} busy={busy} plex={plex} />)}</div>
    </Section>
  );
}

// Looks once by itself when there are series nobody has checked yet.
function useFinder() {
  const q = useApi('/virtual/sets');
  const { act, msg, busy, clear } = useAct();
  const asked = useRef(false);
  const job = q.data?.job;
  const active = ACTIVE.includes(job?.status);
  usePoll(q.reload, 2500, active);
  const { reload } = q;
  const look = () => act(async () => { await api('/virtual/sets/look', { method: 'POST' }); await reload(); });
  const fresh = Boolean(q.data) && !active && !['failed', 'cancelled'].includes(job?.status) && q.data.sets.some((s) => s.state === 'unchecked');
  useEffect(() => {
    if (!fresh || asked.current) return;
    asked.current = true;
    api('/virtual/sets/look', { method: 'POST' }).then(reload, () => {});
  }, [fresh, reload]);
  return { q, job, active, look, act, msg, busy, clear };
}

// Make the movie a cut file describes, from the files in this library.
function FromCut({ act, busy }) {
  const nav = useNavigate();
  const file = useRef(null);
  const pick = async (e) => {
    const f = e.target.files[0];
    e.target.value = '';
    if (!f) return;
    await act(async () => {
      let cut;
      try { cut = JSON.parse(await f.text()); } catch { throw new Error('That file is not a cut file'); }
      const v = await api('/virtual/from-cut', { method: 'POST', body: { cut } });
      if (v.missing.length) toast(`Not in your library, so left out: ${v.missing.slice(0, 4).join(', ')}${v.missing.length > 4 ? ` and ${v.missing.length - 4} more` : ''}`, { ok: false, ms: 15000 });
      nav(`/virtual/${enc(v.id)}`);
    });
  };
  return (
    <>
      <button type="button" className="btn" disabled={busy} onClick={() => file.current.click()}>Open a cut file</button>
      <input ref={file} type="file" accept="application/json,.json" hidden onChange={pick} data-testid="cut-file" />
    </>
  );
}

export function VirtualLibrary() {
  usePageTitle('Virtual movies');
  const mine = useApi('/virtual');
  const { q, job, active, look, act, msg, busy, clear } = useFinder();
  const { join, msg: joinMsg, busy: joining, clear: clearJoin } = useJoinFilms();
  const toPlex = Boolean(useApi('/virtual/plex', { quiet: true }).data?.ready);
  const [find, setFind] = useState('');
  const own = mine.data?.virtual || [];
  usePoll(mine.reload, 3000, own.some((v) => !v.served && !v.problems));
  const g = setGroups(q.data?.sets || [], find);
  return (
    <div className="page">
      <header className="virt-head">
        <div>
          <h1>Virtual movies</h1>
          <span className="muted">A film series or a show played as one long movie, straight from the files you have. Nothing is copied.</span>
        </div>
        <FromCut act={act} busy={busy} />
        <button type="button" className="btn" disabled={busy || active || !q.data} onClick={look}>{active ? 'Checking' : 'Check my library again'}</button>
      </header>
      <Notice msg={msg || joinMsg} onClose={() => { clear(); clearJoin(); }} />
      <ErrorBox error={mine.error} onRetry={mine.reload} />

      {mine.data && (
        <Section id="v-mine" title="Yours" count={own.length}>
          {own.length ? <div className="grid">{own.map((v) => <Mine key={v.id} v={v} />)}</div>
            : <span className="muted">None yet. Join one of the series below, any films from a collection’s page, or a whole show from its own page.</span>}
        </Section>
      )}

      {q.error && !q.data ? <ErrorBox error={q.error} onRetry={q.reload} /> : !q.data ? <Loading /> : (
        <>
          {active && (
            <div className="virt-status" role="status">
              <Progress value={job.progress} />
              <span className="muted">{job.message || 'Checking which films fit together'}</span>
            </div>
          )}
          {job?.status === 'failed' && <div className="virt-status"><span className="state state-look">{job.message || 'Checking your library failed'}</span></div>}
          {q.data.sets.length > 8 && <div className="virt-find"><Search value={find} onChange={setFind} label="Find a series" /></div>}
          <Tiles id="v-ready" title="Ready to join" sets={g.ready} join={join} busy={joining} plex={toPlex} />
          <Tiles id="v-some" title="Some films fit" note="The others can’t be joined yet, so this makes a movie without them." sets={g.some} join={join} busy={joining} plex={toPlex} />
          {g.blocked.length > 0 && (
            <Section id="v-blocked" title="Not yet" count={g.blocked.length}>
              <ul className="vset-list">
                {g.blocked.map((s) => <li key={s.id}><b>{s.name}</b><span className="muted">{reasons(s)}</span></li>)}
              </ul>
            </Section>
          )}
          {g.unchecked.length > 0 && !active && <span className="muted">{g.unchecked.length} more series not checked yet.</span>}
          {!q.data.sets.length && <span className="muted">No film series with two or more films in your library. FansCut knows {q.data.known.toLocaleString('en')} of them, and uses your Plex and Radarr collections too.</span>}
          {find && !g.ready.length && !g.some.length && !g.blocked.length && <span className="muted">No series called “{find}” among the ones checked.</span>}
        </>
      )}
    </div>
  );
}
