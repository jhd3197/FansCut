// The community: every shared cut (/community), one of them (/community/:id), sharing one's
// own (/virtual/:id/share and /cuts/:id/share), and the question that leads there.
import { useEffect, useRef, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router';
import { api } from '../lib/api.js';
import { rise } from '../lib/crowd.js';
import { askOf, communityPath, enough, fits, fromRepo, lengthOf, placeOf, sharePath, sizeOf, starsOf, whatOf } from '../lib/community.js';
import { useAct, useCrumbRoot, useFrom, usePageTitle, usePoll } from '../lib/hooks.js';
import { useApi } from '../lib/store.js';
import { fmtTime } from '../lib/time.js';
import { toast } from '../lib/toast.js';
import { cutTo, leftOut } from '../lib/virtual.js';
import { ArtPoster, Poster, Search, enc } from '../components/kit.jsx';
import { Hero, Top } from '../components/Top.jsx';
import { ConfirmButton, ErrorBox, Loading, Notice, Progress } from '../components/ui.jsx';
import './Community.css';

const ACTIVE = ['queued', 'running'];
const ROWS = 10; // films or episodes listed before "Show all"

// -- "Want to share it?" --------------------------------------------------------------------

// One question at a time. `only`: about this cut and no other ({kind, id}), on its own page.
// `now`: how far that cut is; looks again when it changes, as a cut that is done can be asked about.
export function ShareAsk({ only, now }) {
  const q = useApi('/community', { quiet: true });
  const { reload } = q;
  const was = useRef(now);
  useEffect(() => {
    if (was.current && was.current !== now) reload();
    was.current = now;
  }, [now, reload]);
  const from = useFrom();
  const { act, busy } = useAct();
  const a = (q.data?.asks || []).find((x) => !only || (x.kind === only.kind && x.id === only.id));
  if (!a) return null;
  const [done, means] = askOf(a);
  const later = () => act(async () => { await api(`/community/mine/${a.kind}/${enc(a.id)}/later`, { method: 'POST' }); await q.reload(); });
  return (
    <section className="comm-ask" aria-label={`Share ${a.title}`}>
      <p>{done} Want to share it with the community?<span>{means}</span></p>
      <div className="row">
        <Link className="btn btn-primary" to={sharePath(a.kind, a.id)} state={from}>Share it</Link>
        <button type="button" className="btn btn-ghost" disabled={busy} onClick={later}>Not now</button>
      </div>
    </section>
  );
}

// -- the shared cuts --------------------------------------------------------------------------

export function CommunityArt({ c }) {
  const [failed, setFailed] = useState(false);
  const drawn = <Poster title={c.name} />;
  if (c.poster && !failed) return <span className="pst"><img src={c.poster} alt="" loading="lazy" onError={() => setFailed(true)} /></span>;
  return <ArtPoster keys={c.art} layout={c.art.length > 1 ? 'slices' : 'single'} fallback={drawn} />;
}

// Make a shared cut from the user's own files, and open it.
function useAdd() {
  const nav = useNavigate();
  const { act, busy } = useAct();
  const plex = Boolean(useApi('/virtual/plex', { quiet: true }).data?.ready);
  const add = (c) => act(async () => {
    const r = await api(`/community/${enc(c.id)}/add`, { method: 'POST' });
    if (r.missing.length) toast(leftOut(r.missing), { ok: false, ms: 15000 });
    if (plex && r.kind === 'virtual') await api(`/virtual/${enc(r.id)}/plex`, { method: 'POST', body: {} });
    rise({ mood: 'sit' });
    nav(cutTo(r), { state: { from: { label: 'Community', to: '/community' } } });
  });
  return { add, busy, label: (c) => (plex && c.made === 'joined' ? 'Add to Plex' : 'Add') };
}

function Do({ c, adding, primary }) {
  const from = useFrom();
  const cls = `btn${primary ? ' btn-primary' : ''}`;
  // The repo may now offer a whole collection. Its page also opens an installed single cut.
  if (c.here) return <Link className={cls} to={c.repo ? to(c) : cutTo(c.here)} state={from} aria-label={`Open ${c.name}`}>Open</Link>;
  // In the list, a cut that lacks a film is only looked at: its page offers it without that film.
  if (c.repo || c.status !== 'ready') return <Link className={cls} to={to(c)} state={from} aria-label={`Look at ${c.name}`}>Look</Link>;
  return <button type="button" className={cls} disabled={adding.busy} aria-label={`${adding.label(c)}: ${c.name}`} onClick={() => adding.add(c)}>{adding.label(c)}</button>;
}

const to = (c) => c.to || communityPath(c.id);
const byline = (c) => (c.mine ? 'Shared by you' : c.by);

function Card({ c, adding }) {
  const from = useFrom();
  return (
    <li className="comm-card">
      <Link to={to(c)} state={from} className="comm-art" tabIndex={-1} aria-hidden="true"><CommunityArt c={c} /></Link>
      <div className="comm-body">
        <Link to={to(c)} state={from} className="comm-name">{c.name}</Link>
        {c.note && <p className="comm-note">{c.note}</p>}
        {c.status !== 'ready' && lacks(c) && <p className="comm-dim">{lacks(c)}</p>}
        <div className="comm-foot">
          <span className="comm-dim">{byline(c)}{byline(c) && c.seconds > 0 && <br />}{c.seconds > 0 && lengthOf(c.seconds)}{c.stars > 0 && <><br />{starsOf(c.stars)}</>}</span>
          <Do c={c} adding={adding} />
        </div>
      </div>
    </li>
  );
}

// A teaser is a poster and a minute of film, so it gets no card. One that is here needs no button.
function Teaser({ c, adding }) {
  const from = useFrom();
  return (
    <li className="comm-teaser">
      <Link to={to(c)} state={from}>
        <CommunityArt c={c} />
        <span className="comm-name">{c.name}</span>
        <span className="comm-dim">{[lengthOf(c.seconds), !c.mine && c.by].filter(Boolean).join(', ')}</span>
      </Link>
      {!c.here && <Do c={c} adding={adding} />}
    </li>
  );
}

// "github.com/name/cut" as [name, cut]; null for anything else.
export const repoOf = (text) => text.trim().match(/^(?:https?:\/\/)?(?:www\.)?github\.com\/([\w.-]+)\/([\w.-]+?)(?:\.git)?\/?$/i)?.slice(1) || null;

// What a cut lacks, unless its own name says that already.
const lacks = (c) => (c.sources.length === 1 && c.sources[0].title === c.name ? '' : c.needs);

export function Community() {
  usePageTitle('Community');
  const q = useApi('/community');
  const repos = useApi('/catalogue', { quiet: true });
  const [find, setFind] = useState('');
  const adding = useAdd();
  const from = useFrom();
  const nav = useNavigate();
  const repo = repoOf(find); // a cut somebody sent: it need not be listed
  const there = repo && `/discover/${enc(`repo:${repo.join('/')}`)}`;
  if (!q.data) return <div className="page comm">{q.error ? <ErrorBox error={q.error} onRetry={q.reload} /> : <Loading />}</div>;
  const all = [...q.data.cuts, ...(repos.data?.cuts || []).map(fromRepo)];
  const shown = all.filter((c) => fits(c, find));
  const ready = shown.filter((c) => c.status === 'ready').sort((a, b) => Boolean(a.here) - Boolean(b.here)); // new ones first
  const cuts = ready.filter((c) => !c.teaser);
  const teasers = ready.filter((c) => c.teaser);
  const lacking = shown.filter((c) => c.status !== 'ready');
  const lackingCuts = lacking.filter((c) => !c.teaser);
  const lackingTeasers = lacking.filter((c) => c.teaser);
  return (
    <div className="page comm">
      <Top name="Community">
        <form className="comm-find" onSubmit={(e) => { e.preventDefault(); if (there) nav(there, { state: from }); }}>
          <Search value={find} onChange={setFind} label="Search, or paste a GitHub address" placeholder="Search, or paste a GitHub address" />
        </form>
        {there && <Link className="btn btn-primary" to={there} state={from}>Open {repo[1]}</Link>}
      </Top>
      {!q.data.up && (
        <p className="comm-note" role="status">
          {q.data.on ? 'The community can’t be reached right now.' : <>Sharing is turned off. <Link to="/settings?section=general">Settings</Link></>}
          {q.data.on && all.length > 0 && ' These are the cuts seen last.'}
        </p>
      )}
      {q.data.up && !all.length && (
        <p className="comm-note">Nobody has shared a cut yet.</p>
      )}
      {find && !repo && !shown.length && all.length > 0 && <p className="comm-note">Nobody has shared a cut like “{find}” yet.</p>}
      {cuts.length > 0 && (
        <section aria-labelledby="comm-cuts">
          <h2 id="comm-cuts">Cuts</h2>
          <ul className="comm-cards">{cuts.map((c) => <Card key={c.id} c={c} adding={adding} />)}</ul>
        </section>
      )}
      {teasers.length > 0 && (
        <section aria-labelledby="comm-teasers">
          <h2 id="comm-teasers">Teasers</h2>
          <ul className="comm-teasers">{teasers.map((c) => <Teaser key={c.id} c={c} adding={adding} />)}</ul>
        </section>
      )}
      {lacking.length > 0 && (
        <section aria-labelledby="comm-lack">
          <h2 id="comm-lack">Films missing</h2>
          {lackingCuts.length > 0 && <ul className="comm-cards">{lackingCuts.map((c) => <Card key={c.id} c={c} adding={adding} />)}</ul>}
          {lackingTeasers.length > 0 && (
            <ul className="comm-rows">
              {lackingTeasers.map((c) => (
                <li key={c.id}>
                  <span><b>{c.name}</b><span className="comm-dim">{['Teaser', lacks(c)].filter(Boolean).join('. ')}</span></span>
                  <Do c={c} adding={adding} />
                </li>
              ))}
            </ul>
          )}
        </section>
      )}
    </div>
  );
}

// -- one of them -----------------------------------------------------------------------------

function CopyLink({ url }) {
  const [done, setDone] = useState(false);
  const copy = async () => {
    try { await navigator.clipboard.writeText(url); setDone(true); setTimeout(() => setDone(false), 1500); } catch { /* not allowed on http: the text can be selected */ }
  };
  return (
    <div className="comm-link">
      <input className="inp" readOnly aria-label="Link to the cut" value={url} onFocus={(e) => e.target.select()} />
      <button type="button" className="btn" onClick={copy}>{done ? 'Copied' : 'Copy link'}</button>
    </div>
  );
}

function TakeDown({ id, act, busy, after }) {
  const go = () => act(async () => { await api(`/community/${enc(id)}`, { method: 'DELETE' }); await after?.(); }, 'It is out of the community. Your own cut stays');
  return <ConfirmButton className="btn btn-ghost" confirmText="Take it down?" disabled={busy} onConfirm={go}>Take it down</ConfirmButton>;
}

export function CommunityCut() {
  const { id } = useParams();
  const nav = useNavigate();
  const q = useApi(`/community/${enc(id)}`);
  const crumb = useCrumbRoot(['Community', '/community']);
  const adding = useAdd();
  const { act, busy } = useAct();
  const c = q.data;
  usePageTitle(c?.name);
  if (!c) {
    return (
      <div className="page comm">
        {!q.error ? <Loading /> : (
          <>
            <Top crumbs={[crumb.root, ['Not found']]} />
            <p className="comm-note" role="alert">{q.error.message}. <Link to="/community">All shared cuts</Link></p>
            <div><button type="button" className="btn" onClick={q.reload}>Try again</button></div>
          </>
        )}
      </div>
    );
  }
  return (
    <div className="page comm">
      <Top crumbs={[crumb.root]} />
      <Hero title={c.name} art={<CommunityArt c={c} />}
        meta={[whatOf(c), lengthOf(c.seconds), c.mine ? 'shared by you' : c.by && `by ${c.by}`].filter(Boolean).join(' · ')}
        buttons={<>
          {c.status === 'ready' || c.here ? <Do c={c} adding={adding} primary /> : enough(c) && (
            <button type="button" className="btn" disabled={adding.busy} onClick={() => adding.add(c)}>Make it with what I have</button>
          )}
          {c.mine && <TakeDown id={c.id} act={act} busy={busy} after={() => nav('/community')} />}
        </>}>
        {c.note && <p style={{ margin: 0 }}>{c.note}</p>}
        {c.needs && !c.here && <p className="state state-missing" style={{ margin: 0 }}>{c.needs}</p>}
        <CopyLink url={c.url} />
      </Hero>
      <section aria-labelledby="comm-needs">
        <h2 id="comm-needs">Made from</h2>
        <ul className="comm-rows">
          {c.sources.map((s) => {
            const name = [s.title, s.edition].filter(Boolean).join(', ');
            const place = s.episodes ? `/series/${enc(s.key)}` : `/movies/${enc(s.key)}`;
            return (
              <li key={`${s.tmdb || s.title}`}>
                <span>{s.key ? <Link to={place}>{name}</Link> : name}{s.optional && <span className="comm-dim">Only for one version of it</span>}</span>
                <span className={`state ${Number(s.have) >= (s.episodes || 1) ? 'state-ready' : 'state-missing'}`}>
                  {s.episodes ? `${s.have} of ${s.episodes} episodes` : s.have ? 'In your library' : 'Not in your library'}
                </span>
              </li>
            );
          })}
        </ul>
      </section>
    </div>
  );
}

// -- sharing one's own -------------------------------------------------------------------------

function Form({ v, send, busy, onCancel }) {
  const [name, setName] = useState(v.name);
  const [note, setNote] = useState(v.note);
  const [by, setBy] = useState(v.by);
  const [teaser, setTeaser] = useState(Boolean(v.teaser));
  const submit = (e) => { e.preventDefault(); send({ name, note, by, ...(v.kind === 'timeline' && { teaser }) }); };
  return (
    <form className="comm-form" onSubmit={submit}>
      <label>Name of the cut<input className="inp" value={name} maxLength={80} required onChange={(e) => setName(e.target.value)} /></label>
      <label>What makes it good<textarea className="inp" rows={3} value={note} maxLength={300} onChange={(e) => setNote(e.target.value)} /></label>
      <label>Shared by<input className="inp" value={by} maxLength={40} placeholder="Your name or a nickname" autoComplete="nickname" onChange={(e) => setBy(e.target.value)} /></label>
      {v.kind === 'timeline' && <label className="comm-tick"><input type="checkbox" checked={teaser} onChange={(e) => setTeaser(e.target.checked)} />It’s a teaser</label>}
      <div className="row">
        <button type="submit" className="btn btn-primary" disabled={busy || !name.trim()}>{v.shared ? 'Share the changes' : 'Share with the community'}</button>
        {onCancel}
      </div>
    </form>
  );
}

function Gets({ v }) {
  const [all, setAll] = useState(false);
  const rows = all ? v.rows : v.rows.slice(0, ROWS);
  return (
    <div className="comm-gets">
      <section className="box">
        <h2>What people get</h2>
        <ul>{rows.map((r, i) => <li key={i}><span>{r.title}</span><span>{placeOf(r, fmtTime)}</span></li>)}</ul>
        {v.rows.length > ROWS && <button type="button" className="btn btn-sm" onClick={() => setAll((x) => !x)}>{all ? 'Show fewer' : `Show all ${v.rows.length}`}</button>}
        <p className="comm-dim">Only times, and fingerprints so it fits other releases.</p>
      </section>
      <section className="box">
        <h2>What stays with you</h2>
        <p className="comm-dim">The {v.episodes ? 'episodes' : 'films'}, the cover, your file names and your Plex account.</p>
      </section>
    </div>
  );
}

function Shared({ v, act, busy, onChange, reload }) {
  const { shared } = v;
  return (
    <div className="comm-one">
      <div className="comm-cover">{v.cover && <img src={v.cover} alt="" onError={(e) => { e.currentTarget.hidden = true; }} />}</div>
      <div className="comm-side">
        <h2>{v.name} {shared.live ? 'is shared' : 'was sent'}</h2>
        <p>{shared.live ? `Anyone with the same ${v.episodes ? 'show' : 'films'} now sees it in Community. The cut is ${sizeOf(shared.size)}.`
          : 'It shows up in Community once somebody has looked at it.'}</p>
        {shared.live && <CopyLink url={shared.url} />}
        {shared.changed && <p className="state state-used">You changed your cut after sharing it</p>}
        <div className="row wrap">
          {shared.live && <Link className="btn btn-primary" to={communityPath(shared.id)}>See it in Community</Link>}
          <button type="button" className="btn" onClick={onChange}>{shared.changed ? 'Share the changes' : 'Change it'}</button>
          <TakeDown id={shared.id} act={act} busy={busy} after={reload} />
        </div>
      </div>
    </div>
  );
}

export function SharePage({ kind }) {
  const { id } = useParams();
  const at = `/community/mine/${kind}/${enc(id)}`;
  const q = useApi(at);
  const cuts = useApi('/cuts', { quiet: true });
  const { act, msg, busy, clear } = useAct({ inline: true });
  const [changing, setChanging] = useState(false);
  const mine = { kind, id };
  const crumb = useCrumbRoot(['My cuts', '/my-cuts']);
  const v = q.data;
  const active = ACTIVE.includes(v?.job?.status);
  usePoll(q.reload, 1000, active);
  usePageTitle(v && `Share ${v.title}`);
  if (!v) return <div className="page comm">{q.error ? <><Top crumbs={[crumb.root, ['Not found']]} /><ErrorBox error={q.error} onRetry={q.reload} /></> : <Loading />}</div>;

  const row = cuts.data?.cuts.find((c) => c.kind === kind && c.id === id);
  const cover = kind === 'timeline' ? `/api/timelines/${enc(id)}/poster` : row && `/api/virtual/${enc(id)}/cover?v=${row.cover_v}`;
  const send = (body) => act(async () => { await api(at, { method: 'POST', body }); setChanging(false); await q.reload(); });
  const own = cutTo(mine);
  const root = crumb.root[1] === own ? ['My cuts', '/my-cuts'] : crumb.root;
  const cancel = changing ? <button type="button" className="btn btn-ghost" onClick={() => setChanging(false)}>Cancel</button> : <Link className="btn btn-ghost" to={own}>Cancel</Link>;
  let body;
  if (active) {
    body = (
      <div className="comm-wait" role="status">
        <h2>Sharing {v.name}</h2>
        <Progress value={v.job.progress} />
        <p className="comm-dim">{v.job.message || 'Waiting for its turn'}</p>
      </div>
    );
  } else if (v.shared && !changing) {
    body = <Shared v={{ ...v, cover }} act={act} busy={busy} onChange={() => setChanging(true)} reload={q.reload} />;
  } else if (v.wrong || !v.up) {
    body = (
      <>
        <p className="comm-note">{v.wrong || (v.on ? 'The community can’t be reached right now. Try again later.' : 'Sharing is turned off in Settings.')}</p>
        <div><Link className="btn" to={own}>Back to {v.title}</Link></div>
      </>
    );
  } else {
    body = (
      <>
        {v.job?.status === 'failed' && !msg && <Notice msg={{ ok: false, text: v.job.message }} />}
        <div className="comm-two">
          <Form v={v} send={send} busy={busy} onCancel={cancel} />
          <Gets v={v} />
        </div>
      </>
    );
  }
  return (
    <div className="page comm">
      <Top crumbs={[root, [v.title, own], ['Share']]} />
      <Notice msg={msg} onClose={clear} />
      {body}
    </div>
  );
}
