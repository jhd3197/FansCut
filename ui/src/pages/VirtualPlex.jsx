// Add to Plex, for a virtual movie: the button, how far it is, and what it still needs.
import { useState } from 'react';
import { Link } from 'react-router';
import { api } from '../lib/api.js';
import { useAct, usePoll } from '../lib/hooks.js';
import { LET_PLEX_IN, mountCommand, plexStep, wingetCommand } from '../lib/virtual.js';
import { Seg, enc } from '../components/kit.jsx';
import { Progress } from '../components/ui.jsx';
import { useApi } from '../lib/store.js';
import { AddAll } from './VirtualAddAll.jsx';

export function Copy({ text, label }) {
  const [done, setDone] = useState(false);
  const copy = async () => {
    try { await navigator.clipboard.writeText(text); setDone(true); setTimeout(() => setDone(false), 1500); } catch { /* not allowed on http: the text can be selected */ }
  };
  return (
    <div className="virt-copy">
      <code>{text}</code>
      <button type="button" className="btn btn-sm" onClick={copy} aria-label={`Copy ${label}`}>{done ? 'Copied' : 'Copy'}</button>
    </div>
  );
}

// Where the movie stands with Plex; shared by the button on top and the part below.
export function usePlex(id, v) {
  const q = useApi(`/virtual/${enc(id)}/plex`, { quiet: true });
  const { act, msg, busy, clear } = useAct();
  const step = plexStep(q.data);
  // also while the movie is prepared: Plex gets the new version by itself afterwards
  usePoll(q.reload, 2000, step === 'adding' || v?.state === 'preparing');
  const add = (folder = '') => act(async () => { await api(`/virtual/${enc(id)}/plex`, { method: 'POST', body: { folder } }); await q.reload(); });
  const off = () => act(async () => { await api('/virtual/plex/drive', { method: 'DELETE' }); await q.reload(); }, 'The drive is off');
  return { state: q.data, step, add, off, reload: q.reload, busy, msg, clear };
}

export function PlexButton({ v, plex }) {
  const { state, step, add, busy } = plex;
  if (!state?.ready || (v.state === 'blocked' && !v.mends) || v.state === 'failed') return null;
  if (step === 'adding') return <button type="button" className="btn btn-primary" disabled>Adding to Plex</button>;
  if (step === 'added') return <a className="btn btn-primary" href={state.added.url} target="_blank" rel="noreferrer">Open in Plex</a>;
  return <button type="button" className="btn btn-primary" disabled={busy} onClick={() => add()}>{step === 'old' ? 'Update in Plex' : 'Add to Plex'}</button>;
}

function Tools({ plex }) {
  const { state, reload, busy } = plex;
  if (state.missing.length === 0) {
    return (
      <div className="virt-plex">
        <span>Plex has a user of its own on this computer, who can’t open the drive with your virtual movies yet. Run this once to allow it:</span>
        <Copy label="the command that lets Plex open the drive" text={LET_PLEX_IN} />
        <div><button type="button" className="btn btn-sm" disabled={busy} onClick={reload}>I ran it</button></div>
      </div>
    );
  }
  return (
    <div className="virt-plex">
      <span>Plex plays files, so FansCut shows it your virtual movies as a drive. That needs {state.missing.length === 1 ? 'a free program' : 'two free programs'} on this computer, installed once:</span>
      <ul className="virt-steps">
        {state.missing.map((m) => (
          <li key={m.id}>
            <a href={m.url} target="_blank" rel="noreferrer">{m.name}</a>
            {state.windows && m.winget && <Copy label={`the command that installs ${m.name}`} text={wingetCommand(m.winget)} />}
          </li>
        ))}
      </ul>
      <div><button type="button" className="btn btn-sm" disabled={busy} onClick={reload}>I installed {state.missing.length === 1 ? 'it' : 'them'}</button></div>
    </div>
  );
}

// Above the ready-made movies: what Add to Plex still needs, or one button for all of them.
export function PlexNeeds() {
  const { data: state, reload } = useApi('/virtual/plex', { quiet: true });
  if (!state) return null;
  if (state.ready) return <AddAll state={state} reload={reload} />;
  if (!state.set_up) return <p className="muted">FansCut can add these to your Plex once Plex is connected. <Link to="/settings?section=sources">Connect it in Settings</Link></p>;
  if (state.missing.length > 0 || state.shut_out) return <Tools plex={{ state, reload, busy: false }} />;
  return <p className="muted">Plex runs on another computer. Make one first: its page says how to add it there.</p>;
}

// Plex runs on another computer: the drive has to be turned on there, by hand.
function Elsewhere({ v, plex, origin, auth }) {
  const { state, add, busy, step } = plex;
  const [os, setOs] = useState(/^\//.test(state.folder) ? 'unix' : 'win');
  const [folder, setFolder] = useState(state.folder);
  const windows = os === 'win';
  const example = windows ? 'V:\\' : '/mnt/fanscut';
  return (
    <ol className="virt-steps">
      <li>
        Plex runs on another computer. Install <a href="https://rclone.org/downloads/" target="_blank" rel="noreferrer">rclone</a>
        {windows ? <> and <a href="https://winfsp.dev/rel/" target="_blank" rel="noreferrer">WinFsp</a> there.</> : ' and FUSE there.'}
      </li>
      <li>
        <span className="row wrap" style={{ gap: 10 }}>
          Run this there and keep it running while you watch.
          <Seg label="Plex runs on" options={[['win', 'Windows'], ['unix', 'Linux or macOS']]} value={os} onChange={setOs} />
        </span>
        <Copy label="the mount command" text={mountCommand({ windows, origin, auth })} />
        {auth && <span className="tiny muted">Put your viewer key in place of YOUR_KEY.</span>}
        {/^https?:\/\/(localhost|127\.|\[::1\])/.test(origin) && <span className="tiny muted" style={{ display: 'block' }}>Use this computer’s address in place of 127.0.0.1.</span>}
      </li>
      <li>
        <label htmlFor="v-folder">The drive’s folder, as that computer sees it</label>
        <span className="row wrap" style={{ gap: 8, marginTop: 8 }}>
          <input id="v-folder" className="inp mono" value={folder} placeholder={example} onChange={(e) => setFolder(e.target.value)} />
          <button type="button" className="btn btn-sm" disabled={busy || step === 'adding' || v.state === 'preparing' || !folder.trim()} onClick={() => add(folder)}>
            {state.added ? 'Update in Plex' : 'Add to Plex'}
          </button>
        </span>
      </li>
    </ol>
  );
}

export function InPlex({ v, plex, origin, auth }) {
  const { state, step, off, busy } = plex;
  if (!state) return null;
  if (!state.set_up) return <p className="muted">FansCut can add this movie to your Plex once Plex is connected. <Link to="/settings?section=sources">Connect it in Settings</Link></p>;
  return (
    <div className="virt-plex">
      {step === 'adding' && (
        <div className="virt-status" role="status">
          <Progress value={state.job.progress} />
          <span className="muted">{state.job.message || 'Waiting for the movie to be prepared'}</span>
        </div>
      )}
      {step === 'failed' && <span className="state state-look">{state.job.message}</span>}
      {state.added && step !== 'adding' && (
        <span>
          It is in your Plex library {state.added.library}.
          {step === 'old' && ' Plex still shows an earlier version.'}
        </span>
      )}
      {state.added?.notes?.map((n) => <span key={n} className="muted">{n}</span>)}
      {state.missing.length > 0 || state.shut_out ? <Tools plex={plex} /> : !state.here ? <Elsewhere v={v} plex={plex} origin={origin} auth={auth} /> : (
        <span className="muted">
          {state.drive.on ? `The drive ${state.drive.at} shows your virtual movies to Plex. FansCut turns it on when it starts and off when it stops.`
            : 'Add to Plex turns on a drive with your virtual movies, makes a Plex library for it and gives this one its cover.'}
        </span>
      )}
      {state.drive.on && <div><button type="button" className="btn btn-sm" disabled={busy || step === 'adding'} onClick={off}>Turn the drive off</button></div>}
    </div>
  );
}
