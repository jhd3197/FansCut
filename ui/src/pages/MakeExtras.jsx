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
import { enc } from '../components/kit.jsx';

const KIND = { trailer: 'Trailer', song: 'Song', movie: 'Movie' };

function Extra({ extra, url, jobs, reload }) {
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
      <div>
        <b>{extra.installed ? <Link to={`/cuts/${enc(extra.installed)}`}>{extra.title}</Link> : extra.title}</b>
        <span>{KIND[extra.type]}, {fmtTime(extra.runtime)}{extra.tagline && `. ${sentence(extra.tagline)}`}</span>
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
  return (
    <section className="make-from" aria-labelledby="make-extras">
      <div className="make-from-head"><h2 id="make-extras">More from {title}</h2></div>
      <ul>{extras.map((e) => <Extra key={e.file} extra={e} url={url} jobs={jobs} reload={again} />)}</ul>
    </section>
  );
}
