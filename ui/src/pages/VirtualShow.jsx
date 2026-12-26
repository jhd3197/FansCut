// A show as one movie: picking its seasons (/series/:key/join), and where each episode
// starts and ends (/virtual/:id/points). The pickers are in Virtual.jsx.
import { useState } from 'react';
import { Link, useParams } from 'react-router';
import { api, seriesPath } from '../lib/api.js';
import { useAct, useCrumbRoot, usePageTitle } from '../lib/hooks.js';
import { fmtTime } from '../lib/time.js';
import { bySeason, choiceOf, isOpen, seasonName, toCheck, withSuggested } from '../lib/virtual.js';
import { Crumbs, Section, enc, hm } from '../components/kit.jsx';
import { ErrorBox, Loading, Notice } from '../components/ui.jsx';
import { useApi } from '../lib/store.js';
import { useJoinFilms } from '../lib/useJoinFilms.js';
import { HOME, Looking, Still, plural, put, stillUrl, useVirtual } from './Virtual.jsx';
import './Virtual.css';

export function JoinShow() {
  const { key } = useParams();
  const q = useApi(`${seriesPath(key)}/episodes`);
  const mine = useApi('/virtual', { quiet: true });
  const { join, msg, busy, clear } = useJoinFilms();
  const [left, setLeft] = useState(null); // the seasons not in it; null = the specials
  const title = q.data?.series?.title;
  usePageTitle(title ? `Join ${title}` : null);
  if (!q.data) return <div className="page">{q.error ? <ErrorBox error={q.error} onRetry={q.reload} /> : <Loading />}</div>;

  const has = q.data.episodes.filter((e) => e.has_file);
  const seasons = [...new Set(has.map((e) => e.season))].sort((a, b) => (a === 0) - (b === 0) || a - b);
  const out = left || new Set([0]);
  const picked = seasons.filter((s) => !out.has(s));
  const n = has.filter((e) => picked.includes(e.season)).length;
  const toggle = (s) => {
    const next = new Set(out);
    if (!next.delete(s)) next.add(s);
    setLeft(next);
  };
  const made = (mine.data?.virtual || []).filter((v) => v.series === key);
  return (
    <div className="page virt">
      <Crumbs items={[['Library', '/library'], ['Shows', '/library#shows-h'], [title, `/series/${enc(key)}`], ['Join into one movie']]} />
      <header className="virt-head">
        <div>
          <h1>Join {title} into one movie</h1>
          <span className="muted">Its episodes play one after the other as a single file, straight from their own files. Nothing is copied.</span>
        </div>
      </header>
      <Notice msg={msg} onClose={clear} />
      {made.length > 0 && (
        <span className="muted">Joined before: {made.map((v, i) => <span key={v.id}>{i > 0 && ', '}<Link to={`/virtual/${enc(v.id)}`}>{v.title}</Link> ({plural(v.films.length, 'episode')})</span>)}</span>
      )}
      <Section id="j-seasons" title="Seasons">
        {seasons.length ? (
          <ul className="join-seasons">
            {seasons.map((s) => (
              <li key={s}>
                <label>
                  <input type="checkbox" checked={!out.has(s)} onChange={() => toggle(s)} />
                  <span>{seasonName(s)}</span>
                  <span className="muted">{plural(has.filter((e) => e.season === s).length, 'episode')}</span>
                </label>
              </li>
            ))}
          </ul>
        ) : <span className="muted">No episode of this show is on disk.</span>}
      </Section>
      <span className="muted">FansCut then looks for where each episode’s story starts and ends. You check that before any opening or credits are left out.</span>
      <div>
        <button type="button" className="btn btn-primary" disabled={busy || n < 2} onClick={() => join({ series: key, seasons: picked })}>
          {n < 2 ? 'Pick two episodes or more' : `Join ${plural(n, 'episode')}`}
        </button>
      </div>
    </div>
  );
}

// One end of an episode: a still of its first or last picture, and the way to change it.
function Point({ v, f, i, side }) {
  const start = side === 'start';
  const saved = f[side] || null;
  const t = saved ?? f.suggested?.[side] ?? null;
  const last = i === v.films.length - 1;
  const word = start ? 'Starts' : 'Ends';
  const text = t == null ? (start ? 'From its beginning' : 'To its end')
    : saved == null ? `Suggested: ${word.toLowerCase()} at ${fmtTime(t)}` : `${word} at ${fmtTime(t)}`;
  // a second in or back: the very point is often a plain fade
  const at = t == null ? (start ? 1 : Math.max(0, (f.duration || 3) - 3)) : Math.max(0, start ? t + 1 : t - 1);
  const picture = <>{f.on_disk ? <Still key={at} still={stillUrl(v, i)} t={Math.round(at * 10) / 10} /> : <span className="pick-none">No file</span>}{text}</>;
  if (!f.on_disk || (!start && last)) return <span className="pick-frame point-fixed">{picture}</span>;
  return (
    <Link className="pick-frame" to={`/virtual/${enc(v.id)}/${start ? 'start' : 'credits'}/${i + 1}`} aria-label={`${f.title}: ${text}. Change it`}>{picture}</Link>
  );
}

function PointRow({ v, f, i, busy, accept }) {
  return (
    <li className="point">
      <span className="virt-name">
        <Link to={`/series/${enc(f.key)}/episode/${enc(f.episode)}`}>{f.title}</Link>
        <span className="tiny muted">{f.duration ? hm(f.duration / 60) : ''}</span>
        {f.moved && <span className="tiny c-warn">Its file was replaced by one of another length, so it plays in full. Pick its start and end again.</span>}
        {!f.moved && toCheck(f) && <span className="tiny c-warn">{f.suggested.look}</span>}
        {isOpen(f) && <button type="button" className="btn btn-sm" disabled={busy} onClick={() => accept([f.id])} aria-label={`Use the suggested points of ${f.title}`}>Use it</button>}
      </span>
      <Point v={v} f={f} i={i} side="start" />
      <Point v={v} f={f} i={i} side="credits" />
    </li>
  );
}

export function VirtualPoints() {
  const { id } = useParams();
  const q = useVirtual(id);
  const crumb = useCrumbRoot(HOME);
  const { act, msg, busy, clear } = useAct();
  const v = q.data;
  usePageTitle(v ? `Starts and ends of ${v.title}` : null);
  if (!v) return <div className="page">{q.error ? <ErrorBox error={q.error} onRetry={q.reload} /> : <Loading />}</div>;
  const crumbs = <Crumbs items={[crumb.root, [v.title, `/virtual/${enc(id)}`], ['Starts and ends']]} />;
  if (!v.series) {
    return <div className="page virt">{crumbs}<p className="muted">Only a show has these. <Link to={`/virtual/${enc(id)}`}>Back to {v.title}</Link></p></div>;
  }

  // fills in what is still empty: a point you picked stays
  const accept = (ids) => act(async () => {
    const now = await api(`/virtual/${enc(id)}`);
    await put(id, { films: now.films.map((f) => choiceOf(ids.includes(f.id) ? withSuggested(f) : f)) });
    await q.reload();
  }, `Saved. ${v.title} is being prepared again.`);
  const look = () => act(async () => { await api(`/virtual/${enc(id)}/points`, { method: 'POST' }); await q.reload(); });
  const open = v.films.filter(isOpen).map((f) => f.id);
  const active = Boolean(v.looking) && v.looking.status !== 'failed';
  const indexed = v.films.map((f, i) => [f, i]);
  const odd = indexed.filter(([f]) => toCheck(f));
  const rows = (list) => <ul className="points">{list.map(([f, i]) => <PointRow key={f.id} v={v} f={f} i={i} busy={busy} accept={accept} />)}</ul>;
  return (
    <div className="page virt">
      {crumbs}
      <header className="virt-head">
        <div>
          <h1>Where each episode starts and ends</h1>
          <span className="muted">The first picture that plays of each episode, and the last. Click one to change it. The first episode keeps its opening, the last its credits.</span>
        </div>
        <span className="row wrap">
          <button type="button" className="btn" disabled={busy || active} onClick={look}>Look again</button>
          <button type="button" className="btn btn-primary" disabled={busy || active || !open.length} onClick={() => accept(open)}>
            {open.length ? `Use these points (${plural(open.length, 'episode')})` : 'All points in use'}
          </button>
        </span>
      </header>
      <Notice msg={msg} onClose={clear} />
      <ErrorBox error={q.error} onRetry={q.reload} />
      <Looking v={v} onLook={look} busy={busy} />
      {odd.length > 0 && !active && (
        <Section id="pt-odd" title="Check these first" count={odd.length}>{rows(odd)}</Section>
      )}
      {bySeason(v.films).map(([season, list]) => {
        const at = new Map(list);
        const rest = indexed.filter(([f]) => at.has(f) && (active || !toCheck(f)));
        return rest.length > 0 && <Section key={`${season}-${list[0][1]}`} id={`pt-${season}-${list[0][1]}`} title={seasonName(season)} count={rest.length}>{rows(rest)}</Section>;
      })}
    </div>
  );
}
