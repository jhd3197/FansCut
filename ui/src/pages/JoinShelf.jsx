// The series of this library that can play as one long movie, with one button each. The whole
// list, with the ones that need a copy and what is missing, is on /virtual.
import { Link } from 'react-router';
import { ArtPoster, Poster } from '../components/kit.jsx';
import { Progress } from '../components/ui.jsx';
import { longTime } from '../lib/jobs.js';
import { useApi } from '../lib/store.js';
import { useJoinFilms } from '../lib/useJoinFilms.js';
import { useReadyMade } from '../lib/useReadyMade.js';
import { haveOf, leftOut, notMade, plays, setGroups } from '../lib/virtual.js';
import './Home.css';

// The ready-made ones first, then the series that fit as they are.
export function joinable(ready, sets) {
  return [
    ...notMade(ready).filter((r) => !r.copies).map((r) => ({ id: `r:${r.id}`, name: r.title, art: r.art, what: `${haveOf(r)}, ${longTime(r.duration)}`, note: r.missing?.length ? leftOut(r.missing, 2) : plays(r.of), body: { ready: r.id } })),
    ...setGroups(sets).ready.filter((s) => !s.joined).map((s) => {
      const here = s.films.filter((f) => f.key);
      return { id: `s:${s.id}`, name: s.name, art: here.map((f) => f.art).filter(Boolean), note: '',
        what: [here.length < s.films.length ? `${here.length} of ${s.films.length} films` : `${here.length} films`, s.duration && longTime(s.duration)].filter(Boolean).join(', '),
        body: { title: s.name, movies: here.map((f) => f.key), intermission: s.intermission } };
    }),
  ];
}

export function JoinShelf({ title, most = 6, first }) {
  const { ready, finder } = useReadyMade();
  const { join, busy } = useJoinFilms();
  const plex = Boolean(useApi('/virtual/plex', { quiet: true }).data?.ready);
  const all = joinable(ready, finder.q.data?.sets || []);
  if (!all.length && !finder.active) return null;
  const Head = first ? 'h1' : 'h2';
  return (
    <section className="shelf-joins" aria-labelledby="joins">
      <div className="shelf-joins-head">
        <Head id="joins" className={first ? 'big-h1' : undefined}>{title}</Head>
        <Link to="/virtual">{all.length > most ? `See all ${all.length}` : 'See all'}</Link>
      </div>
      {finder.active && <div className="shelf-joins-look" role="status"><Progress value={finder.job.progress} /><span>Checking which of your films fit together</span></div>}
      <ul>
        {all.slice(0, most).map((x) => (
          <li key={x.id}>
            <div className="shelf-joins-art" aria-hidden="true">
              {(x.art.length ? x.art.slice(0, 4) : ['']).map((k) => <span key={k}><ArtPoster keys={k ? [k] : []} fallback={<Poster title={x.name} />} /></span>)}
            </div>
            <div className="shelf-joins-row">
              <div><h3>{x.name}</h3><p>{x.what}</p>{x.note && <p>{x.note}</p>}</div>
              <button type="button" className="btn" disabled={busy} onClick={() => join(x.body, plex)}
                aria-label={`${plex ? 'Add to Plex' : 'Join'}: ${x.name}`}>{plex ? 'Add to Plex' : 'Join'}</button>
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}
