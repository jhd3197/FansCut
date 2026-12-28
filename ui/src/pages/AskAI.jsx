// "Make a cut with your AI agent" (/ask-ai): choose what and from which film, then copy the
// prompt. The agent does the rest through this FansCut and comes back with a link to the cut.
import { useRef, useState } from 'react';
import { useSearchParams } from 'react-router';
import { IDEAS, agentPrompt } from '../lib/agent.js';
import { useCrumbRoot, usePageTitle } from '../lib/hooks.js';
import { useApi } from '../lib/store.js';
import { PageTitle } from '../components/Info.jsx';
import { Crumbs } from '../components/kit.jsx';
import './AskAI.css';

const TITLE = 'Make a cut with your AI agent';

export function AskAI() {
  const [params] = useSearchParams();
  const crumb = useCrumbRoot();
  const cutId = params.get('cut');
  const [idea, setIdea] = useState(params.get('idea') || 'teaser');
  const [key, setKey] = useState(params.get('film') || '');
  const [done, setDone] = useState('');
  const box = useRef(null);
  const films = (useApi('/library/movies', { quiet: true }).data?.movies || []).filter((m) => m.on_disk);
  const cut = (useApi(cutId ? '/cuts' : null, { quiet: true }).data?.cuts || []).find((c) => c.id === cutId) || null;
  const locked = useApi('/auth/status', { quiet: true }).data?.auth === 'api_key';
  usePageTitle(TITLE);
  const prompt = agentPrompt({ at: window.location.origin, idea, cut, film: films.find((m) => m.key === key), locked });

  const copy = async () => {
    try { await navigator.clipboard.writeText(prompt); setDone('Copied'); }
    catch { box.current.focus(); box.current.select(); setDone('Selected. Copy it with your keyboard'); } // no clipboard on plain http
    setTimeout(() => setDone(''), 2500);
  };

  return (
    <div className="page ask">
      <Crumbs items={[crumb.root, [TITLE]]} />
      <PageTitle info="Any agent that runs on a computer which can open this page will do. An AI website can’t reach your FansCut.">{TITLE}</PageTitle>
      <fieldset className="ask-ideas">
        <legend className="lab">What should it make?</legend>
        {IDEAS.map((x) => (
          <label key={x.id} className="choice">
            <input type="radio" name="idea" checked={idea === x.id} onChange={() => setIdea(x.id)} />
            <span className="stack" style={{ gap: 2 }}><b>{x.label}</b><span className="muted tiny">{x.note}</span></span>
          </label>
        ))}
      </fieldset>
      {cut ? <p className="ask-from">From your cut <b>{cut.title}</b></p> : (
        <label className="field">Film
          <select className="input" value={key} onChange={(e) => setKey(e.target.value)}>
            <option value="">Let it ask me</option>
            {films.map((m) => <option key={m.key} value={m.key}>{m.title}{m.year ? ` (${m.year})` : ''}{m.edition ? `, ${m.edition}` : ''}</option>)}
          </select>
        </label>
      )}
      <div className="ask-prompt">
        <label className="lab" htmlFor="ask-prompt">Paste this into Claude Code, Codex or another agent</label>
        <textarea id="ask-prompt" ref={box} readOnly rows={prompt.split('\n').length + 1} value={prompt} />
        <div className="row wrap">
          <button type="button" className="btn btn-primary" onClick={copy}>Copy the prompt</button>
          <span role="status" className="muted tiny">{done}</span>
        </div>
      </div>
      <p className="ask-next">
        It looks through the film, makes the cut and gives you a link to watch it here. It asks you before it builds
        or shares anything, and your films stay as they are. <a href="/agent.md" target="_blank" rel="noreferrer">What the agent is told</a>
      </p>
    </div>
  );
}
