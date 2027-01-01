// The page of a cut that came from GitHub (/discover/repo:owner/name before it is added,
// /cuts/:id after): what you get, a player to watch it before it is made, and one button that
// makes the movie. It names no scene, so nothing is given away. The cut's own page, for changing it, is /cuts/:id/change.
import { useCallback, useEffect, useRef, useState } from 'react';
import { Link, useParams, useSearchParams } from 'react-router';
import { api, openInPlex } from '../lib/api.js';
import { rise, watching } from '../lib/crowd.js';
import { useAct, useCrumbRoot, usePageTitle, usePoll } from '../lib/hooks.js';
import { GOING, longTime, secondsLeft } from '../lib/jobs.js';
import { bandPath, jobsOf, offerPage, stageOf, stepOf } from '../lib/making.js';
import { useApi } from '../lib/store.js';
import { fmtTime } from '../lib/time.js';
import { plexStep } from '../lib/virtual.js';
import { filmsInWords, needed, sentence } from '../lib/words.js';
import { ArtPoster, Poster, SRC_COLOURS, enc } from '../components/kit.jsx';
import { CutPreview } from '../components/CutPreview.jsx';
import { Top } from '../components/Top.jsx';
import { ErrorBox, Loading } from '../components/ui.jsx';
import { ChoosePoster, CutDetail, CutPoster, PosterTools, useAiPoster, weakCount } from './CutDetail.jsx';
import { SuggestionPage } from './Suggestion.jsx';
import { Extras } from './MakeExtras.jsx';
import { Collection, CollectionTop } from './MakeCollection.jsx';
import { useUpdates } from '../lib/updates.js';
import './Make.css';

const RETRY = 20000; // ms between tries while GitHub doesn't answer
const firstSeen = new Map(); // job id -> the first progress seen, kept while pages change

function Check({ on, set, children }) {
  return <label className="make-check"><input type="checkbox" checked={on} onChange={(e) => set(e.target.checked)} />{children}</label>;
}

// A cut is made from films, or from the episodes of a show.
const kindOf = (view) => (view?.show ? 'episode' : 'film');

// Films as the cut comes to them. Episodes by their number: there can be many.
const inOrder = (view) => (view.show ? [...view.films].sort((a, b) => a.src.localeCompare(b.src)) : view.films);

function Film({ film, i, runtime, made, episode }) {
  const colour = SRC_COLOURS[i % SRC_COLOURS.length];
  const here = film.have ? (film.unsure ? `Yours may not be the ${film.edition} one: its name doesn’t say` : [film.edition, 'in your library'].filter(Boolean).join(', '))
    : film.optional ? 'Not in your library, and it works without' : `Not in your library yet${film.edition ? `. It has to be the ${film.edition} one` : ''}`;
  return (
    <li className="make-film">
      <div className="make-film-name">
        {!episode && <span className={`make-film-art${film.have ? '' : ' is-gone'}`}><ArtPoster keys={film.art ? [film.art] : []} fallback={<Poster title={film.title} />} /></span>}
        <div>
          <b>{film.title}</b>
          {!episode && <span className={film.have && !film.unsure ? '' : 'is-look'}>{here.charAt(0).toUpperCase() + here.slice(1)}</span>}
        </div>
      </div>
      <div className="make-film-takes">
        <svg aria-hidden="true" viewBox="0 0 1000 10" preserveAspectRatio="none" fill={colour}>
          <path opacity=".32" d={bandPath(film, runtime)} />
          {film.have && <path d={bandPath(film, runtime, made)} />}
        </svg>
        {episode && !film.have ? <span className="is-look">{film.optional ? 'Not in your library, optional' : 'Not in your library'}</span> : <span><b>{longTime(film.kept)}</b> of {longTime(film.length)}</span>}
      </div>
    </li>
  );
}

// Ready: the button, how long it takes, and the two things worth asking. `fast`: the smaller
// version in 1080p, when the best one doesn't fit on the disk. `sound`: the languages to choose
// from, when every file has more than one.
function Ready({ view, card: own, sound, plex, making, make, again, fast = false }) {
  const film = plex && view.parts === 1 && !view.waits; // a cut in several parts is a show to Plex
  const [toPlex, setToPlex] = useState(!view.collection_entry);
  const [card, setCard] = useState(true);
  const [spoken, setSpoken] = useState(sound?.now);
  const time = own && card ? own : view.seconds;
  return (
    <>
      <div className="make-go">
        <button type="button" className="cta grow" disabled={making} onClick={() => make({ toPlex: film && toPlex, card: Boolean(own) && card, language: spoken === sound?.now ? undefined : spoken, quality: fast ? 'fast' : undefined, seconds: time })}>{making ? 'Starting' : fast ? 'Make it in 1080p' : again ? 'Try again' : `Make this ${view.type || 'movie'}`}</button>
        {time != null && <p>About {longTime(time)}, then it’s in {film && toPlex ? 'Plex' : 'your FansCut folder'}.</p>}
      </div>
      {plex && view.waits && <Later view={view} />}
      {(film || own || sound) && (
        <div className="make-checks">
          {sound && (
            <label className="make-sound">Sound
              <select value={spoken} onChange={(e) => setSpoken(e.target.value)}>{sound.languages.map((l) => <option key={l.code} value={l.code}>{l.name}</option>)}</select>
            </label>
          )}
          {film && <Check on={toPlex} set={setToPlex}>Put it in Plex{view.collection_entry && ' as a movie'}</Check>}
          {own && <Check on={card} set={setCard}>Use my graphics card</Check>}
        </div>
      )}
    </>
  );
}

// It came with a cut that isn't in Plex, and in Plex it goes under that one.
const Later = ({ view }) => <p className="make-p">In Plex it goes under {view.extra_of.title}, as soon as {view.extra_of.title} is there.</p>;

// It would fill the disk: said before the button is pressed.
function NoRoom({ view, card, sound, plex, making, make, look }) {
  const { act, busy } = useAct();
  const { why, fast } = view.no_room;
  const again = <button type="button" className={fast ? 'txt' : 'cta grow'} disabled={busy} onClick={() => act(look)}>{busy ? 'Looking' : 'Look again'}</button>;
  return (
    <>
      <p className="make-big">There isn’t enough free space.</p>
      <p className="make-p">{why} {fast ? 'In 1080p it’s smaller, and that fits.' : 'Free some up, then look again.'}</p>
      {fast ? (
        <>
          <Ready view={{ ...view, seconds: fast.seconds }} card={card && fast.card} sound={sound} plex={plex} making={making} make={make} fast />
          <p className="make-p">Freed some up? {again}</p>
        </>
      ) : again}
    </>
  );
}

// `seconds`: how long all of it takes.
function Making({ view, seconds, jobs, others, stop }) {
  const { now, render } = jobs;
  const p = now.kind === 'timeline_render' ? Math.min(1, now.progress || 0) : 0;
  const [stopping, setStopping] = useState(false);
  const [clock, setClock] = useState(() => Date.now());
  useEffect(() => { const t = setInterval(() => setClock(Date.now()), 5000); return () => clearInterval(t); }, []);
  const seen = render && now === render ? firstSeen.get(render.id) : null;
  useEffect(() => { if (render && now === render && !firstSeen.has(render.id)) firstSeen.set(render.id, { t: Date.now(), p }); }, [render, now, p]);
  const left = secondsLeft(seen, clock, p, seconds);
  if (stopping) { // reading through a whole film can't be broken off halfway
    return (
      <>
        <p className="make-big">Stopping</p>
        <p className="make-p">This can take a few minutes.</p>
      </>
    );
  }
  return (
    <>
      <div role="progressbar" aria-label={`Making ${view.title}`} aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(p * 100)}>
        <p className="make-big">{left == null ? 'Making it now' : `About ${longTime(left)} left`}</p>
      </div>
      <p className="make-p">{stageOf(now, others, kindOf(view))} You can close this page, FansCut keeps going.</p>
      <button type="button" className="cta s line" onClick={async () => { setStopping(true); if (!await stop()) setStopping(false); }}>Stop</button>
    </>
  );
}

function Done({ tid, plex, view, job }) {
  const q = useApi(`/cuts/${enc(tid)}/in-plex`, { quiet: true });
  const weak = weakCount(useApi(`/timelines/${enc(tid)}/sync`, { quiet: true }).data);
  const { act, busy } = useAct();
  const s = q.data;
  const step = plex ? plexStep(s) : '';
  const { reload } = q;
  useEffect(() => { reload(); }, [reload, job]); // it was asked before there was a movie
  usePoll(reload, 2000, step === 'adding');
  const add = () => act(async () => { await api(`/cuts/${enc(tid)}/plex`, { method: 'POST' }); await reload(); });
  const film = view.parts === 1 && !s?.waits;
  return (
    <>
      <p className="make-big">{step === 'added' ? 'It’s in Plex.' : step === 'adding' ? 'Putting it in Plex.' : 'It’s made.'}</p>
      {step === 'failed' && <p className="make-p is-look" role="alert">It isn’t in Plex yet: {s.job.message}</p>}
      {step !== 'added' && s?.folder && <p className="make-p make-path">It’s in {s.folder}</p>}
      {plex && s?.waits && view.extra_of && <Later view={view} />}
      <div className="make-acts">
        {step === 'added' && <button type="button" className="cta grow" onClick={() => act(() => openInPlex(`/cuts/${enc(tid)}/plex`))}>Watch in Plex</button>}
        {film && ['new', 'old', 'failed'].includes(step) && s.built > 0 && <button type="button" className="cta grow" disabled={busy} onClick={add}>{step === 'old' ? 'Update it in Plex' : 'Put it in Plex'}{view.collection_entry && ' as a movie'}</button>}
        <Link className="cta line grow" to="/">See my cuts</Link>
      </div>
      {weak > 0 && <p className="make-p">{weak === 1 ? 'One place' : `${weak} places`} where two scenes meet may be a little off. <Link to={`/cuts/${enc(tid)}/build`}>Look at {weak === 1 ? 'it' : 'them'}</Link></p>}
      <p className="make-p">Something off? <Link to={`/cuts/${enc(tid)}/change`}>Change the cut</Link> and make it again.</p>
    </>
  );
}

// The movie is there, but its cut isn't in My cuts: made on another FansCut, or before a reset.
function Have({ view, plex, making, make }) {
  return (
    <>
      <p className="make-big">You have this movie already.</p>
      <p className="make-p make-path">It’s in {view.made}</p>
      <div className="make-acts">
        <button type="button" className="cta grow" disabled={making} onClick={() => make({ toPlex: !view.collection_entry && plex && view.parts === 1, card: false })}>{making ? 'Adding' : 'Add it to My cuts'}</button>
      </div>
    </>
  );
}

function Missing({ view }) {
  const { act, busy } = useAct();
  const need = view.films.filter((f) => !f.optional);
  const gone = need.filter((f) => !f.have);
  const again = () => act(() => api('/library/refresh', { method: 'POST' }));
  const editions = [...new Set(gone.map((f) => f.edition).filter(Boolean))];
  const what = kindOf(view);
  return (
    <>
      <p className="make-big">{gone.length === need.length ? `It needs ${filmsInWords(need.length, what).toLowerCase()}.` : `${filmsInWords(gone.length, what)} to go.`}</p>
      <p className="make-p">{view.title} needs {needed(view)}{editions.length === 1 ? `, the ${editions[0]} ${gone.length === 1 ? 'one' : 'ones'}` : ''}. Add {gone.length === 1 ? 'it' : 'them'} to your library, then look again.</p>
      <button type="button" className="cta grow" disabled={busy} onClick={again}>{busy ? 'Looking' : 'Look again'}</button>
    </>
  );
}

// GitHub doesn't answer: asked again by itself as long as this page is open.
function Busy({ title, wanted, again }) {
  const ask = useRef(again);
  useEffect(() => { ask.current = again; });
  useEffect(() => { const t = setInterval(() => ask.current(), RETRY); return () => clearInterval(t); }, []);
  return (
    <>
      <p className="make-big">GitHub isn’t answering.</p>
      <p className="make-p">{title}’s list of times comes from there. FansCut tries again every 20 seconds{wanted ? ' and starts as soon as it has it' : ''}.</p>
      <button type="button" className="cta grow" onClick={() => again()}>Try now</button>
    </>
  );
}

// A new commit in a collection may have changed only a different film.
function Newer({ tid, title, entry }) {
  const [newer, updated] = useUpdates();
  const { act, busy } = useAct();
  if (!newer.some((u) => u.id === tid)) return null;
  const get = () => act(async () => {
    const result = await api(`/cuts/${enc(tid)}/update`, { method: 'POST' });
    updated(tid);
    return result;
  }, (result) => {
    if (!entry) return `You have the newest ${title} now. Make it again to see it.`;
    if (result.changed === false) return 'This film hasn’t changed. No rebuild needed.';
    return result.rebuild?.length ? 'This film changed. FansCut has queued a rebuild.' : 'This film changed. Make it again to see the new edit.';
  });
  return (
    <p className="make-p make-newer">
      {entry ? 'This collection has an update.' : `${title} has changed since you added it.`}{' '}
      <button type="button" className="txt" disabled={busy} onClick={get}>{entry ? 'Check this film' : 'Get the new version'}</button>
    </p>
  );
}

// Its poster. One that isn't in My cuts yet has only the one its maker gave it, and nothing to change.
function Art({ tid, src, title, view }) {
  const ai = useAiPoster(tid);
  const [failed, setFailed] = useState('');
  const [choosing, setChoosing] = useState(false);
  if (tid) {
    return (
      <div className="make-art">
        <CutPoster id={tid} ai={ai} title={title} />
        <PosterTools id={tid} ai={ai} onChoose={() => setChoosing(true)} />
        {choosing && <ChoosePoster id={tid} ai={ai} onClose={() => setChoosing(false)} />}
      </div>
    );
  }
  return (
    <div className="make-art">
      {src && failed !== src ? <img className="cutp-poster" src={src} alt={`${title} poster`} width="600" height="900" fetchPriority="high" onError={() => setFailed(src)} />
        : <ArtPoster keys={[view?.show?.art, ...(view?.films || []).map((f) => f.art)].filter(Boolean)} layout="split" fallback={<Poster title={title} />} />}
    </div>
  );
}

// What you get, in plain facts.
function Facts({ view }) {
  const whole = view.films.reduce((t, f) => t + f.length, 0);
  const n = view.films.length;
  const gone = view.films.filter((f) => !f.have).length;
  const short = view.type && view.type !== 'movie';
  return (
    <dl className="make-facts">
      <div><dt>Length</dt><dd>{short ? fmtTime(view.runtime) : `${longTime(view.runtime)}, out of ${longTime(whole)}`}</dd></div>
      <div><dt>Made from</dt><dd>{n === 1 ? view.films[0].title : `${filmsInWords(n, kindOf(view))}${view.show ? ` of ${view.show.title}` : ''}`}{gone ? `, ${gone === n ? 'not' : `${gone} not`} in your library yet` : ', in your library'}</dd></div>
      {view.repo && <div><dt>Made by</dt><dd>{view.by && `${view.by}. `}<a href={view.repo} target="_blank" rel="noreferrer">See every scene on GitHub</a></dd></div>}
    </dl>
  );
}

// `url`: a cut in a GitHub repo, or with `extra` another one there; `tid`: one that is in My cuts.
// One of the two.
export function Make({ url, extra, tid: given }) {
  const [added, setAdded] = useState(null); // {id} once this page added it
  const look = useApi(given ? null : `/cuts/look?url=${enc(url)}${extra ? `&extra=${enc(extra)}` : ''}`);
  const collection = look.data?.collection;
  const entry = look.data?.collection_entry;
  const tid = given || added || (!collection && look.data?.installed) || null;
  const own = useApi(tid ? `/cuts/${enc(tid)}/films` : null);
  const cat = useApi('/catalogue', { quiet: true });
  const settings = useApi('/settings', { quiet: true });
  const jobsQ = useApi('/jobs', { quiet: true });
  const crumb = useCrumbRoot(given ? ['My cuts', '/'] : ['Community', '/community']);
  const { act } = useAct();
  const [asked, setAsked] = useState(null); // what was asked for: {toPlex, card, language, quality, seconds}
  const [state, setState] = useState({ busy: false, away: false, error: '' });
  const view = own.data || look.data;
  const of = extra ? look.data?.extra_of : view?.extra_of; // the cut it came with
  const listedAs = !extra && !of && !view?.collection_entry && (cat.data?.cuts || []).find((c) => c.repo === (view?.repo || url) || (tid && c.installed === tid));
  const title = collection?.title || view?.title || listedAs?.name || '';
  usePageTitle(title);
  useEffect(() => watching(tid), [tid]);

  const jobs = jobsOf(jobsQ.data?.jobs || [], tid);
  const { reload: reloadJobs } = jobsQ;
  usePoll(reloadJobs, 2000, Boolean(jobs.now));
  const others = (jobsQ.data?.jobs || []).some((j) => j.status === 'running' && j.payload?.timeline_id !== tid);

  const make = useCallback(async (how) => {
    setAsked(how);
    setState({ busy: true, away: false, error: '' });
    try {
      const wants = { ...(how.card && { ffmpeg: { nvenc: true } }), ...(how.language && { render: { language: how.language } }) };
      if (Object.keys(wants).length) await api('/settings', { method: 'PUT', body: wants });
      const r = await api('/cuts/make', { method: 'POST', body: { ...(tid ? { id: tid } : { url, extra }), to_plex: how.toPlex, quality: how.quality } });
      setAdded(r.id);
      await reloadJobs();
      setState({ busy: false, away: false, error: '' });
      if (!r.made) rise({ mood: 'sit' });
    } catch (e) {
      setState({ busy: false, away: e.status === 502, error: e.status === 502 ? '' : e.message });
    }
  }, [tid, url, extra, reloadJobs]);
  const stop = () => act(async () => {
    // the build first, or it would start once the lining up is gone
    for (const j of [jobs.render, jobs.sync]) if (j && GOING.includes(j.status)) await api(`/jobs/${enc(j.id)}/cancel`, { method: 'POST' });
    await reloadJobs();
    return true;
  });

  if (collection) return <Collection collection={collection} crumb={crumb} />;
  const failed = tid ? own.error : look.error;
  // Community opens the repo first in case it offers a collection. An installed
  // cut is still usable from disk when the repository is unreachable.
  const local = !view && failed && listedAs?.installed;
  const crumbs = entry ? <CollectionTop entry={entry} extra={extra} crumb={crumb} /> : (
    <Top crumbs={[crumb.root]}>{local && <Link className="btn" to={`/cuts/${enc(local)}`} state={crumb.state}>Open in My cuts</Link>}</Top>
  );
  if (!view && failed?.status === 404) {
    return (
      <div className="page make-none">
        {crumbs}
        <h1 className="big-h1">There’s no cut at that address.</h1>
        <p>If its repo is private, FansCut needs a <Link to="/settings?section=access">GitHub token</Link>.</p>
        <Link className="cta s" to="/community">Back to Community</Link>
      </div>
    );
  }
  const away = state.away || (!view && failed?.status === 502);
  const looking = !view && !away && !failed && Boolean(title); // the community's list has its name and poster already
  if (!view && !away && !looking) return <div className="page">{local && crumbs}{failed ? <ErrorBox error={failed} onRetry={tid ? own.reload : look.reload} /> : <Loading />}</div>;

  const step = away ? 'away' : looking ? 'look' : stepOf(view, jobs);
  const made = step === 'making' ? (jobs.now.kind === 'timeline_render' ? jobs.now.progress || 0 : 0) : 1;
  const plex = Boolean(settings.data?.library?.plex?.url);
  const card = settings.data?.env_locked?.includes('ffmpeg.nvenc') ? null : view?.card; // it can't be turned on from here
  const sound = settings.data?.env_locked?.includes('render.language') ? null : view?.sound;
  const tagline = of && view?.type !== 'movie' ? '' : view?.tagline || listedAs?.tagline || ''; // one with a number in it says how long it is
  const poster = view?.poster || entry?.poster || listedAs?.poster;
  const failure = [jobs.render, jobs.sync].find((j) => j?.status === 'failed')?.message;

  return (
    <div className="page make">
      {crumbs}
      <div className="make-top">
        {view ? <CutPreview id={tid} url={url} extra={extra} films={view.films} what={kindOf(view)} again={`${view.made || ''}${view.updated || ''}${jobs.render?.status === 'done' ? jobs.render.id : ''}`} />
          : <div className="make-watch"><div className="cut2-stage" /></div>}
        <div className="make-main">
          <div className="make-head">
            <Art tid={tid} src={poster} title={title || 'This cut'} view={view} />
            <div>
              <h1>{title || 'This cut'}</h1>
              {(tagline || of) && <p className="make-tag">{sentence(tagline)}{of && <>It comes with {of.id || view.repo ? <Link to={of.id ? `/cuts/${enc(of.id)}` : offerPage(view.repo)}>{of.title}</Link> : of.title}.</>}</p>}
            </div>
          </div>
          {view && <Facts view={view} />}
          <div className="make-now" aria-live="polite">
            {step === 'away' && <Busy title={title || 'This cut'} wanted={Boolean(asked)} again={() => (asked ? make(asked) : look.reload())} />}
            {step === 'look' && <p className="make-p" role="status">Looking in your library.</p>}
            {step === 'ready' && <p className="make-p">FansCut takes these scenes out of your {kindOf(view)}s and puts them into one new video. Your files stay as they are.</p>}
            {['ready', 'failed'].includes(step) && view.no_room && <NoRoom view={view} card={card} sound={sound} plex={plex} making={state.busy} make={make} look={tid ? own.reload : look.reload} />}
            {step === 'ready' && !view.no_room && <Ready view={view} card={card} sound={sound} plex={plex} making={state.busy} make={make} />}
            {step === 'making' && <Making view={view} seconds={asked?.seconds ?? own.data?.seconds} jobs={jobs} others={others} stop={stop} />}
            {step === 'done' && (tid ? <Done tid={tid} plex={plex} view={view} job={jobs.render?.id} /> : <Have view={view} plex={plex} making={state.busy} make={make} />)}
            {step === 'missing' && <Missing view={view} />}
            {step === 'failed' && !view.no_room && (
              <>
                <p className="make-big">It stopped.</p>
                <p className="make-p" role="alert">{sentence(failure || 'Something went wrong')} <Link to="/logs?level=ERROR">See the log</Link></p>
                <Ready view={view} card={card} sound={sound} plex={plex} making={state.busy} make={make} again />
              </>
            )}
            {state.error && <p className="make-p is-look" role="alert">{sentence(state.error)}</p>}
            {view && tid && step !== 'making' && <Newer tid={tid} title={title} entry={view.collection_entry} />}
          </div>
        </div>
      </div>
      <div className="make-more">
        {view && (
          <section aria-labelledby="make-from">
            <h2 id="make-from">What it takes from each {kindOf(view)}</h2>
            <ul className={view.show ? 'is-episodes' : 'make-films'}>{inOrder(view).map((f, i) => <Film key={f.src} film={f} i={i} runtime={view.runtime} made={made} episode={Boolean(view.show)} />)}</ul>
          </section>
        )}
        {view?.extras > 0 && view.repo && <Extras url={view.repo} title={title} jobs={jobsQ.data?.jobs || []} onChange={reloadJobs} />}
      </div>
    </div>
  );
}

// /discover/:id. A cut in a repo has the page above; everything else keeps its own.
export function OfferPage() {
  const { id } = useParams();
  const extra = useSearchParams()[0].get('extra') || undefined; // another cut in the same repo
  return id.startsWith('repo:') ? <Make key={`${id} ${extra}`} url={`https://github.com/${id.slice(5)}`} extra={extra} /> : <SuggestionPage />;
}

// /cuts/:id. A cut from a repo has the page above, unless a link asks for one of its scenes or
// its posters; your own open where you change them.
export function CutPage() {
  const { id } = useParams();
  const [params] = useSearchParams();
  const inside = params.has('scene') || params.has('poster');
  const { data, error } = useApi(inside ? null : `/cuts/${enc(id)}/films`);
  if (inside || error || (data && !data.repo)) return <CutDetail />;
  if (!data) return <div className="page"><Loading /></div>;
  return <Make key={id} tid={id} />;
}
