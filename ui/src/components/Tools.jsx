// Programs of others that FansCut runs and can get by itself: a button for one that is missing,
// and how far it is. FFmpeg, rclone and WinFsp come from /api/programs; the tools for a better
// picture (VirtualPicture.jsx) use the same button.
import { useEffect } from 'react';
import { api } from '../lib/api.js';
import { useAct, usePoll } from '../lib/hooks.js';
import { useApi } from '../lib/store.js';
import { fmtBytes } from '../lib/virtual.js';
import { Copy } from './Copy.jsx';
import { Info } from './Info.jsx';
import { enc } from './kit.jsx';
import { ErrorBox, Progress } from './ui.jsx';
import './Tools.css';

export const going = (tool) => ['queued', 'running'].includes(tool.job?.status);

/** The button, or how far it is once it was pressed, and why it did not work out. */
export function Get({ tool, get, busy, className = 'btn' }) {
  const link = <a href={tool.home} target="_blank" rel="noreferrer">{tool.name}</a>;
  return (
    <>
      {going(tool) && <span className="tool-go" role="status"><Progress value={tool.job.progress} /><span className="tiny muted">{tool.job.message || 'Waiting to start'}</span></span>}
      {!going(tool) && tool.auto && !tool.why && (
        <span className="row">
          <button type="button" className={className} disabled={busy} onClick={() => get(tool.id)} aria-label={`Get it, ${fmtBytes(tool.size)}: ${tool.name}`}>Get it, {fmtBytes(tool.size)}</button>
          <Info about={tool.name}>{tool.asks
            ? <>FansCut downloads {link} from its makers and Windows installs it. {tool.terms}. You need it only once.</>
            : <>FansCut downloads {link} from its makers and keeps it in its own folder. {tool.terms}. You need it only once.</>}</Info>
        </span>
      )}
      {tool.job?.status === 'failed' && <span className="state state-look">{tool.job.message}</span>}
      {tool.why && <span className="state state-look">{tool.why}</span>}
    </>
  );
}

/** What FansCut uses on this computer: { programs, get, reload, busy }; programs is null at first. */
export function usePrograms() {
  const q = useApi('/programs');
  const { act, busy } = useAct();
  const programs = q.data?.programs || null;
  usePoll(q.reload, 1000, !!programs?.some(going));
  const get = (id) => act(async () => { await api(`/programs/${enc(id)}`, { method: 'POST' }); await q.reload(); });
  return { programs, get, busy, error: q.error, reload: q.reload };
}

/** One that is missing: the button, or the way by hand where there is none or it failed. */
export function GetProgram({ p, get, busy, className }) {
  const hand = !p.auto || p.job?.status === 'failed';
  return (
    <div className="tool-get">
      <Get tool={p} get={get} busy={busy} className={className} />
      {p.asks && p.auto && !p.job && <span className="tiny muted">Windows will ask for your permission, on the computer that runs FansCut.</span>}
      {hand && !p.why && p.command && <span className="tiny muted">{p.auto ? 'Or install it yourself with this command' : 'Install it with this command'}{p.id === 'ffmpeg' ? ', then start FansCut again:' : ':'}<Copy label={`the command that installs ${p.name}`} text={p.command} /></span>}
      {hand && !p.why && !p.command && <a className="btn btn-sm" href={p.home} target="_blank" rel="noreferrer">Open the page of {p.name}</a>}
    </div>
  );
}

/** Those of `ids` that are missing, each with its button. `onDone` once all of them are there. */
export function MissingPrograms({ ids, onDone }) {
  const { programs, get, busy, error, reload } = usePrograms();
  const asked = programs?.filter((p) => ids.includes(p.id)) || [];
  const missing = asked.filter((p) => !p.found);
  const done = asked.length > 0 && !missing.length;
  useEffect(() => { if (done) onDone(); }, [done]); // eslint-disable-line react-hooks/exhaustive-deps -- once, when the last one is there
  if (error) return <ErrorBox error={error} onRetry={reload} />;
  if (!missing.length) return null;
  const hand = missing.some((p) => !p.auto || p.job?.status === 'failed');
  return (
    <>
      <ul className="tool-list">
        {missing.map((p) => (
          <li key={p.id} className="tool">
            <span className="tool-name"><b>{p.name}</b><span className="muted">{p.about}</span></span>
            <GetProgram p={p} get={get} busy={busy} />
          </li>
        ))}
      </ul>
      {hand && <div><button type="button" className="btn btn-sm" disabled={busy} onClick={() => { reload(); onDone(); }}>I installed {missing.length === 1 ? 'it' : 'them'}</button></div>}
    </>
  );
}
