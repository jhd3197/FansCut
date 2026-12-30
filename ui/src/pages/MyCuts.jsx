// My cuts: every cut on this machine as a poster grid.
// A new cut is a blank recipe for one franchise; making it happens on /cuts/:id/find.
import { useState } from 'react';
import { Link, useNavigate } from 'react-router';
import { api, openInPlex } from '../lib/api.js';
import { askTo } from '../lib/agent.js';
import { useAct, usePoll } from '../lib/hooks.js';
import { ArtPoster, enc, Poster, Search } from '../components/kit.jsx';
import { Top } from '../components/Top.jsx';
import { Dialog, Empty, ErrorBox, Loading, MoreMenu, Notice } from '../components/ui.jsx';
import { longTime } from '../lib/jobs.js';
import { useApi } from '../lib/store.js';
import { sharePath } from '../lib/community.js';
import { useUpdates } from '../lib/updates.js';
import { coverUrl, cutTo, cutType, virtualState } from '../lib/virtual.js';
import { ShareAsk } from './Community.jsx';
import { JoinShelf } from './JoinShelf.jsx';
import { NeedsFFmpeg } from './Start.jsx';
import './MyCuts.css';

const ACTIVE = ['queued', 'running'];
const MANY = 12; // cuts before there is a search

// Folder Plex sees: the show folder for "Show/Season 01/x.mkv", the movie folder otherwise.
export function plexName(path) {
  const parts = String(path).split(/[\\/]/).filter(Boolean);
  const parent = parts[parts.length - 2];
  if (parent && /^Season \d+$/i.test(parent)) return parts[parts.length - 3] || parent;
  return parent || parts[parts.length - 1] || '';
}

// [text, class] for the line under a cut's name. `made`: it has a finished movie, also one that
// was built for another cut in the list; null while that is being looked up.
export function cutState(job, update, made) {
  if (update) return ['Update available', 'state state-used'];
  if (job && ACTIVE.includes(job.status)) {
    return [job.status === 'queued' ? 'Waiting to build' : `Building ${Math.round((job.progress || 0) * 100)}%`, 'state state-ready'];
  }
  if (job?.status === 'failed') return ['Last build failed', 'state state-look'];
  if (job?.status === 'done' || made) return ['Built', 'state state-ready'];
  return made === null ? ['', ''] : ['Not built yet', 'state state-missing'];
}

const plural = (n, one) => `${n} ${one}${n === 1 ? '' : 's'}`;

// The cut's own poster, else the posters of the films it is made from (as on Discover), else a
// drawn one.
function CutCover({ cut }) {
  const [failed, setFailed] = useState(false);
  if (cut.kind === 'timeline' && cut.poster && !failed) {
    return <img className="mycuts-poster" src={`/api/timelines/${enc(cut.id)}/poster?w=500&v=${cut.poster}`} alt="" loading="lazy" onError={() => setFailed(true)} />;
  }
  if (cut.kind === 'virtual') {
    return <img className="mycuts-poster" src={coverUrl(cut)} alt="" loading="lazy" />;
  }
  return (
    <span className="mycuts-poster">
      <ArtPoster keys={cut.art} layout={cut.kind === 'playlist' ? 'stack' : 'split'} fallback={<Poster title={cut.title} />} />
    </span>
  );
}

// Small form: which franchise, and a name. Creates the blank cut and opens Find scenes.
function NewCutDialog({ onClose }) {
  const nav = useNavigate();
  const colQ = useApi('/library/collections');
  const serQ = useApi('/library/series', { quiet: true });
  const [pick, setPick] = useState('');
  const [title, setTitle] = useState('');
  const { act, msg, busy, clear } = useAct({ inline: true });
  const cols = (colQ.data?.collections || []).filter((c) => c.films > 0);
  const shows = serQ.data?.series || [];

  const create = (e) => {
    e.preventDefault();
    act(async () => {
      const [kind, id] = [pick.slice(0, 2), pick.slice(2)];
      let key;
      let franchise;
      if (kind === 'c:') {
        const col = await api(`/library/collections/${enc(id)}`);
        const first = (col.films || []).find((f) => f.tmdb_id);
        if (!first) throw new Error(`No film in ${col.name} has a TMDB id yet`);
        key = `movie:${first.tmdb_id}`;
        franchise = col.name;
      } else {
        const show = shows.find((s) => s.key === id);
        key = id;
        franchise = show?.title || id;
      }
      const name = title.trim() || franchise;
      const doc = { schema: 2, kind: 'timeline', title: name, series: { title: franchise }, sources: {}, parts: [] };
      const t = await api(`/series/${enc(key)}/timelines`, { method: 'POST', body: doc });
      nav(`/cuts/${enc(t.id)}/find`);
    });
  };

  return (
    <Dialog title="New cut" onClose={onClose}>
      <form className="mycuts-form" onSubmit={create}>
        <label className="lab" htmlFor="nc-franchise">Franchise</label>
        {colQ.error ? <ErrorBox error={colQ.error} onRetry={colQ.reload} /> : (
          <select id="nc-franchise" className="inp" value={pick} onChange={(e) => setPick(e.target.value)} required autoFocus>
            <option value="" disabled>{colQ.data ? 'Pick one' : 'Loading'}</option>
            {cols.length > 0 && (
              <optgroup label="Films">
                {cols.map((c) => <option key={c.id} value={`c:${c.id}`}>{c.name} ({c.films})</option>)}
              </optgroup>
            )}
            {shows.length > 0 && (
              <optgroup label="Shows">
                {shows.map((s) => <option key={s.key} value={`s:${s.key}`}>{s.title}</option>)}
              </optgroup>
            )}
          </select>
        )}
        <label className="lab" htmlFor="nc-title">Name</label>
        <input id="nc-title" className="inp" value={title} maxLength={200} placeholder="Same as the franchise"
          onChange={(e) => setTitle(e.target.value)} />
        <Notice msg={msg} onClose={clear} />
        <div className="row" style={{ justifyContent: 'flex-end' }}>
          <button type="button" className="btn" onClick={onClose}>Cancel</button>
          <button type="submit" className="btn btn-primary" disabled={busy || !pick}>Find scenes</button>
        </div>
      </form>
    </Dialog>
  );
}

export function MyCuts() {
  const cutsQ = useApi('/cuts');
  const jobsQ = useApi('/jobs');
  const madeQ = useApi('/cuts/made', { quiet: true });
  const settingsQ = useApi('/settings', { quiet: true });
  const sharing = Boolean(useApi('/community', { quiet: true }).data?.up);
  const [doomed, setDoomed] = useState(null);
  const [starting, setStarting] = useState(false);
  const [find, setFind] = useState('');
  const [newer, updated] = useUpdates();
  const { act, msg, busy, clear } = useAct();
  const jobs = jobsQ.data?.jobs || [];
  const running = jobs.some((j) => ACTIVE.includes(j.status));
  usePoll(() => { jobsQ.reload(); if (!running) cutsQ.reload(); }, 2000, running);

  if (cutsQ.error && !cutsQ.data) return <div className="page"><ErrorBox error={cutsQ.error} onRetry={cutsQ.reload} /></div>;
  if (!cutsQ.data) return <div className="page"><Loading /></div>;

  const cuts = cutsQ.data.cuts || [];
  const plex = Boolean(settingsQ.data?.library?.plex?.url);
  const upd = Object.fromEntries(newer.map((u) => [u.id, u]));
  const shown = cuts.filter((c) => c.title.toLowerCase().includes(find.trim().toLowerCase()));
  const lastJob = (tid) => jobs.find((j) => j.kind === 'timeline_render' && j.payload?.timeline_id === tid);

  const update = (c) => act(async () => {
    const r = await api(`/cuts/${enc(c.id)}/update`, { method: 'POST' });
    updated(c.id);
    await cutsQ.reload();
    return r;
  }, (r) => (r.changed ? `Updated ${c.title}${r.summary ? ` (${r.summary})` : ''}. Build it again to re-match the cut points.` : `${c.title} was already up to date`));
  const remove = (cut) => act(async () => {
    await api(cut.kind === 'virtual' ? `/virtual/${enc(cut.id)}` : `/timelines/${enc(cut.id)}`, { method: 'DELETE' });
    setDoomed(null);
    await cutsQ.reload();
  }, `Deleted ${cut.title}`);

  const card = (c) => {
    if (c.kind === 'playlist') {
      return (
        <li key={c.id} className="mycuts-card">
          <Link to={`/discover/${enc(c.suggestion)}`} className="mycuts-link">
            <CutCover cut={c} />
            <span className="mycuts-name hd">{c.title}</span>
          </Link>
          <span className="mycuts-facts">Playlist, {plural(c.films.length, 'film')}</span>
          <span className="mycuts-foot">
            <span className="state state-ready">In Plex</span>
            {plex && <MoreMenu className="btn btn-sm btn-quiet" items={[
              ['Open in Plex', () => act(() => openInPlex(`/playlists/${enc(c.playlist_id)}/plex`))],
            ]} />}
          </span>
        </li>
      );
    }
    if (c.kind === 'virtual') {
      const [state, look] = virtualState(c);
      return (
        <li key={c.id} className="mycuts-card">
          <Link to={cutTo(c)} className="mycuts-link">
            <CutCover cut={c} />
            <span className="mycuts-name hd">{c.title}</span>
          </Link>
          <span className="mycuts-facts">{['Joined', plural(c.films.length, 'film'), c.minutes ? longTime(c.minutes * 60) : null].filter(Boolean).join(', ')}</span>
          <span className="mycuts-foot">
            <span className={look}>{state}</span>
            <MoreMenu LinkAs={Link} className="btn btn-sm btn-quiet" items={[
              ['Open', { to: cutTo(c) }],
              sharing && c.served && [c.shared ? 'Shared' : 'Share', { to: sharePath('virtual', c.id) }],
              ['Delete…', () => setDoomed(c), { danger: true }],
            ]} />
          </span>
        </li>
      );
    }
    const job = lastJob(c.id);
    const u = upd[c.id];
    const [text, cls] = cutState(job, u?.update, madeQ.loading ? null : (madeQ.data?.ids || []).includes(c.id));
    const building = job && ACTIVE.includes(job.status);
    const films = c.tmdb_ids?.length || 0;
    const eps = c.episode_ids?.length || 0;
    const facts = [c.minutes ? longTime(c.minutes * 60) : null, plural(c.segments, 'scene'),
      films ? plural(films, 'film') : eps ? plural(eps, 'episode') : null].filter(Boolean).join(', ');
    return (
      <li key={c.id} className="mycuts-card">
        <Link to={`/cuts/${enc(c.id)}`} className="mycuts-link">
          <CutCover cut={c} />
          <span className="mycuts-name hd">{c.title}</span>
        </Link>
        <span className="mycuts-facts">{facts}</span>
        <span className="mycuts-foot">
          <span className={cls} title={u?.update ? u.summary || undefined : undefined}>{text}</span>
          <MoreMenu LinkAs={Link} className="btn btn-sm btn-quiet" items={[
            u?.update && ['Update', () => update(c), { disabled: busy }],
            building ? ['See how far it is', { to: '/jobs' }] : ['Build', { to: `/cuts/${enc(c.id)}/build` }],
            plex && job?.status === 'done' && ['Open in Plex', () => act(() => openInPlex(`/cuts/${enc(c.id)}/plex`))],
            sharing && c.segments > 0 && [c.shared ? 'Shared' : 'Share', { to: sharePath('timeline', c.id) }],
            ['Delete…', () => setDoomed(c), { danger: true }],
          ]} />
        </span>
      </li>
    );
  };

  return (
    <div className="page mycuts">
      <Top name="My cuts" tabs="cuts">
        {cuts.length > MANY && <Search value={find} onChange={setFind} label="Search my cuts" />}
        <MoreMenu label="New cut" LinkAs={Link} className="btn btn-primary" items={[
          ['Ask your AI', { to: askTo() }],
          ['Pick scenes', () => setStarting(true)],
          ['Join films', { to: '/library?join=1' }],
          ['Use a template', { to: '/new' }],
        ]} />
      </Top>
      <NeedsFFmpeg />
      <Notice msg={msg} onClose={clear} />
      <ErrorBox error={jobsQ.error} onRetry={jobsQ.reload} />
      <ShareAsk />

      {!cuts.length && <Empty>No cuts yet. <Link to="/community">Community</Link> has some you can add.</Empty>}
      {cuts.length > 0 && !shown.length && <Empty>No cut is called “{find.trim()}”.</Empty>}
      {shown.length > 0 && <ul className="mycuts-grid" aria-label="Your cuts">{shown.map(card)}</ul>}

      {!find && <JoinShelf title="Ready to join" most={3} />}

      {starting && <NewCutDialog onClose={() => setStarting(false)} />}
      {doomed && (
        <Dialog title={`Delete ${doomed.title}?`} onClose={() => setDoomed(null)}>
          <p className="muted" style={{ margin: 0 }}>
            {doomed.kind === 'virtual' ? 'It stops showing in your players. The films it plays stay where they are.'
              : 'This removes the cut and its matched cut points. Files already built stay where they are.'}
            {cutType(doomed) !== 'movie' && ' If it is under its film in Plex, it goes away there.'}
          </p>
          <div className="row" style={{ justifyContent: 'flex-end' }}>
            <button type="button" className="btn" onClick={() => setDoomed(null)}>Keep it</button>
            <button type="button" className="btn btn-danger" disabled={busy} onClick={() => remove(doomed)}>Delete</button>
          </div>
        </Dialog>
      )}
    </div>
  );
}
