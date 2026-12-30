// Where the films are: Plex, Radarr or Sonarr, or a folder. Asked on the first page and in
// Settings. FansCut looks on its own computer first and only asks for what it can't find.
import { useState } from 'react';
import { api } from '../lib/api.js';
import './ConnectFilms.css';

const put = (library) => api('/settings', { method: 'PUT', body: { library } });

async function works(service, body) {
  const r = await api(`/settings/test/${service}`, { method: 'POST', body, read: true });
  if (!r.ok) throw new Error(r.message === 'could not connect' ? 'Nothing answers there. Check the address and try again.' : r.message);
}

function Text({ id, label, ...rest }) {
  return (
    <div className="conn-text">
      <label htmlFor={id}>{label}</label>
      <input id={id} autoComplete="off" spellCheck="false" required {...rest} />
    </div>
  );
}

// Signing in at plex.tv gives FansCut the token and the server's address. A server that plex.tv
// doesn't know the address of is asked for it here.
function PlexForm({ run, busy, onDone }) {
  const [far, setFar] = useState(false);
  const [waiting, setWaiting] = useState(false);
  const signIn = () => run(async () => {
    const pin = await api('/plex/pin', { method: 'POST' });
    window.open(pin.auth_url, '_blank', 'noopener');
    setWaiting(true);
    try {
      for (let i = 0; i < 90; i += 1) {
        await new Promise((r) => { setTimeout(r, 2000); });
        const r = await api(`/plex/pin/${pin.id}`, { method: 'POST', body: {} });
        if (r.done && r.url) { onDone('Plex'); return; }
        if (r.done) { setFar(true); return; }
      }
      throw new Error('Plex never heard back. Try again.');
    } finally {
      setWaiting(false);
    }
  });
  const save = (e) => {
    e.preventDefault();
    const url = new FormData(e.currentTarget).get('url').trim();
    run(async () => { await works('plex', { url }); await put({ plex: { url } }); onDone('Plex'); });
  };
  if (far) {
    return (
      <form className="conn-form" onSubmit={save}>
        <Text id="conn-plex" name="url" type="url" label="The address of your Plex" placeholder="http://192.168.1.20:32400" />
        <button type="submit" className="cta" disabled={busy}>Use this Plex</button>
      </form>
    );
  }
  return (
    <div className="conn-form">
      <p>{waiting ? 'Say yes to FansCut in the tab that opened. This page goes on by itself.' : 'Plex isn’t on this computer. Sign in, and Plex tells FansCut where it is.'}</p>
      <button type="button" className="cta" disabled={busy} onClick={signIn}>{waiting ? 'Waiting for Plex' : 'Sign in with Plex'}</button>
    </div>
  );
}

const ARR = { radarr: ['Radarr', '7878'], sonarr: ['Sonarr', '8989'] };

function ArrForm({ run, busy, onDone }) {
  const [app, setApp] = useState('radarr');
  const [name, port] = ARR[app];
  const save = (e) => {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    const body = { url: f.get('url').trim(), api_key: f.get('key').trim() };
    run(async () => { await works(app, body); await put({ [app]: body }); onDone(name); });
  };
  return (
    <form className="conn-form" onSubmit={save}>
      <p>Neither is on this computer. Say where it is.</p>
      <fieldset>
        <legend className="sr-only">Which one</legend>
        {Object.entries(ARR).map(([k, [label]]) => (
          <label key={k}><input type="radio" name="app" checked={app === k} onChange={() => setApp(k)} />{label}</label>
        ))}
      </fieldset>
      <Text id="conn-arr" name="url" type="url" label={`The address of ${name}`} placeholder={`http://192.168.1.20:${port}`} />
      <Text id="conn-key" name="key" type="password" label={`Its API key, in ${name} under Settings, General`} />
      <button type="submit" className="cta" disabled={busy}>Use this {name}</button>
    </form>
  );
}

function FolderForm({ run, busy, onDone }) {
  const save = (e) => {
    e.preventDefault();
    const path = new FormData(e.currentTarget).get('path').trim();
    run(async () => {
      const r = await api('/settings/test/folder', { method: 'POST', body: { path }, read: true });
      if (!r.ok) throw new Error(r.message === 'not a folder' ? 'There is no such folder on this computer.' : 'Write the whole path, for example D:\\Movies');
      await put({ movies: { path } });
      onDone('your folder');
    });
  };
  return (
    <form className="conn-form" onSubmit={save}>
      <Text id="conn-dir" name="path" label="The folder with your films, one folder per film" placeholder="D:\Movies" />
      <button type="submit" className="cta" disabled={busy}>Use this folder</button>
    </form>
  );
}

const WAYS = [
  ['plex', 'In Plex', 'FansCut looks for it first', PlexForm],
  ['arr', 'In Radarr or Sonarr', 'FansCut looks for them first', ArrForm],
  ['folder', 'In a folder', 'You say which one', FolderForm],
];

// `onDone(where)`: films can be read from there now. `without`: ways that are set up already.
export function ConnectFilms({ onDone, without = [] }) {
  const [open, setOpen] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const run = async (fn) => {
    setBusy(true);
    setError('');
    try { await fn(); } catch (e) { setError(e.message); } finally { setBusy(false); }
  };
  const pick = (id) => {
    if (open === id) { setOpen(''); setError(''); return; }
    if (id === 'folder') { setOpen(id); setError(''); return; }
    run(async () => {
      const { found } = await api('/settings/detect', { method: 'POST' });
      const there = found.find((f) => (id === 'plex' ? f.service === 'plex' : f.service !== 'plex'));
      if (there) onDone(there.service.replace(/^./, (c) => c.toUpperCase()));
      else setOpen(id);
    });
  };
  return (
    <div className="conn">
      {WAYS.filter(([id]) => !without.includes(id)).map(([id, name, note, Form]) => (
        <div key={id}>
          <button type="button" className="conn-pick" aria-expanded={open === id} disabled={busy && open !== id} onClick={() => pick(id)}>
            <b>{name}</b><span>{note}</span>
          </button>
          {open === id && <Form run={run} busy={busy} onDone={onDone} />}
        </div>
      ))}
      <p className="conn-error" role="alert">{error}</p>
    </div>
  );
}
