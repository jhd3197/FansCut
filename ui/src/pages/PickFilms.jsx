// Library, "Join films into one": press the films in the order they should play.
import { useState } from 'react';
import { longTime } from '../lib/jobs.js';
import { useJoinFilms } from '../lib/useJoinFilms.js';
import { useApi } from '../lib/store.js';
import { ArtPoster, PlainPoster } from '../components/kit.jsx';
import './PickFilms.css';

// What to call it: the words the names start with, else the first film's name.
export function joinedName(titles) {
  const [first = '', ...rest] = titles.map((t) => t.split(/\s+/));
  const bare = (word) => (word || '').toLowerCase().replace(/[:,]$/, '');
  let n = 0;
  while (first[n] && rest.every((t) => bare(t[n]) === bare(first[n]))) n += 1;
  const same = first.slice(0, n).join(' ').replace(/[\s:,-]+$/, '');
  return !rest.length || same.length < 4 || /^(the|a|an)$/i.test(same) ? titles[0] || '' : same;
}

export function PickFilms({ movies, onDone }) {
  const [keys, setKeys] = useState([]);
  const { join, busy } = useJoinFilms();
  const plex = Boolean(useApi('/virtual/plex', { quiet: true }).data?.ready);
  const [names, setNames] = useState({}); // a picked film stays picked when the search hides it
  const picked = keys.map((k) => names[k]);
  const flip = (m) => {
    setNames((all) => ({ ...all, [m.key]: m }));
    setKeys((all) => (all.includes(m.key) ? all.filter((k) => k !== m.key) : [...all, m.key]));
  };
  const minutes = picked.every((m) => m.minutes) ? picked.reduce((sum, m) => sum + m.minutes, 0) : 0;
  const what = `Join ${keys.length} films${minutes ? `, ${longTime(minutes * 60)}` : ''}`;
  return (
    <section className="pick" aria-label="Pick films to join">
      <ul className="pick-grid">
        {movies.map((m) => (
          <li key={m.key}>
            <button type="button" aria-pressed={keys.includes(m.key)} onClick={() => flip(m)}>
              <ArtPoster keys={m.art ? [m.art] : []} fallback={<PlainPoster title={m.title} />} />
              {keys.includes(m.key) && <span className="pick-n" aria-hidden="true">{keys.indexOf(m.key) + 1}</span>}
              <span>{m.title}{m.year ? ` (${m.year})` : ''}{m.edition ? `, ${m.edition}` : ''}</span>
            </button>
          </li>
        ))}
      </ul>
      <div className="pick-bar">
        <button type="button" className="cta grow" disabled={busy || keys.length < 2}
          onClick={() => join({ title: joinedName(picked.map((m) => m.title)), movies: keys }, plex)}>{keys.length < 2 ? (keys.length ? 'Pick one more' : 'Pick films in the order they play') : what}</button>
        {keys.length > 0 && <button type="button" className="txt" onClick={() => setKeys([])}>Start again</button>}
        <button type="button" className="txt" onClick={onDone}>Cancel</button>
      </div>
    </section>
  );
}
