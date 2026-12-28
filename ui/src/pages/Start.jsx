// What a new FansCut still lacks, FFmpeg or films to read from: said on the pages that need it.
import { api } from '../lib/api.js';
import { useAct } from '../lib/hooks.js';
import { foundApps } from '../lib/labels.js';
import { GetProgram, usePrograms } from '../components/Tools.jsx';
import { Notice } from '../components/ui.jsx';
import { Link } from 'react-router';

// FansCut can't read a film without it. The ready-made downloads have it inside, so this is for
// one that runs from its source.
export function NeedsFFmpeg({ className = '' }) {
  const { programs, get, busy } = usePrograms();
  const p = programs?.find((x) => x.id === 'ffmpeg' && !x.found);
  if (!p) return null;
  return (
    <section className={`stack ${className}`} aria-labelledby="no-ffmpeg" style={{ alignItems: 'flex-start' }}>
      <h2 id="no-ffmpeg">FansCut needs FFmpeg</h2>
      <p style={{ margin: 0 }}>This free program reads and makes every video. It isn’t on this computer yet.</p>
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
    <section className="stack" aria-labelledby="no-films" style={{ alignItems: 'flex-start' }}>
      <h2 id="no-films">Where are your films?</h2>
      <div className="row wrap">
        <button type="button" className="btn btn-primary" disabled={busy} onClick={find}>{busy ? 'Looking' : 'Find them on this computer'}</button>
        <Link className="btn" to="/settings">Set it up yourself</Link>
      </div>
      <Notice msg={msg} onClose={clear} />
    </section>
  );
}
