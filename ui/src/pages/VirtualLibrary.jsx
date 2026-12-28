// Join a series (/virtual): the ready-made ones, and every film series in the library that can
// play as one movie, found by FansCut itself. The ones that are made are under My cuts.
import { useRef, useState } from 'react';
import { Link } from 'react-router';
import { useFrom, usePageTitle } from '../lib/hooks.js';
import { sourceSummary } from '../lib/labels.js';
import { fmtBytes, haveOf, needsCopies, plays, reasons, setGroups } from '../lib/virtual.js';
import { ArtPoster, Poster, Search, Section, enc, hm } from '../components/kit.jsx';
import { ErrorBox, Loading, MoreMenu, Notice, Progress } from '../components/ui.jsx';
import { Top } from '../components/Top.jsx';
import { revalidateSoon, useApi } from '../lib/store.js';
import { useJoinFilms } from '../lib/useJoinFilms.js';
import { useReadyMade } from '../lib/useReadyMade.js';
import { Connect } from './Start.jsx';
import { PlexNeeds } from './VirtualPlex.jsx';
import './Virtual.css';

const FIRST = 24; // tiles before "Show all"

function SetTile({ s, join, busy, plex }) {
  const from = useFrom();
  const here = s.films.filter((f) => f.key);
  const missing = s.films.filter((f) => !f.key);
  const [all, setAll] = useState(false); // the films that need a copy too
  const some = s.state === 'some';
  const copies = Boolean(s.copies) && (!some || all);
  const use = some && !copies ? here.filter((f) => s.fits.includes(f.key)) : here;
  const long = copies ? s.copies.duration : s.duration;
  const label = plex ? 'Add to Plex' : some ? `Join ${copies ? 'all' : use.length}` : 'Join';
  return (
    <div className="vset">
      <ArtPoster keys={use.map((f) => f.art)} layout="slices" fallback={<Poster title={s.name} />} />
      <div className="cap">
        <b className="cap-title">{s.name}</b>
        <span className="meta" title={missing.map((f) => f.title).join('\n') || undefined}>{[missing.length ? `${here.length} of ${s.films.length} films` : `All ${here.length} films`, long && hm(long / 60)].filter(Boolean).join(' · ')}</span>
        {s.copies && !some ? <span className="tiny">{needsCopies(s.copies)}</span> : s.problems.length > 0 && <span className="tiny muted">{reasons(s)}</span>}
        {s.copies && some && !s.joined && (
          <label className="check tiny">
            <input type="checkbox" checked={all} disabled={busy} onChange={(e) => setAll(e.target.checked)} aria-label={`Include all films of ${s.name}`} />
            With {s.copies.films.length === 1 ? 'a copy' : `copies of ${s.copies.films.length}`} that fit{s.copies.films.length === 1 ? 's' : ''}, up to {fmtBytes(s.copies.size)}
          </label>
        )}
      </div>
      {s.joined
        ? <Link className="btn" to={`/virtual/${enc(s.joined.id)}`} state={from} aria-label={`Open ${s.joined.title}`}>Open</Link>
        : <button type="button" className="btn" disabled={busy} aria-label={`${label}: ${s.name}`} onClick={() => join({ title: s.name, movies: use.map((f) => f.key), intermission: s.intermission, copies }, plex)}>{label}</button>}
    </div>
  );
}

// One that comes with FansCut, already cut and checked.
function ReadyTile({ r, join, busy, plex }) {
  const from = useFrom();
  const label = plex ? 'Add to Plex' : 'Join';
  return (
    <div className="vset" title={plays(r.of)}>
      <ArtPoster keys={r.art} layout={r.art.length > 1 ? 'slices' : 'single'} fallback={<Poster title={r.title} />} />
      <div className="cap">
        <b className="cap-title">{r.title}</b>
        <span className="meta" title={r.missing.join('\n') || undefined}>{haveOf(r)} · {hm(r.duration / 60)}</span>
        {r.copies && !r.joined && <span className="tiny">{needsCopies(r.copies, r.episodes ? 'episode' : 'film')}</span>}
      </div>
      {r.joined
        ? <Link className="btn" to={`/virtual/${enc(r.joined.id)}`} state={from} aria-label={`Open ${r.joined.title}`}>Open</Link>
        : <button type="button" className="btn" disabled={busy} aria-label={`${label}: ${r.title}, ready-made`} onClick={() => join({ ready: r.id }, plex)}>{label}</button>}
    </div>
  );
}

function Tiles({ id, title, sets, join, busy, plex }) {
  const [all, setAll] = useState(false);
  if (!sets.length) return null;
  const shown = all ? sets : sets.slice(0, FIRST);
  return (
    <Section id={id} title={title} count={sets.length}
      end={sets.length > FIRST ? <button type="button" className="btn btn-sm" onClick={() => setAll((x) => !x)}>{all ? 'Show fewer' : 'Show all'}</button> : null}>
      <div className="grid">{shown.map((s) => <SetTile key={s.id} s={s} join={join} busy={busy} plex={plex} />)}</div>
    </Section>
  );
}

// Make the movie a cut file describes, from the files in this library.
function CutFile({ file, act, join }) {
  const pick = async (e) => {
    const f = e.target.files[0];
    e.target.value = '';
    if (!f) return;
    let cut;
    await act(async () => {
      try { cut = JSON.parse(await f.text()); } catch { cut = null; }
      if (!cut || typeof cut !== 'object') throw new Error('That file is not a cut file');
    });
    if (cut) await join({ cut });
  };
  return <input ref={file} type="file" accept="application/json,.json" hidden onChange={pick} data-testid="cut-file" />;
}

export function VirtualLibrary() {
  usePageTitle('Join a series');
  const { ready, finder } = useReadyMade();
  const { q, job, active, look, act, msg, busy, clear } = finder;
  const { join, msg: joinMsg, busy: joining, clear: clearJoin } = useJoinFilms();
  const toPlex = Boolean(useApi('/virtual/plex', { quiet: true }).data?.ready);
  const sources = sourceSummary(useApi('/settings', { quiet: true }).data);
  const [find, setFind] = useState('');
  const file = useRef(null);
  const g = setGroups(q.data?.sets || [], find);
  const made = ready.filter((r) => r.title.toLowerCase().includes(find.trim().toLowerCase()));
  return (
    <div className="page">
      <Top name="Join a series" tabs="cuts">
        {q.data?.sets.length > 8 && <Search value={find} onChange={setFind} label="Find a series" />}
        <Link className="btn btn-primary" to="/library?join=1">Pick films</Link>
        <MoreMenu items={[
          ['Open a cut file', () => file.current.click(), { disabled: busy || joining }],
          [active ? 'Checking your library' : 'Check my library again', look, { disabled: busy || active || !q.data }],
        ]} />
        <CutFile file={file} act={act} join={join} />
      </Top>
      <Notice msg={msg || joinMsg} onClose={() => { clear(); clearJoin(); }} />
      {sources && !sources.on && <Connect onDone={() => { revalidateSoon(); look(); }} />}

      {made.length > 0 && (
        <Section id="v-made" title="Ready-made" count={made.length}>
          <PlexNeeds />
          <div className="grid">{made.map((r) => <ReadyTile key={r.id} r={r} join={join} busy={joining} plex={toPlex} />)}</div>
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
          <Tiles id="v-ready" title="Ready to join" sets={g.ready} join={join} busy={joining} plex={toPlex} />
          <Tiles id="v-some" title="Some films fit" sets={g.some} join={join} busy={joining} plex={toPlex} />
          <Tiles id="v-copy" title="Needs a copy first" sets={g.copy} join={join} busy={joining} plex={toPlex} />
          {g.blocked.length > 0 && (
            <Section id="v-blocked" title="Can’t be joined" count={g.blocked.length}>
              <ul className="vset-list">
                {g.blocked.map((s) => <li key={s.id}><b>{s.name}</b><span className="muted">{reasons(s)}</span></li>)}
              </ul>
            </Section>
          )}
          {g.unchecked.length > 0 && !active && <span className="muted">{g.unchecked.length} more series not checked yet.</span>}
          {!q.data.sets.length && !ready.length && sources?.on > 0 && <span className="muted">No series with two or more films in your library.</span>}
          {q.data.sets.length > 0 && !find && !active && !made.length && !Object.values(g).some((list) => list.length) && <span className="muted">Every series that fits is joined. <Link to="/">See your cuts</Link></span>}
          {find && !g.ready.length && !g.some.length && !g.copy.length && !g.blocked.length && !made.length && <span className="muted">No series is called “{find.trim()}”.</span>}
        </>
      )}
    </div>
  );
}
