// What else a cut's repo has: its trailer, its songs. On the cut's page (Make.jsx), each with a
// button of its own, and one for all of them. None is added or made before it is pressed. A long
// movie can take hours and asks the same things as the main one, so it is made from its own page.
import { useEffect, useState } from 'react';
import { Link } from 'react-router';
import { api } from '../lib/api.js';
import { useAct } from '../lib/hooks.js';
import { longTime } from '../lib/jobs.js';
import { jobsOf, offerPage, stepOf } from '../lib/making.js';
import { useApi } from '../lib/store.js';
import { fmtTime } from '../lib/time.js';
import { listed, needed, sentence } from '../lib/words.js';
import { Poster, enc } from '../components/kit.jsx';

const KIND = { short: 'Short', song: 'Song', trailer: 'Trailer', movie: 'Movie' };
const MANY = 5; // from here on, each kind gets a heading

// The one in My cuts, else the one its maker gave it, else a drawn one.
function Cover({ extra }) {
  const [failed, setFailed] = useState('');
  const src = extra.installed ? `/api/timelines/${enc(extra.installed)}/poster?w=160` : extra.poster;
  if (!src || failed === src) return <Poster title={extra.title} />;
  return <img src={src} alt="" width="48" height="72" loading="lazy" onError={() => setFailed(src)} />;
}

function Extra({ extra, kind, url, jobs, reload }) {
  const { act, busy } = useAct();
  const mine = jobsOf(jobs, extra.installed);
  const step = stepOf(extra, mine);
  const movie = extra.type === 'movie';
  const page = extra.installed ? `/cuts/${enc(extra.installed)}` : movie ? offerPage(url, extra.file) : '';
  const make = () => act(async () => {
    await api('/cuts/make', { method: 'POST', body: { url, extra: extra.file, to_plex: true } });
    await reload();
  });
  const said = {
    making: mine.now?.status === 'queued' && jobs.some((j) => j.status === 'running' && j.payload?.timeline_id !== extra.installed) ? 'Waiting for its turn' : 'Making it now',
    missing: step === 'missing' && `Needs ${needed(extra)}`,
    failed: `It stopped: ${sentence([mine.render, mine.sync].find((j) => j?.status === 'failed')?.message || 'something went wrong')}`,
  }[step];
  return (
    <li className="make-extra">
      <span className="make-film-art">
        <Cover extra={extra} />
      </span>
      <div>
        <b>{page ? <Link to={page}>{extra.title}</Link> : extra.title}</b>
        <span>{kind && `${KIND[extra.type]}, `}{movie ? longTime(extra.runtime) : fmtTime(extra.runtime)}{extra.tagline && `. ${sentence(extra.tagline)}`}</span>
        {said && <span role="status" className={step === 'making' ? '' : 'is-look'}>{said}</span>}
      </div>
      {(extra.own_page || (step === 'done' && extra.installed)) && <Link className="cta s line" to={page} aria-label={`Open ${extra.title}`}>Open</Link>}
      {!extra.own_page && (['ready', 'failed'].includes(step) || (step === 'done' && !extra.installed)) && (
        <button type="button" className="cta s line" disabled={busy} onClick={make} aria-label={`${step === 'done' ? 'Add' : 'Make'} ${extra.title}`}>
          {busy ? 'Starting' : step === 'done' ? 'Add' : step === 'failed' ? 'Try again' : 'Make it'}
        </button>
      )}
    </li>
  );
}

// All that are still to be made, with one press. It says so when long movies are left out.
function All({ extras: all, url, jobs, reload }) {
  const { act, busy } = useAct();
  const extras = all.filter((e) => !e.own_page);
  const steps = extras.map((e) => [e, stepOf(e, jobsOf(jobs, e.installed))]);
  const todo = steps.filter(([, s]) => ['ready', 'failed'].includes(s)).map(([e]) => e);
  if (todo.length < 2) return null;
  const which = extras.length < all.length ? `the ${todo.length} short ones` : `${todo.length === extras.length ? 'all' : 'the other'} ${todo.length}`;
  const time = todo.reduce((n, e) => n + (e.seconds ?? NaN), 0);
  const make = () => act(async () => {
    const { failed } = await api('/cuts/extras', { method: 'POST', body: { url, to_plex: true } });
    await reload();
    if (failed.length) throw new Error(`${listed(failed.map((f) => f.title))} didn’t start: ${sentence(failed[0].why)}`);
  });
  return (
    <div className="make-all">
      {time > 0 && <span>About {longTime(time)}</span>}
      <button type="button" className="cta s line" disabled={busy} onClick={make}>{busy ? 'Starting' : `Make ${which}`}</button>
    </div>
  );
}

// `url`: the cut's repo; `jobs`: the newest jobs; `onChange`: asks for them again.
export function Extras({ url, title, jobs, onChange }) {
  const { data, reload } = useApi(`/cuts/extras?url=${enc(url)}`, { quiet: true });
  const extras = data?.extras || [];
  // how far theirs are: when one finishes, the list has to be asked again
  const at = extras.map((e) => jobsOf(jobs, e.installed)).map((j) => j.render?.status || '').join();
  useEffect(() => { reload(); }, [reload, at]);
  if (!extras.length) return null;
  const again = () => Promise.all([reload(), onChange()]);
  const kinds = [...new Set(extras.map((e) => e.type))]; // in the order the cut lists them
  const apart = extras.length >= MANY && kinds.length > 1;
  const list = (some) => <ul>{some.map((e) => <Extra key={e.file} extra={e} kind={!apart} url={url} jobs={jobs} reload={again} />)}</ul>;
  return (
    <section aria-labelledby="make-extras">
      <div className="make-from-head"><h2 id="make-extras">More from {title}</h2><All extras={extras} url={url} jobs={jobs} reload={again} /></div>
      {apart ? kinds.map((k) => (
        <div key={k} className="make-kind"><h3>{KIND[k]}s</h3>{list(extras.filter((e) => e.type === k))}</div>
      )) : list(extras)}
    </section>
  );
}
