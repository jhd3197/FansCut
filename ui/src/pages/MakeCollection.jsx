// One repo, one catalogue request. The normal preview and Make page fetch just the
// chosen cut. Keep the filters in the address for Back, bookmarks and shared links.
import { useState } from 'react';
import { Link, useSearchParams } from 'react-router';
import { Poster, Search } from '../components/kit.jsx';
import { Top } from '../components/Top.jsx';
import { fmtTime } from '../lib/time.js';
import './MakeCollection.css';

function useChoices(state) {
  const [params, setParams] = useSearchParams();
  const query = (changes) => {
    const next = new URLSearchParams(params);
    for (const [key, value] of Object.entries(changes)) {
      if (value == null || value === '') next.delete(key);
      else next.set(key, value);
    }
    return next;
  };
  const set = (changes) => setParams(query(changes), { replace: true, state });
  const to = (changes) => ({ search: query(changes).toString() });
  return { params, set, to };
}

function Cover({ src, title }) {
  const [failed, setFailed] = useState('');
  return src && src !== failed
    ? <span className="pst"><img src={src} alt="" loading="lazy" decoding="async" referrerPolicy="no-referrer" onError={() => setFailed(src)} /></span>
    : <Poster title={title} />;
}

function Edition({ songs, change }) {
  return (
    <div className="mc-edition" role="radiogroup" aria-label="Edition">
      {[[false, 'Standard'], [true, 'With songs']].map(([on, label]) => (
        <label key={label}>
          <input className="sr-only" type="radio" name="edition" checked={on === songs} onChange={() => change(on)} />
          <span>{label}</span>
        </label>
      ))}
    </div>
  );
}

// This stays on the repo route even when the selected version is already in My cuts.
export function CollectionTop({ entry, extra, crumb }) {
  const { to, set } = useChoices(crumb.state);
  const songs = Boolean(entry.songs && extra === entry.songs);
  const change = (on) => set({ extra: on ? entry.songs : entry.recipe, songs: Number(on) });
  return (
    <Top crumbs={[crumb.root, [`Back to ${entry.title}`, to({ extra: null }), crumb.state]]}>
      <span className="mc-time">{entry.code} · {fmtTime(songs ? entry.song_seconds : entry.seconds)}</span>
      {entry.songs && <Edition songs={songs} change={change} />}
    </Top>
  );
}

const runtime = (e, songs) => (songs && e.songs ? e.song_seconds : e.seconds);

// A watch order can cross seasons. A missing or zero rank leaves that film out.
function listsOf(episodes, seasons) {
  const lists = [{ key: '', title: 'All films', films: episodes }];
  for (const [key, title] of [['main', 'Main story'], ['full', 'Full journey']]) {
    const films = episodes.filter((e) => e[key] > 0).sort((a, b) => a[key] - b[key]);
    if (films.length) lists.push({ key, title, films });
  }
  for (const season of seasons) {
    lists.push({ key: String(season.number), title: season.title, poster: season.poster, films: episodes.filter((e) => e.season === season.number) });
  }
  return lists;
}

export function Collection({ collection, crumb }) {
  const { params, set, to } = useChoices(crumb.state);
  const { title, seasons, episodes } = collection;
  const lists = listsOf(episodes, seasons);
  const list = lists.find((l) => l.key === params.get('list')) || lists[0];
  // Router transitions can lag behind typing. Keep the controlled input synchronous.
  const [search, setSearch] = useState(params.get('q') || '');
  const find = (q) => { setSearch(q); set({ q }); };
  const order = params.get('order') || '';
  const songs = params.has('songs') ? params.get('songs') === '1' : Boolean(collection.songs_default);
  const hasSongs = episodes.some((e) => e.songs);
  const terms = search.trim().toLowerCase().split(/\s+/);
  const shown = list.films.filter((e) => {
    const text = [e.title, e.code, e.id].join(' ').toLowerCase();
    return terms.every((word) => text.includes(word));
  });
  if (order === 'title') shown.sort((a, b) => a.title.localeCompare(b.title, 'en', { numeric: true }));
  if (order === 'short') shown.sort((a, b) => runtime(a, songs) - runtime(b, songs));
  if (order === 'long') shown.sort((a, b) => runtime(b, songs) - runtime(a, songs));

  return (
    <div className="page mc">
      <Top crumbs={[crumb.root]} />
      <header className="mc-head">
        <Cover src={list.poster || collection.poster} title={list.poster ? list.title : title} />
        <div>
          <h1>{title}</h1>
          <p>Choose a film to check your library and preview the cut.</p>
        </div>
        {hasSongs && (
          <div className="mc-choice">
            <Edition songs={songs} change={(on) => set({ songs: Number(on) })} />
            <p>{songs ? 'Includes an opening and ending song.' : 'Keeps the original edit.'}</p>
          </div>
        )}
      </header>
      <div className="mc-tools">
        <nav className="top-tabs" aria-label="Watch orders and seasons">
          {lists.map((l) => (
            <Link key={l.key} to={to({ list: l.key })} replace state={crumb.state} aria-current={list === l ? 'page' : undefined}>
              {l.title} <span>({l.films.length})</span>
            </Link>
          ))}
        </nav>
        <div className="top-tools">
          <Search label="Search films by title or code" placeholder="Title or code" value={search} onChange={find} />
          <select className="inp" aria-label="Sort films" value={order} onChange={(e) => set({ order: e.target.value })}>
            <option value="">List order</option>
            <option value="title">Title</option>
            <option value="short">Shortest first</option>
            <option value="long">Longest first</option>
          </select>
        </div>
      </div>
      <div className={search ? 'mc-match' : 'sr-only'}>
        <span role="status">{shown.length ? `${shown.length} film${shown.length === 1 ? '' : 's'}` : 'No films found.'}</span>
        {search && <button type="button" className="btn btn-sm" onClick={() => find('')}>Clear search</button>}
      </div>
      <ul className="grid mc-grid">
        {shown.map((e) => {
          const recipe = songs && e.songs ? e.songs : e.recipe;
          const installed = recipe === e.songs ? e.songs_installed : e.installed;
          return (
            <li key={e.id}>
              <Link className="tile" state={crumb.state} to={to({ extra: recipe })}>
                <Cover src={e.poster} title={e.title} />
                <div className="cap">
                  <span className="mc-time">{e.code} · {fmtTime(runtime(e, songs))}</span>
                  <b>{e.title}</b>
                  {hasSongs && songs && !e.songs && <span className="dim">Standard only</span>}
                  {installed && <span className="state state-used">In My cuts</span>}
                </div>
              </Link>
            </li>
          );
        })}
      </ul>
    </div>
  );
}
