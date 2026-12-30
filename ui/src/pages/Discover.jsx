// Ideas (/discover): what FansCut found it can make of this library, in one grid you can filter.
// Cuts other people made are in Community, scene sets under Library.
import { useState } from 'react';
import { Link, useNavigate } from 'react-router';
import { api } from '../lib/api.js';
import { useAct, useDebounced, useFrom, useLoad, usePageTitle, useUrlState } from '../lib/hooks.js';
import { Empty, ErrorBox, SkeletonTiles } from '../components/ui.jsx';
import { ArtPoster, CutTile, Poster, Search, Seg, enc, hm } from '../components/kit.jsx';
import { Top } from '../components/Top.jsx';
import { coverUrl, cutTo, virtualState } from '../lib/virtual.js';
import { discoverShelves } from '../lib/shelves.js';
import { useApi } from '../lib/store.js';
import { sourceSummary } from '../lib/labels.js';
import { Connect, NeedsFFmpeg } from './Start.jsx';
import './Discover.css';

// -- shared with the Collection and Movie pages --------------------------------------------

export const KIND_LABEL = {
  recipe: 'Community cut',
  community: 'Community cut',
  collection_merge: 'Joined films',
  watch_order: 'Watch order',
  canon_cut: 'Canon cut',
  merge: 'Joined films',
  supercut: 'Supercut',
  order: 'Watch order',
  canon: 'Canon cut',
  chronological: 'Chronological',
  character: 'Character cut',
};

function films(s) {
  return s.detail?.movies?.length || 0;
}

// The small caps label in the poster's corner.
export function suggestionTag(s) {
  if (s.kind === 'collection_merge') return `${films(s)} FILMS JOINED`;
  if (s.kind === 'watch_order') return 'PLAYLIST · NO RENDER';
  if (s.kind === 'canon_cut') return 'CANON CUT';
  if (s.kind === 'recipe' || s.kind === 'community') {
    const kind = (s.poster_kind && s.poster_kind !== 'cut') ? s.poster_kind.replace(/_/g, ' ').toUpperCase() : 'COMMUNITY CUT';
    if (s.category && s.category !== 'Community cuts') return `${kind} · ${s.category.toUpperCase()}`;
    return kind;
  }
  return String(s.kind || 'cut').replace(/_/g, ' ').toUpperCase();
}

function yearSpan(years) {
  const ys = (years || []).filter(Boolean);
  if (!ys.length) return null;
  return ys[0] === ys[ys.length - 1] ? String(ys[0]) : `${ys[0]}–${ys[ys.length - 1]}`;
}

export function suggestionMeta(s) {
  const d = s.detail || {};
  switch (s.kind) {
    case 'collection_merge':
      return [`${films(s)} films`, yearSpan(d.years)].filter(Boolean).join(' · ');
    case 'watch_order':
      return `${films(s)} films · Plex playlist`;
    case 'canon_cut':
      return [d.episodes != null && `${d.episodes} episodes`, d.filler_episodes && `${d.filler_episodes} filler skipped`]
        .filter(Boolean).join(' · ');
    case 'community':
    case 'recipe':
      return communitySources(s) || [d.parts && `${d.parts} part${d.parts === 1 ? '' : 's'}`,
        d.segments && `${d.segments} scenes`].filter(Boolean).join(' · ') || null;
    default:
      return [d.parts && `${d.parts} part${d.parts === 1 ? '' : 's'}`, d.segments && `${d.segments} scenes`]
        .filter(Boolean).join(' · ') || null;
  }
}

function missingNames(s, max = 2) {
  const names = [...new Set((s.missing || []).map((m) => m.src).filter((x) => x && x !== '-'))];
  if (!names.length) return '';
  const head = names.slice(0, max).join(', ');
  return names.length > max ? `${head} and ${names.length - max} more` : head;
}

export function suggestionStatus(s) {
  if (s.kind === 'community') return s.status === 'ready' ? 'You have everything for it' : s.needs || 'Not available';
  if (s.status === 'ready') {
    if (s.kind === 'watch_order') return 'Ready · instant';
    if (s.kind === 'collection_merge' || s.kind === 'canon_cut') return 'Ready · long build';
    return 'Ready · quick build';
  }
  const names = missingNames(s);
  if (s.status === 'partly') return names ? `Partly ready · missing ${names}` : 'Partly ready';
  if (names) return `Missing ${names}`;
  return s.missing?.[0]?.reason ? `Not available · ${s.missing[0].reason}` : 'Not available';
}

// On real artwork: a short badge, and how several films' posters are combined.
export const SUGGESTION_ART = {
  collection_merge: ['split', 'merge', (s) => `${films(s)} FILMS JOINED`],
  watch_order: ['stack', 'order', () => 'WATCH ORDER'],
  canon_cut: ['single', 'canon', () => 'CANON CUT'],
  recipe: ['split', 'cut', () => 'COMMUNITY CUT'],
  community: ['split', 'cut', (s) => (s.poster_kind || 'community').replace(/_/g, ' ').toUpperCase()],
};

// Its picture: the one its maker gave it, else the posters of your films in it, else a drawn one.
export function SuggestionArt({ s }) {
  const [failed, setFailed] = useState(false);
  const [layout] = SUGGESTION_ART[s.kind] || ['single'];
  if (s.poster && !failed) return <div className="pst"><img src={s.poster} alt="" loading="lazy" onError={() => setFailed(true)} /></div>;
  const drawn = <Poster title={s.name || s.title} genres={s.genres} />;
  return s.art?.length ? <ArtPoster keys={s.art} layout={layout} fallback={drawn} /> : drawn;
}

// Installs a suggestion and opens what it made. A cut from a repo is only added: it is built
// from its own page, after a look at it.
export function useInstall() {
  const navigate = useNavigate();
  const { act, busy } = useAct();
  const install = async (s, state) => {
    const repo = s.from_catalogue ? s.url || s.repo : null;
    const res = await act(() => (repo
      ? api('/cuts/install', { method: 'POST', body: { url: repo } })
      : api(`/suggestions/${enc(s.id)}/install`, { method: 'POST' })),
    (r) => (repo ? `${r.title} is in My cuts` : r?.action === 'playlist' ? 'Playlist created in Plex. Nothing was rendered.' : 'Queued. Watch the Jobs page.'));
    if (!res || res.action === 'playlist') return;
    const tid = res.timeline || (repo ? res.id : null);
    navigate(tid ? `/cuts/${enc(tid)}` : '/jobs', { state });
  };
  return { install, busy };
}

export function SuggestionTile({ s }) {
  const [layout, badge, label] = SUGGESTION_ART[s.kind] || ['single', 'cut', () => suggestionTag(s)];
  return (
    <CutTile title={s.name || s.title} tag={s.art?.length ? label(s) : suggestionTag(s)}
      art={s.art} layout={layout} badge={badge} picture={<SuggestionArt s={s} />}
      meta={suggestionMeta(s) || KIND_LABEL[s.kind]}
      status={s.status} note={suggestionStatus(s)} to={suggestionTo(s)} />
  );
}

// A timeline the user already has (from /api/cuts or a detail page's `cuts`).
export function TimelineTile({ c }) {
  const meta = [c.parts && `${c.parts} part${c.parts === 1 ? '' : 's'}`, c.minutes != null && hm(c.minutes),
    c.variants ? `${c.variants} variant${c.variants === 1 ? '' : 's'}` : null].filter(Boolean).join(' · ');
  const from = c.tmdb_ids?.length || 0;
  const tag = from > 1 ? `CUT · ${from} FILMS` : 'CUT';
  if (c.kind === 'virtual') {
    return (
      <CutTile to={cutTo(c)} title={c.title} tag="VIRTUAL" cover={coverUrl(c)}
        meta={[`${c.films.length} films`, c.minutes != null && hm(c.minutes)].filter(Boolean).join(' · ')}
        status={c.served && !c.problems ? 'ready' : 'partly'} note={virtualState(c)[0]} />
    );
  }
  return (
    <CutTile to={cutTo(c)} title={c.title} tag={tag}
      cover={c.poster ? `/api/timelines/${enc(c.id)}/poster?w=500&v=${c.poster}` : undefined} art={c.art} layout="split"
      meta={meta} status={c.synced ? 'ready' : 'partly'} note={c.synced ? 'Synced · ready to build' : 'Not synced yet'} />
  );
}

export const STATUS_CLASS = { ready: 'c-ready', partly: 'c-warn', missing: 'c-danger' };

// One sentence on what installing it makes.
export function suggestionWhat(s) {
  return s.detail?.template || {
    recipe: 'A community cut: scenes from files you own, cut and joined into one new file.',
    community: 'You see a preview first. Press Build there, and FansCut makes one new film from your own files.',
    collection_merge: 'One film made from every entry in the collection, in release order.',
    watch_order: 'A Plex playlist of the films in order. Nothing is rendered.',
    canon_cut: 'The show with filler episodes left out, rendered as new files.',
  }[s.kind];
}

// A suggestion's own page (Discover / <name>).
export const suggestionTo = (s) => `/discover/${enc(s.id)}`;


// -- community catalogue (fanscut-community index entries) ---------------------

export function communityKindLabel(s) {
  const k = s.poster_kind || s.kind;
  return KIND_LABEL[k] || 'Community cut';
}

export function communitySources(s) {
  const list = s.sources;
  if (!Array.isArray(list) || !list.length) return '';
  return list.map((x) => {
    const title = typeof x === 'string' ? x : x?.title;
    if (!title) return '';
    const extra = [];
    if (x && x.edition) extra.push(x.edition);
    if (x && x.optional) extra.push('optional');
    return extra.length ? `${title} (${extra.join(', ')})` : title;
  }).filter(Boolean).join(' · ');
}

// -- the page --------------------------------------------------------------------------------

// The kind tabs: one per kind present, in this order.
const KIND_TABS = [['collection_merge', 'Joined films'], ['watch_order', 'Story order'], ['recipe', 'Cuts'], ['canon_cut', 'Canon cuts']];
const CARD_KIND = { collection_merge: 'Joined films', watch_order: 'Story order', recipe: 'Cut', canon_cut: 'Canon cut' };

// Short status under a card: "Ready" or "Missing 2 films".
export function cardStatus(s) {
  if (s.status === 'ready') return 'Ready';
  const n = new Set((s.missing || []).map((m) => m.src).filter((x) => x && x !== '-')).size;
  if (!n) return s.status === 'partly' ? 'Partly ready' : 'Not available';
  return `Missing ${n} ${s.kind === 'canon_cut' ? 'episode' : 'film'}${n === 1 ? '' : 's'}`;
}

// Genres with counts, biggest first, from every suggestion's genres.
export function genreCounts(items) {
  const n = new Map();
  for (const s of items) for (const g of new Set(s.genres || [])) n.set(g, (n.get(g) || 0) + 1);
  return [...n].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
}

function Card({ s }) {
  const from = useFrom();
  return (
    <Link className="disc-card" to={suggestionTo(s)} state={from}>
      <span className="disc-art"><SuggestionArt s={s} /></span>
      <span className="hd disc-title">{s.name || s.title}</span>
      <span className="disc-meta">{[CARD_KIND[s.kind] || KIND_LABEL[s.kind] || 'Cut', films(s) > 0 && `${films(s)} films`].filter(Boolean).join(', ')}</span>
      {s.status !== 'ready' && <span className="state state-missing">{cardStatus(s)}</span>}
    </Link>
  );
}

const PAGE = 60;

export function Discover() {
  const { data, error, loading, reload } = useLoad(() => api('/suggestions'));
  const [status, setStatus] = useUrlState('show', 'all');
  const [kind, setKind] = useUrlState('kind', 'all');
  const [genre, setGenre] = useUrlState('genre', '');
  const [q, setQ] = useUrlState('q');
  const dq = useDebounced(q);
  const [more, setMore] = useState(1);
  const sources = sourceSummary(useApi('/settings', { quiet: true }).data);
  const empty = Boolean(sources && !sources.on); // a new FansCut: nothing to read films from

  const found = data?.suggestions || [];
  const now = new Set(discoverShelves(found).filter((x) => x.seasonal).flatMap((x) => x.items.map((s) => s.id)));
  const all = [...found].sort((a, b) => now.has(b.id) - now.has(a.id)); // the ones for this time of year first
  const needle = dq.trim().toLowerCase();
  const hit = (s) => !needle || [s.name, s.title, s.tagline, s.category, ...(s.genres || []), ...(s.detail?.movies || [])]
    .some((x) => x && String(x).toLowerCase().includes(needle));
  const items = all.filter((s) => hit(s)
    && (status === 'all' || (status === 'ready' ? s.status === 'ready' : s.status !== 'ready'))
    && (kind === 'all' || s.kind === kind)
    && (!genre || (s.genres || []).includes(genre)));
  const kinds = KIND_TABS.filter(([k]) => all.some((s) => s.kind === k));
  const genres = genreCounts(all.filter((s) => kind === 'all' || s.kind === kind));
  const shown = items.slice(0, PAGE * more);
  usePageTitle('Ideas');

  return (
    <div className="page">
      <Top name="Ideas" tabs="cuts">
        {all.length > 0 && <Search value={q} onChange={setQ} label="Search ideas" />}
      </Top>
      <ErrorBox error={error} onRetry={reload} />
      <NeedsFFmpeg />
      {loading && !data && <SkeletonTiles n={12} />}
      {empty && <Connect onDone={reload} />}
      {data && !all.length && !empty && <Empty>No ideas yet. They come from films in your library that belong together.</Empty>}

      {all.length > 0 && (
        <>
          <div className="disc-filters">
            <Seg label="What you have" value={status} onChange={setStatus}
              options={[['all', 'All'], ['ready', 'Ready'], ['missing', 'Missing something']]} />
            {kinds.length > 1 && (
              <Seg label="Kind of cut" value={kind} onChange={setKind} options={[['all', 'All kinds'], ...kinds]} />
            )}
            {genres.length > 0 && (
              <select className="inp" aria-label="Genre" value={genre} onChange={(e) => setGenre(e.target.value)}>
                <option value="">All genres</option>
                {genres.map(([g, n]) => <option key={g} value={g}>{g} ({n})</option>)}
              </select>
            )}
          </div>
          {items.length === 0 ? <Empty>Nothing here matches.</Empty> : <div className="disc-grid">{shown.map((s) => <Card key={s.id} s={s} />)}</div>}
          {items.length > shown.length && <div><button type="button" className="btn" onClick={() => setMore((m) => m + 1)}>Show {Math.min(PAGE, items.length - shown.length)} more</button></div>}
        </>
      )}
    </div>
  );
}
