// A suggestion as its own page (Discover / A Goofy Movie): what it is, what it uses,
// what's missing, and the button that installs it. Same layout as a cut's page.
import { Link, useNavigate, useParams } from 'react-router';
import { starsOf } from '../lib/community.js';
import { api } from '../lib/api.js';
import { useAct, useCanonical, useCrumbRoot, useFrom, usePageTitle } from '../lib/hooks.js';
import { Section, enc } from '../components/kit.jsx';
import { Hero, Top } from '../components/Top.jsx';
import { ErrorBox, Loading } from '../components/ui.jsx';
import { sourceSummary } from '../lib/labels.js';
import { useApi } from '../lib/store.js';
import { cutTo } from '../lib/virtual.js';
import { useJoinFilms } from '../lib/useJoinFilms.js';
import { KIND_LABEL, STATUS_CLASS, SuggestionArt, SuggestionTile, TimelineTile, suggestionMeta, suggestionStatus, suggestionTo, useInstall } from './Discover.jsx';

// The films and shows a community cut is made from, each with what this library has for it.
// `unknown`: no library is connected, so nobody can say yet.
function MadeFrom({ sources, unknown }) {
  if (!sources?.length) return null;
  const state = (s) => (unknown ? ['muted', 'Needed'] : s.episodes && s.have ? [s.have < s.episodes ? 'c-warn' : 'c-ready', `${s.have} of ${s.episodes}`]
    : s.have ? [s.unsure ? 'c-warn' : 'c-ready', s.unsure ? 'Check' : 'Owned'] : s.optional ? ['muted', 'Optional'] : ['c-danger', 'Missing']);
  return (
    <section aria-labelledby="s-uses" className="card" style={{ flex: '1 1 420px', overflow: 'hidden', padding: 0 }}>
      <h2 id="s-uses" style={{ padding: '14px 16px' }}>Made from</h2>
      <ul style={{ listStyle: 'none', margin: 0, padding: 0 }}>
        {sources.map((s) => {
          const [cls, word] = state(s);
          const at = s.tvdb ? 'series' : 'movies';
          return (
            <li key={s.tmdb || s.tvdb} style={{ display: 'grid', gridTemplateColumns: '64px minmax(0, 1fr)', gap: 12, padding: '10px 16px', borderTop: '1px solid var(--raised)', alignItems: 'center' }}>
              <span className={`tiny ${cls}`}>{word}</span>
              <span style={{ display: 'flex', flexDirection: 'column', minWidth: 0 }}>
                {s.key ? <Link to={`/${at}/${enc(s.key)}`} style={{ color: 'var(--text)' }}>{s.title}</Link>
                  : s.tmdb ? <a href={`https://www.themoviedb.org/movie/${s.tmdb}`} target="_blank" rel="noreferrer" title="Look it up on TMDB" style={{ color: 'var(--text)' }}>{s.title}</a>
                    : <span>{s.title}</span>}
                {s.unsure ? <span className="tiny c-warn">Needs the {s.edition} version, and the name of your file doesn’t say it is</span>
                  : s.edition && <span className="tiny muted">{s.edition}</span>}
              </span>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

function UsesList({ s, movies }) {
  const byKey = new Map((movies || []).map((m) => [m.key, m]));
  const names = s.detail?.movies || [];
  const keys = s.keys || [];
  // collection templates list their films in order; recipes and canon cuts only have keys
  const rows = keys.length ? keys.map((k, i) => {
    const m = byKey.get(k);
    if (m) return { key: k, name: m.title, sub: [m.year, m.edition, m.tmdb_id && `TMDB ${m.tmdb_id}`].filter(Boolean).join(' · '), to: `/movies/${enc(k)}` };
    if (s.kind === 'canon_cut') return { key: k, name: s.name || s.title, sub: 'Show', to: `/series/${enc(k)}` };
    return { key: k, name: names[i] || k, sub: '', to: null };
  }) : names.map((n) => ({ key: n, name: n, sub: '', to: null }));
  const missing = s.missing || [];
  if (!rows.length && !missing.length) return null;
  return (
    <section aria-labelledby="s-uses" className="card" style={{ flex: '1 1 420px', overflow: 'hidden', padding: 0 }}>
      <h2 id="s-uses" style={{ padding: '14px 16px' }}>{s.kind === 'canon_cut' ? 'Uses this show' : 'Uses these films'}</h2>
      <ul style={{ listStyle: 'none', margin: 0, padding: 0 }}>
        {rows.map((r) => (
          <li key={r.key} style={{ display: 'grid', gridTemplateColumns: '64px minmax(0, 1fr)', gap: 12, padding: '10px 16px', borderTop: '1px solid var(--raised)', alignItems: 'center' }}>
            <span className="tiny c-ready">Owned</span>
            <span style={{ display: 'flex', flexDirection: 'column', minWidth: 0 }}>
              {r.to ? <Link to={r.to} style={{ color: 'var(--text)' }}>{r.name}</Link> : <span>{r.name}</span>}
              {r.sub && <span className="tiny muted">{r.sub}</span>}
            </span>
          </li>
        ))}
        {missing.map((m, i) => (
          <li key={`m${i}`} style={{ display: 'grid', gridTemplateColumns: '64px minmax(0, 1fr)', gap: 12, padding: '10px 16px', borderTop: '1px solid var(--raised)', alignItems: 'center' }}>
            <span className={`tiny ${/audio/.test(m.reason) ? 'c-warn' : 'c-danger'}`}>{/audio/.test(m.reason) ? 'Check' : 'Missing'}</span>
            <span style={{ display: 'flex', flexDirection: 'column', minWidth: 0 }}>
              <span className="mono">{m.src}</span>
              <span className="tiny muted">{m.reason}</span>
            </span>
          </li>
        ))}
      </ul>
      {missing.length > 0 && (
        <p className="tiny" style={{ margin: 0, padding: '10px 16px', borderTop: '1px solid var(--raised)' }}>
          <Link to="/health">See Health</Link>
        </p>
      )}
    </section>
  );
}

export function SuggestionPage() {
  const { id } = useParams();
  const sugg = useApi('/suggestions');
  const cat = useApi('/catalogue', { quiet: true });
  const cuts = useApi('/cuts', { quiet: true });
  const movies = useApi('/library/movies', { quiet: true });
  const crumb = useCrumbRoot(['Ideas', '/discover']);
  const from = useFrom();
  const navigate = useNavigate();
  const { act, busy: updating } = useAct();
  const { install, busy: adding } = useInstall();
  const { join, busy: joining } = useJoinFilms();
  const all = sugg.data?.suggestions || [];
  const [kind, ref] = [id.split(':')[0], id.slice(id.indexOf(':') + 1)];
  const s = all.find((x) => x.id === id)
    // old links named the collection ("merge:Tide Pool"); ids are TMDB's now ("merge:tmdb-901")
    || all.find((x) => x.id.startsWith(`${kind}:`) && x.name === ref)
    || (cat.data?.cuts || []).map((c) => ({ ...c, from_catalogue: true })).find((x) => x.id === id);
  const community = s?.kind === 'community';
  const owned = (cuts.data?.cuts || []).filter((c) => c.kind !== 'virtual');
  const installed = s && owned.find((c) => (community ? c.id === s.installed
    : c.title === s.title || (s.kind === 'collection_merge' && c.title === `${s.name} — merged`))); // its title before 0.1.15
  // every film of it, already joined without a new file
  const joined = s?.kind === 'collection_merge' && (cuts.data?.cuts || []).find((c) => c.kind === 'virtual' && s.tmdb_ids?.length && s.tmdb_ids.every((t) => c.tmdb_ids?.includes(t)));
  const joins = s?.kind === 'collection_merge' && !joined && s.keys?.length > 1;
  const updates = useApi(community && installed ? '/cuts/updates' : null, { quiet: true });
  const settings = useApi('/settings', { quiet: true });
  const unknown = community && sourceSummary(settings.data)?.on === 0;
  const newer = updates.data?.installs?.find((u) => u.id === installed?.id && u.update);
  usePageTitle(s ? s.name || s.title : null);
  useCanonical(s && s.id !== id ? suggestionTo(s) : null);

  if (sugg.error && !sugg.data) return <div className="page"><ErrorBox error={sugg.error} onRetry={sugg.reload} /></div>;
  if (!s) {
    if (!sugg.data || (cat.loading && !cat.data)) return <div className="page"><Loading /></div>;
    return (
      <div className="page">
        <Top crumbs={[crumb.root, ['Not found']]} />
        <p className="muted">It isn’t offered any more. <Link to="/discover">See the others</Link></p>
      </div>
    );
  }

  const title = s.name || s.title;
  const isPlaylist = s.kind === 'watch_order';
  const meta = [KIND_LABEL[s.kind] || s.kind, community ? `by ${s.source.split('/')[0]}` : suggestionMeta(s), !['Joined films', 'Merges'].includes(s.category) && s.category, s.stars > 0 && starsOf(s.stars)].filter(Boolean).join(' · ');

  // everything else built from the same films or show: the other template, community
  // cuts (Took), and cuts already installed
  const byKey = new Map((movies.data?.movies || []).map((m) => [m.key, m]));
  const tmdb = new Set([...(s.tmdb_ids || []), ...(s.keys || []).map((k) => byKey.get(k)?.tmdb_id)].filter(Boolean));
  const keys = new Set(s.keys || []);
  const related = [
    ...(sugg.data?.suggestions || []).filter((x) => x.id !== s.id && (x.keys || []).some((k) => keys.has(k))),
    ...(cat.data?.cuts || []).filter((x) => x.id !== s.id && (x.tmdb_ids || []).some((t) => tmdb.has(t)))
      .map((x) => ({ ...x, from_catalogue: true })),
  ];
  const mine = (cuts.data?.cuts || []).filter((c) => c.id !== installed?.id && (community || c.title !== s.title) && (c.tmdb_ids || []).some((t) => tmdb.has(t)));
  const update = async () => {
    const r = await act(() => api(`/cuts/${enc(installed.id)}/update`, { method: 'POST' }),
      (u) => `Updated ${title}${u.summary ? ` (${u.summary})` : ''}. Build it again to see it.`);
    if (r) navigate(`/cuts/${enc(installed.id)}`, { state: from });
  };

  return (
    <div className="page">
      <Top crumbs={[crumb.root]} />
      <Hero title={title} art={<SuggestionArt s={s} />} meta={meta} buttons={<>
        {joined && <Link className="btn btn-primary" to={cutTo(joined)} state={from}>Open as one movie</Link>}
        {joins && (
          <button type="button" className="btn btn-primary" disabled={joining} title="Played straight from the films, with nothing rendered or copied"
            onClick={() => join({ title, movies: s.keys })}>Join into one movie</button>
        )}
        {installed && !isPlaylist
          ? <Link className={`btn${joins || joined ? '' : ' btn-primary'}`} to={`/cuts/${enc(installed.id)}`} state={from}>Open your cut</Link>
          : unknown ? <Link className="btn btn-primary" to="/settings">Show FansCut your films</Link> : (
            <button type="button" className={`btn${joins || joined ? '' : ' btn-primary'}`} disabled={adding || s.status === 'missing'} onClick={() => install(s, from)}>
              {adding ? 'Adding' : isPlaylist ? 'Make the playlist in Plex' : s.kind === 'collection_merge' ? 'Build one big file' : 'Add this cut'}
            </button>
          )}
        {newer && <button type="button" className="btn" disabled={updating} onClick={update}>{updating ? 'Getting it' : 'Get the new version'}</button>}
        {(s.url || s.repo) && <a className="btn" href={s.url || `https://github.com/${s.repo}`} target="_blank" rel="noreferrer">See it on GitHub</a>}
      </>}>
        {s.tagline && <p style={{ margin: 0 }}>{s.tagline}</p>}
        {(unknown || s.status !== 'ready') && (unknown ? <span className="c-warn">FansCut doesn’t know where your films are yet</span> : <span className={STATUS_CLASS[s.status] || 'muted'}>{suggestionStatus(s)}</span>)}
      </Hero>
      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 24, alignItems: 'flex-start' }}>
        {community ? <MadeFrom sources={s.sources} unknown={unknown} /> : <UsesList s={s} movies={movies.data?.movies} />}
      </div>
      {related.length + mine.length > 0 && (
        <Section id="s-more" title="More with these films" count={related.length + mine.length}>
          <div className="shelf">
            {mine.map((c) => <TimelineTile key={c.id} c={c} />)}
            {related.map((x) => <SuggestionTile key={x.id} s={x} />)}
          </div>
        </Section>
      )}
    </div>
  );
}
