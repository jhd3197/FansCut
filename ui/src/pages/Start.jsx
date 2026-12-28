// The top of Discover: where the films come from, for a new FansCut, and the ready-made movies
// this library can have in Plex.
import { lazy, Suspense } from 'react';
import { Link } from 'react-router';
import { api } from '../lib/api.js';
import { useAct } from '../lib/hooks.js';
import { foundApps } from '../lib/labels.js';
import { GetProgram, usePrograms } from '../components/Tools.jsx';
import { Notice } from '../components/ui.jsx';
import { useApi } from '../lib/store.js';
import { notMade } from '../lib/virtual.js';

const ReadyShelf = lazy(() => import('./VirtualLibrary.jsx').then((m) => ({ default: m.ReadyShelf })));

// FansCut can't read a film without it. The ready-made downloads have it inside, so this is for
// one that runs from its source.
export function NeedsFFmpeg() {
  const { programs, get, busy } = usePrograms();
  const p = programs?.find((x) => x.id === 'ffmpeg' && !x.found);
  if (!p) return null;
  return (
    <section className="box disc-start" aria-labelledby="disc-ffmpeg">
      <h2 id="disc-ffmpeg">FansCut needs FFmpeg</h2>
      <p>This free program reads and makes every video. It isn’t on this computer yet.</p>
      <GetProgram p={p} get={get} busy={busy} className="btn btn-primary" />
    </section>
  );
}

export function Connect({ onDone }) {
  const { act, msg, busy, clear } = useAct({ inline: true });
  const find = async () => {
    const r = await act(() => api('/settings/detect', { method: 'POST' }), foundApps);
    if (r?.filled.length) onDone();
  };
  return (
    <section className="box disc-start" aria-labelledby="disc-start">
      <h2 id="disc-start">Where are your films?</h2>
      <p>FansCut works with the films and shows you already have. It can read them from Plex, Radarr, Sonarr or a folder.</p>
      <div className="row wrap">
        <Link className="btn btn-primary" to="/settings?section=sources">Set it up yourself</Link>
        <button type="button" className="btn" disabled={busy} onClick={find}>{busy ? 'Looking' : 'Find apps on this computer'}</button>
      </div>
      <p className="disc-meta">Find apps reads the address and key that Plex, Radarr and Sonarr keep on this computer. Your files are not changed.</p>
      <Notice msg={msg} onClose={clear} />
    </section>
  );
}

export function ReadyMade() {
  const made = useApi('/virtual/ready', { quiet: true }).data;
  return notMade(made?.ready || []).length ? <Suspense fallback={null}><ReadyShelf /></Suspense> : null;
}
