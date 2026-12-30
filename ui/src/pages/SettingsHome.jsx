// /settings: the four things people change. Everything else is one link away, at
// /settings?section=…, which is also where older links go.
import { Link, useLocation, useSearchParams } from 'react-router';
import { api } from '../lib/api.js';
import { askTo } from '../lib/agent.js';
import { useAct } from '../lib/hooks.js';
import { useApi } from '../lib/store.js';
import { REPO, starDone } from '../lib/star.js';
import { toast } from '../lib/toast.js';
import { ConnectFilms } from '../components/ConnectFilms.jsx';
import { Top } from '../components/Top.jsx';
import { ErrorBox, Loading } from '../components/ui.jsx';
import { Settings } from './Settings.jsx';
import { allSettings } from './settings/model.js';
import './SettingsHome.css';

function Row({ name, info, children }) {
  return <li><div><b>{name}</b>{info && <span>{info}</span>}</div>{children}</li>;
}

// A link that looks like the row's button; `href` leaves FansCut.
const Go = ({ to, href, children, label, onClick }) => (href
  ? <a className="btn" href={href} target="_blank" rel="noreferrer" aria-label={label} onClick={onClick}>{children}</a>
  : <Link className="btn" to={to} aria-label={label}>{children}</Link>);

const host = (url) => { try { return new URL(url).host; } catch { return url; } };

function Films({ cfg, reload }) {
  const lib = cfg.library || {};
  const folder = lib.movies?.path || lib.folder?.path;
  const on = [
    lib.plex?.url && ['plex', 'Plex', host(lib.plex.url)],
    lib.radarr?.url && ['arr', 'Radarr', host(lib.radarr.url)],
    lib.sonarr?.url && ['arr', 'Sonarr', host(lib.sonarr.url)],
    folder && ['folder', 'A folder', folder],
  ].filter(Boolean);
  const ways = on.map(([way]) => way);
  const added = (where) => { toast(`FansCut reads ${where} now`); reload(); };
  return (
    <>
      {on.length > 0 && (
        <ul className="set-rows">
          {on.map(([, name, info]) => <Row key={name} name={name} info={info}><Go to="/settings?section=sources" label={`Change ${name}`}>Change</Go></Row>)}
        </ul>
      )}
      {new Set(ways).size < 3 && (
        <section aria-labelledby="set-more">
          <h2 id="set-more">{on.length ? 'Add another place' : 'Where are your films?'}</h2>
          <ConnectFilms onDone={added} without={ways} />
        </section>
      )}
    </>
  );
}

function Making({ cfg, reload }) {
  const { act, busy } = useAct();
  const locked = cfg.env_locked?.includes('ffmpeg.nvenc');
  const card = (on) => act(async () => { await api('/settings', { method: 'PUT', body: { ffmpeg: { nvenc: on } } }); await reload(); },
    on ? 'New movies are made on your graphics card' : 'New movies are made on your processor');
  return (
    <ul className="set-rows">
      <li>
        <label className="set-tick">
          <span><b>Use my graphics card</b><span>{locked ? 'Set by the environment FansCut runs in' : 'Needs an NVIDIA card'}</span></span>
          <input type="checkbox" checked={Boolean(cfg.ffmpeg?.nvenc)} disabled={busy || locked} onChange={(e) => card(e.target.checked)} />
        </label>
      </li>
      <Row name="Save movies in" info={cfg.paths?.output_dir || 'FansCut’s own folder'}><Go to="/settings?section=output" label="Change where movies are saved">Change</Go></Row>
      <Row name="What Plex gets"><Go to="/settings?section=plex-out" label="Change what Plex gets">Change</Go></Row>
    </ul>
  );
}

function Ai() {
  const { model } = useApi('/settings', { quiet: true }).data?.ai || {};
  return (
    <ul className="set-rows">
      <Row name="Claude Code or Codex"><Go to={askTo()} label="Get the text for your agent">Get the text</Go></Row>
      <Row name="AI inside FansCut" info={model || 'Your Claude or ChatGPT login, a key, or a model on your computer'}><Go to="/settings?section=ai" label={`${model ? 'Change' : 'Set up'} the AI inside FansCut`}>{model ? 'Change' : 'Set it up'}</Go></Row>
    </ul>
  );
}

function About() {
  const { version } = useApi('/status', { quiet: true }).data || {};
  const update = useApi('/update', { quiet: true }).data;
  return (
    <ul className="set-rows">
      {update?.newer && (
        <Row name={`FansCut ${update.latest} is out`} info={update.docker ? 'Run docker compose pull, then docker compose up -d' : 'Your films, cuts and settings stay as they are'}>
          <Go href={update.url} label={`${update.docker ? 'See what’s new in' : 'Get'} FansCut ${update.latest}`}>{update.docker ? 'What’s new' : 'Get it'}</Go>
        </Row>
      )}
      <Row name={`FansCut ${version || ''}`} info={update?.newer ? 'The one you have' : undefined}><Go href={`${REPO}/releases`}>What’s new</Go></Row>
      <Row name="Like it?" info="A star helps other people find FansCut"><Go href={REPO} onClick={starDone}>Star on GitHub</Go></Row>
      <Row name="Something’s broken"><Go href={`${REPO}/issues`}>Report it</Go></Row>
      <Row name="Your own scripts"><Go href="/docs">API docs</Go></Row>
    </ul>
  );
}

const TABS = [['films', 'Films'], ['making', 'Making'], ['ai', 'AI'], ['about', 'About']];
const tabsOf = (part) => [...TABS.map(([id, name]) => [name, id === 'films' ? '/settings' : `/settings?part=${id}`, part === id]),
  ['All', '/settings?section=general', part === 'all']];

function SettingsHome() {
  const [params] = useSearchParams();
  const q = useApi('/settings');
  const part = TABS.some(([id]) => id === params.get('part')) ? params.get('part') : 'films';
  return (
    <div className="page set-home">
      <Top name="Settings" tabs={tabsOf(part)} />
      {!q.data ? (q.error ? <ErrorBox error={q.error} onRetry={q.reload} /> : <Loading />) : (
        <div className="set-part">
          {part === 'films' && <Films cfg={q.data} reload={q.reload} />}
          {part === 'making' && <Making cfg={q.data} reload={q.reload} />}
          {part === 'ai' && <Ai />}
          {part === 'about' && <About />}
        </div>
      )}
    </div>
  );
}

export function SettingsPage() {
  return allSettings(useLocation()) ? <Settings top={<Top name="Settings" tabs={tabsOf('all')} />} /> : <SettingsHome />;
}
