// What else a cut's repo has: its trailer, its songs. On the cut's page (Make.jsx), each with a
// button of its own. None of them is added or made before it is pressed.
import { useEffect } from 'react';
import { Link } from 'react-router';
import { api } from '../lib/api.js';
import { useAct } from '../lib/hooks.js';
import { jobsOf, stepOf } from '../lib/making.js';
import { useApi } from '../lib/store.js';
import { fmtTime } from '../lib/time.js';
import { listed, sentence } from '../lib/words.js';
import { Poster, enc } from '../components/kit.jsx';

const KIND = { short: 'Short', song: 'Song', trailer: 'Trailer', movie: 'Movie' };
const MANY = 5; // from here on, each kind gets a heading

function Extra({ extra, kind, url, jobs, reload }) {
  const { act, busy } = useAct();
  const mine = jobsOf(jobs, extra.installed);
  const step = stepOf(extra, mine);
  const gone = extra.films.filter((f) => !f.have && !f.optional).map((f) => f.title);
  const make = () => act(async () => {
    await api('/cuts/make', { method: 'POST', body: { url, extra: extra.file, to_plex: true } });
    await reload();
  });
  const said = {
    making: mine.now?.status === 'queued' && jobs.some((j) => j.status === 'running' && j.payload?.timeline_id !== extra.installed) ? 'Waiting for its turn' : 'Making it now',
    missing: `Needs ${listed(gone)}`,
    failed: `It stopped: ${sentence([mine.render, mine.sync].find((j) => j?.status === 'failed')?.message || 'something went wrong')}`,
  }[step];
  return (
    <li className="make-extra">
      <span className="make-film-art">
        {extra.installed ? <img src={`/api/timelines/${enc(extra.installed)}/poster?w=160`} alt="" width="48" height="72" loading="lazy" onError={(e) => { e.currentTarget.style.visibility = 'hidden'; }} /> : <Poster title={extra.title} />}
      </span>
      <div>
        <b>{extra.installed ? <Link to={`/cuts/${enc(extra.installed)}`}>{extra.title}</Link> : extra.title}</b>
        <span>{kind && `${KIND[extra.type]}, `}{fmtTime(extra.runtime)}{extra.tagline && `. ${sentence(extra.tagline)}`}</span>
        {said && <span role="status" className={step === 'making' ? '' : 'is-look'}>{said}</span>}
      </div>
      {step === 'done' && extra.installed && <Link className="cta s line" to={`/cuts/${enc(extra.installed)}`} aria-label={`Open ${extra.title}`}>Open</Link>}
      {(['ready', 'failed'].includes(step) || (step === 'done' && !extra.installed)) && (
        <button type="button" className="cta s line" disabled={busy} onClick={make} aria-label={`${step === 'done' ? 'Add' : 'Make'} ${extra.title}`}>
          {busy ? 'Starting' : step === 'done' ? 'Add' : step === 'failed' ? 'Try again' : 'Make it'}
        </button>
      )}
    </li>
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
      <h2 id="make-extras">More from {title}</h2>
      {apart ? kinds.map((k) => (
        <div key={k} className="make-kind"><h3>{KIND[k]}s</h3>{list(extras.filter((e) => e.type === k))}</div>
      )) : list(extras)}
    </section>
  );
}
