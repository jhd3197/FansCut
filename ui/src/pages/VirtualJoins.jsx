// How each film or episode of a virtual movie leads into the next (/virtual/:id/joins): a
// short preview of every join in order, what it does, and where the two stories meet.
import { useEffect, useRef, useState } from 'react';
import { Link, useParams } from 'react-router';
import { api } from '../lib/api.js';
import { useAct, useCrumbRoot, usePageTitle } from '../lib/hooks.js';
import { fmtTime } from '../lib/time.js';
import { JOINS, choiceOf, joinLine, joinText, nudged } from '../lib/virtual.js';
import { Crumbs, Seg, enc } from '../components/kit.jsx';
import { ErrorBox, Loading, MoreMenu, Notice, Progress } from '../components/ui.jsx';
import { HOME, Still, nounOf, put, stillUrl, useVirtual } from './Virtual.jsx';
import './Virtual.css';

// The seconds around a join. They are made when asked for, so only the one that plays is.
function Preview({ v, f, i, playing, onPlay, onEnd }) {
  const box = useRef(null);
  const [failed, setFailed] = useState(false);
  const j = f.joined;
  useEffect(() => {
    if (playing) box.current?.scrollIntoView?.({ block: 'nearest', behavior: 'smooth' });
  }, [playing]);
  const name = `${v.films[i - 1].title} into ${f.title}`;
  if (playing && j) {
    const version = [j.clip || j.mode, j.at].join('-');
    return (
      <span className="join-view" ref={box}>
        {failed ? <span className="pick-none">It could not be played</span> : (
          <video key={version} src={`/api/virtual/${enc(v.id)}/joins/${i}/preview?v=${enc(version)}`} controls autoPlay playsInline
            aria-label={name} onEnded={onEnd} onError={() => setFailed(true)} />
        )}
      </span>
    );
  }
  const t = Math.max(0, (j?.begin ?? f.start ?? 0) + 1);
  return (
    <button type="button" className="join-view pick-frame" disabled={!j} onClick={onPlay} aria-label={`Play ${name}`}>
      {f.on_disk ? <Still key={t} still={stillUrl(v, i)} t={Math.round(t * 10) / 10} /> : <span className="pick-none">No file</span>}
      {j && <span className="join-play" aria-hidden="true">Play</span>}
    </button>
  );
}

// One of the two points that meet at a join, moved a second at a time.
function Meet({ v, i, side, change, busy }) {
  const start = side === 'start';
  const f = v.films[start ? i : i - 1];
  const j = v.films[i].joined;
  const at = (j?.old ? null : j?.[start ? 'begin' : 'end']) ?? f[side];
  const held = !j?.old && j?.held?.[start ? 'begin' : 'end']; // further on there is only plain colour
  const verb = start ? 'begins' : 'ends';
  const move = (by) => change((films) => nudged(films, i, side, by, v.credits_seconds));
  return (
    <span className="join-meet">
      <span className="muted">{f.title} {verb}</span>
      <Link className="mono" to={`/virtual/${enc(v.id)}/${start ? 'start' : 'credits'}/${start ? i + 1 : i}`}>{at == null ? (start ? 'at its beginning' : 'at its end') : fmtTime(at, 1)}</Link>
      {at != null && (
        <span className="row">
          <button type="button" className="btn btn-sm" disabled={busy || at < 1 || (start && held)} onClick={() => move(-1)} aria-label={`${f.title} ${verb} a second earlier`}>1 s earlier</button>
          <button type="button" className="btn btn-sm" disabled={busy || (!start && held)} onClick={() => move(1)} aria-label={`${f.title} ${verb} a second later`}>1 s later</button>
        </span>
      )}
      {held && <span className="tiny muted">{start ? 'It fades in here, so it can’t begin earlier.' : 'It fades out here, so it can’t end later.'}</span>}
    </span>
  );
}

function JoinRow({ v, i, change, busy, ...play }) {
  const f = v.films[i];
  const waits = f.joined?.old && v.state === 'preparing';
  return (
    <li className="join-row">
      <Preview key={`${f.joined?.clip}-${f.joined?.at}`} v={v} f={f} i={i} {...play} />
      <div className="join-what">
        <span className="join-title"><span className="virt-n">{i}</span> {v.films[i - 1].title} <span className="muted">into</span> {f.title}</span>
        <span className="tiny muted" role={waits ? 'status' : undefined}>{waits ? 'Being made again' : joinText(f)}</span>
        {f.joined?.why && !f.joined.old && <span className="tiny c-warn">{f.joined.why}</span>}
        <Seg label={`How ${f.title} follows`} value={f.joins}
          options={JOINS.map(([id, name]) => [id, name])}
          onChange={(join) => join !== f.joins && change((films) => films.map((x, k) => (k === i ? { ...x, join } : x)))} />
        {f.joins !== 'intermission' && (
          <span className="join-meets">
            <Meet v={v} i={i} side="credits" change={change} busy={busy} />
            <Meet v={v} i={i} side="start" change={change} busy={busy} />
          </span>
        )}
      </div>
    </li>
  );
}

export function VirtualJoins() {
  const { id } = useParams();
  const q = useVirtual(id);
  const crumb = useCrumbRoot(HOME);
  const { act, msg, busy, clear } = useAct();
  const [now, setNow] = useState({ at: 0, all: false }); // the join that plays; 0 = none
  const v = q.data;
  usePageTitle(v ? `Joins of ${v.title}` : null);
  if (!v) return <div className="page">{q.error ? <ErrorBox error={q.error} onRetry={q.reload} /> : <Loading />}</div>;

  const change = (to) => act(async () => {
    const fresh = await api(`/virtual/${enc(id)}`); // this page's copy may miss the last save
    await put(id, { films: to(fresh.films).map(choiceOf) });
    await q.reload();
  });
  const setAll = (join) => change((films) => films.map((f) => ({ ...f, join })));
  const played = v.films.some((f) => f.joined);
  const next = (i) => setNow(({ all }) => (all && i + 1 < v.films.length ? { at: i + 1, all } : { at: 0, all: false }));
  return (
    <div className="page virt">
      <Crumbs items={[crumb.root, [v.title, `/virtual/${enc(id)}`], ['Joins']]} />
      <header className="virt-head">
        <div>
          <h1>How each {nounOf(v)} leads into the next</h1>
          <span className="muted">{joinLine(v.films)} A change only remakes that join.</span>
        </div>
        <span className="row wrap">
          <MoreMenu label="Set them all" className="btn" items={JOINS.map(([join, name]) => [name, () => setAll(join), { disabled: busy }])} />
          <button type="button" className="btn btn-primary" disabled={!played} onClick={() => setNow(now.all ? { at: 0, all: false } : { at: 1, all: true })}>{now.all ? 'Stop' : 'Play them all'}</button>
        </span>
      </header>
      <Notice msg={msg} onClose={clear} />
      <ErrorBox error={q.error} onRetry={q.reload} />
      {v.state === 'preparing' && (
        <div className="virt-status" role="status"><Progress value={v.job?.progress} /><span className="muted">{v.job?.message || 'Waiting to start'}</span></div>
      )}
      <dl className="join-kinds">
        {JOINS.map(([join, name, what]) => <div key={join}><dt>{name}</dt><dd>{what}</dd></div>)}
      </dl>
      <ol className="joins">
        {v.films.slice(1).map((f, k) => (
          <JoinRow key={f.id} v={v} i={k + 1} change={change} busy={busy} playing={now.at === k + 1}
            onPlay={() => setNow({ at: k + 1, all: false })} onEnd={() => next(k + 1)} />
        ))}
      </ol>
    </div>
  );
}
