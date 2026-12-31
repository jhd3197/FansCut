import { Field } from '@marcarr/settings-kit';
import { Link } from 'react-router';
import { api } from '../../lib/api.js';
import { useAct } from '../../lib/hooks.js';
import { useApi } from '../../lib/store.js';
import { ErrorBox, Loading, Notice } from '../../components/ui.jsx';

const count = (n, unit) => `${n} ${unit}${n === 1 ? '' : 's'}`;
const volumeTitle = ({ number, title }) => /^(?:[IVXLC]+|\d+)\s*[·.–—-]\s+/.test(title) ? title : `${number}. ${title}`;

function ShowPlan({ show, disabled, publish }) {
  const available = show.volumes.filter((v) => v.mode !== 'missing');
  const chapters = available.reduce((n, v) => n + (v.mode === 'chapters' ? v.episodes : 0), 0);
  const label = show.published ? 'Update in Plex' : 'Add to Plex';
  return (
    <Field label={show.title} top hint={`${count(available.length, 'full volume')} · ${count(chapters, 'chapter episode')}`}>
      <ul className="fcs-chapters" aria-label={`Volumes in ${show.title}`}>
        {show.volumes.map((v) => (
          <li key={v.number}>
            <span>{volumeTitle(v)}</span>
            <span className={v.mode === 'missing' ? 'fcs-missing' : 'msk-hint'}>
              {v.mode === 'chapters' ? count(v.episodes, 'episode') : v.mode === 'full' ? 'Full volume only' : 'Missing'}
            </span>
            {v.reason && <span className="msk-hint">{v.reason}</span>}
          </li>
        ))}
      </ul>
      <button type="button" className="msk-btn" disabled={disabled || !available.length}
        aria-label={`${label} — ${show.title}`} onClick={() => publish(show.id)}>{label}</button>
    </Field>
  );
}

export function ChapterShows() {
  const { data, error, reload } = useApi('/chapter-shows');
  const { act, msg, busy, clear } = useAct({ inline: true });
  const publish = (id) => act(() => api(`/chapter-shows/${encodeURIComponent(id)}/publish`, { method: 'POST' }), (r) => r.message);
  if (error) return <ErrorBox error={error} onRetry={reload} />;
  if (!data) return <Loading what="Checking chapter shows" />;
  return (
    <>
      <h3 className="fcs-h3">Chapters as episodes</h3>
      <p className="msk-hint">FansCut links each available volume in your local <b>FansCut shows</b> library without copying the video. Full volumes play even when FansCut is closed. Keep FansCut running to play individual chapters.</p>
      <details className="fcs-more" open={!data.shows.length}>
        <summary>{data.shows.length ? 'Register another show' : 'Register your first show'}</summary>
        <p className="msk-hint">Run <code>fanscut chapters add FOLDER</code> with the folder for one show. FansCut follows the local <code>.m3u8</code> playlist named after the folder, or sorts filenames in natural order.</p>
        <p className="msk-hint">For artwork, put <code>poster.jpg</code>, <code>background.jpg</code> and numbered covers like <code>volume-1.jpg</code> in that folder.</p>
        <p className="msk-hint">For custom titles, order or artwork, run <code>fanscut chapters add FILE</code> with a local JSON file. Paths start at the JSON file’s folder. List volumes in playback order.</p>
        <pre className="fcs-example">{`{
  "id": "harbor",
  "title": "Harbor Lights",
  "volumes": [
    { "title": "First Light", "file": "first.mp4", "poster": "first.jpg" },
    { "title": "Sunrise", "file": "sunrise.mp4" }
  ]
}`}</pre>
        <p className="msk-hint">After registering, select <b>Check again</b> to review the show.</p>
      </details>
      <div className="fcs-drive">
        <span className="msk-status">
          <span className={`msk-dot ${data.drive ? 'msk-dot-ok' : 'msk-dot-off'}`} />
          Chapter drive {data.drive ? 'on' : 'off'}
        </span>
        <button type="button" className="msk-btn msk-sm" disabled={busy} onClick={reload}>Check again</button>
      </div>
      {!data.plex && <p className="msk-hint"><Link to="/settings?section=sources">Connect local Plex</Link> to add a show.</p>}
      {data.plex && !data.drive && data.shows.some((s) => s.volumes.some((v) => v.mode === 'chapters')) && (
        <p className="msk-hint">Adding or updating a show with chapters starts the drive.</p>
      )}
      {data.shows.map((show) => <ShowPlan key={show.id} show={show} disabled={!data.plex || busy} publish={publish} />)}
      {busy ? <p role="status" className="msk-hint">Updating Plex…</p> : <Notice msg={msg} onClose={clear} />}
    </>
  );
}
