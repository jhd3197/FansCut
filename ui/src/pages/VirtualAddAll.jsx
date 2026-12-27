// One button that makes every ready-made movie this library has all of and adds them to Plex,
// and how far the movies on their way there are.
import { useEffect, useState } from 'react';
import { Link, useLocation, useNavigate } from 'react-router';
import { api } from '../lib/api.js';
import { useAct, useFrom, usePoll } from '../lib/hooks.js';
import { revalidateSoon, useApi } from '../lib/store.js';
import { toast } from '../lib/toast.js';
import { fmtBytes, notMade } from '../lib/virtual.js';
import { enc } from '../components/kit.jsx';
import { Progress } from '../components/ui.jsx';

const names = (titles) => new Intl.ListFormat('en').format(titles);

// { label, note } of the button for these ready-made movies, or null: one has its own button.
export function forAll(ready) {
  const open = notMade(ready);
  const whole = open.filter((r) => r.have === r.count);
  if (whole.length < 2) return null;
  const size = whole.reduce((sum, r) => sum + (r.copies?.size || 0), 0);
  return {
    label: whole.length === open.length ? `Add all ${whole.length} to Plex` : `Add the ${whole.length} complete ones to Plex`,
    note: whole.some((r) => !r.checked) ? 'FansCut is still checking whether any of them needs copies that fit first.'
      : size ? `With copies that fit, up to ${fmtBytes(size)} in all. The ones that need none are added first.` : '',
  };
}

export function AddAll({ state, reload }) {
  const nav = useNavigate();
  const from = useFrom();
  const { pathname } = useLocation();
  const { act, busy } = useAct();
  const all = forAll(useApi('/virtual/ready', { quiet: true }).data?.ready || []);
  const movies = state.movies || [];
  const going = movies.filter((m) => ['queued', 'running'].includes(m.status));
  const failed = movies.filter((m) => m.status === 'failed');
  usePoll(reload, 3000, going.length > 0);
  const [seen, setSeen] = useState([]); // on their way while this page was open
  const fresh = going.map((m) => m.id).filter((id) => !seen.includes(id));
  if (fresh.length) setSeen([...seen, ...fresh]);
  const done = movies.filter((m) => m.status === 'done' && seen.includes(m.id));
  // the tiles on the page don't ask again by themselves
  useEffect(() => { if (done.length) revalidateSoon(); }, [done.length]);
  const add = () => act(async () => {
    const r = await api('/virtual/plex', { method: 'POST', body: {} });
    if (r.failed.length) toast(r.failed.map((f) => `${f.title}: ${f.why}`).join('. '), { ok: false, ms: 15000 });
    // they are listed there from now on, with how far they are
    if (r.added.length && pathname !== '/virtual') nav('/virtual', { state: from });
  });
  if (!all && !going.length && !failed.length && !done.length) return null;
  const [first, ...next] = going;
  return (
    <div className="virt-plex">
      {all && (
        <div className="row wrap">
          <button type="button" className="btn btn-primary" disabled={busy} onClick={add}>{all.label}</button>
          {all.note && <span className="tiny muted">{all.note}</span>}
        </div>
      )}
      {first && (
        <div className="virt-status" role="status">
          <Progress value={first.progress} />
          <span>
            Adding {first.title} to Plex{next.length > 0 && `, then ${names(next.map((m) => m.title))}`}.
            {first.message && <span className="muted"> {first.message}</span>}
          </span>
        </div>
      )}
      {done.length > 0 && <span role="status">{names(done.map((m) => m.title))} {done.length === 1 ? 'is in your Plex. It plays' : 'are in your Plex. They play'} while FansCut is running.</span>}
      {failed.map((m) => (
        <span key={m.id}><Link to={`/virtual/${enc(m.id)}`} state={from}>{m.title}</Link> <span className="state state-look">is not in Plex yet: {m.message}</span></span>
      ))}
    </div>
  );
}
