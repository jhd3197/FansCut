// A new FansCut that has no films to read from yet: said on the pages that need them.
import { api } from '../lib/api.js';
import { useAct } from '../lib/hooks.js';
import { foundApps } from '../lib/labels.js';
import { Notice } from '../components/ui.jsx';
import { Link } from 'react-router';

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
