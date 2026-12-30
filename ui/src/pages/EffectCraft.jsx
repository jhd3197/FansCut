// Some scenes of a cut, or all of them, opened in EffectCraft (/cuts/:id/effectcraft): which ones,
// and the projects that were made of them before. An extra: More only has it where EffectCraft is.
import { useState } from 'react';
import { useParams } from 'react-router';
import { api } from '../lib/api.js';
import { useAct, useCrumbRoot, usePageTitle, usePoll } from '../lib/hooks.js';
import { GOING } from '../lib/jobs.js';
import { useApi } from '../lib/store.js';
import { fmtTime } from '../lib/time.js';
import { fmtBytes } from '../lib/virtual.js';
import { Info } from '../components/Info.jsx';
import { enc } from '../components/kit.jsx';
import { Top } from '../components/Top.jsx';
import { ConfirmButton, ErrorBox, Loading, Notice, Progress } from '../components/ui.jsx';
import './EffectCraft.css';

const LONG = 600; // seconds that are picked of a longer cut, at first

// The last scene that is picked at first: all of a short cut, ten minutes of a long one.
export function lastAtFirst(scenes) {
  let t = 0;
  const over = scenes.findIndex((s) => { t += s.seconds; return t > LONG; });
  return over < 0 ? scenes.length : Math.max(over, 1);
}

const count = (n) => `${n} scene${n === 1 ? '' : 's'}`;
const which = (m) => (m.first === m.last ? `Scene ${m.first}` : `Scenes ${m.first} to ${m.last}`);
const day = (at) => new Date(at).toLocaleString(undefined, { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });

function Made({ m, open, del, busy }) {
  return (
    <li className="ec-made">
      <span className="ec-what">
        <b>{which(m)}</b>
        <span className="tiny muted">{fmtTime(m.seconds)}, {fmtBytes(m.bytes)}, made {day(m.at)}</span>
        {m.left_out.length > 0 && <span className="tiny muted">Without: {m.left_out.join(', ')}</span>}
      </span>
      <span className="row">
        <button type="button" className="btn" disabled={busy} aria-label={`Open ${which(m)}`} onClick={open}>Open</button>
        <ConfirmButton className="btn" disabled={busy} confirmText="Delete your work too?" onConfirm={del}>Delete</ConfirmButton>
      </span>
    </li>
  );
}

export function EffectCraftPage() {
  const { id } = useParams();
  const crumb = useCrumbRoot();
  const at = `/timelines/${enc(id)}/effectcraft`;
  const cut = useApi(`/timelines/${enc(id)}`, { quiet: true });
  const there = useApi('/effectcraft');
  const view = useApi(at);
  const [pick, setPick] = useState({}); // what was chosen: { first, last }
  const { act, msg, busy, clear } = useAct({ inline: true });
  const v = view.data;
  const going = GOING.includes(v?.job?.status);
  usePoll(view.reload, 1500, going);
  const title = cut.data?.doc?.title || 'Cut';
  usePageTitle(`${title} in EffectCraft`);

  const error = view.error || there.error;
  if (error && !v) return <div className="page"><ErrorBox error={error} onRetry={() => { view.reload(); there.reload(); }} /></div>;
  if (!v || !there.data) return <div className="page"><Loading /></div>;

  const first = pick.first || 1;
  const last = Math.max(pick.last || lastAtFirst(v.scenes), first);
  const picked = v.scenes.slice(first - 1, last);
  const sum = (key) => picked.reduce((t, s) => t + s[key], 0);
  const full = v.free != null && sum('bytes') > v.free;
  const call = (path, method, body) => act(async () => { await api(path, { method, ...(body && { body }) }); await view.reload(); });
  const ready = there.data.ready;
  const options = v.scenes.map((s, i) => <option key={i} value={i + 1}>{i + 1}. {s.name || 'Scene'}</option>);

  return (
    <div className="page">
      <Top name={`${title} in EffectCraft`} crumbs={[crumb.root, [title, `/cuts/${enc(id)}/change`], ['EffectCraft']]} />
      <Notice msg={msg} onClose={clear} />
      {!ready && <p className="ec-none">EffectCraft has to be installed on the computer FansCut runs on, and FansCut opened there.</p>}
      {ready && going && (
        <section className="ec-pick" aria-label="Making the project">
          <span role="status">{v.job.message || 'Starting soon'}</span>
          <Progress value={v.job.progress} />
          <button type="button" className="btn ec-do" disabled={busy} onClick={() => call(`/jobs/${enc(v.job.id)}/cancel`, 'POST')}>Cancel</button>
        </section>
      )}
      {ready && !going && (
        <section className="ec-pick" aria-label="Scenes to open">
          {v.job?.status === 'failed' && <Notice msg={{ ok: false, text: v.job.message }} />}
          <label className="ec-field"><span className="lab">From</span>
            <select className="input" value={first} onChange={(e) => setPick({ ...pick, first: Number(e.target.value) })}>{options}</select>
          </label>
          <label className="ec-field"><span className="lab">To</span>
            <select className="input" value={last} onChange={(e) => setPick({ ...pick, last: Number(e.target.value) })}>{options.slice(first - 1)}</select>
          </label>
          <span className={full ? 'tiny state state-look' : 'tiny muted'}>
            {count(picked.length)}, {fmtTime(sum('seconds'))}, about {fmtBytes(sum('bytes'))}{full && `. Only ${fmtBytes(v.free)} is free, so pick fewer`}
          </span>
          <span className="row ec-do">
            <button type="button" className="btn btn-primary" disabled={busy || full} onClick={() => call(at, 'POST', { first, last })}>Open in EffectCraft</button>
            <Info about="EffectCraft">For titles and effects. FansCut cuts these scenes out of your films and opens them there. What you do in EffectCraft stays in that project, your cut doesn’t change.</Info>
          </span>
        </section>
      )}
      {v.made.length > 0 && (
        <section className="stack" aria-labelledby="ec-made">
          <h2 id="ec-made">Made before</h2>
          <ul className="ec-list">
            {v.made.map((m) => <Made key={m.id} m={m} busy={busy || !ready} open={() => call(`${at}/${m.id}/open`, 'POST')} del={() => call(`${at}/${m.id}`, 'DELETE')} />)}
          </ul>
        </section>
      )}
    </div>
  );
}
