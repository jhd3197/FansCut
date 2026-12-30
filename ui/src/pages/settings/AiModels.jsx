// Settings, AI: pick a model from what this computer and the saved keys can use (Prompture asks
// the providers), and one key per provider. A key counts before it is saved.
import { useCallback, useEffect, useId, useMemo, useRef, useState } from 'react';
import { Field, SecretField } from '@marcarr/settings-kit';
import { api } from '../../lib/api.js';

const NAMES = { claude: 'Anthropic (Claude)', openai: 'OpenAI', google: 'Google (Gemini)', openrouter: 'OpenRouter', grok: 'xAI (Grok)', groq: 'Groq', moonshot: 'Moonshot (Kimi)', modelscope: 'ModelScope', zhipu: 'Zhipu (GLM)' };
const FIRST = ['claude', 'openai', 'google', 'openrouter'];
const LOGINS = ['claude-code', 'codex'];
const nameOf = (id) => NAMES[id] || id;
const rank = (id) => (FIRST.includes(id) ? FIRST.indexOf(id) : FIRST.length);

const cost = (m, provider) => {
  if (LOGINS.includes(provider)) return 'Your login';
  if (['ollama', 'lmstudio'].includes(provider)) return 'On your computer';
  return m.input_price == null ? '' : `$${m.input_price} in, $${m.output_price} out`;
};

// Every word typed is in the model's name, or starts the provider's ("llama" isn't all of Ollama).
export function matching(providers, typed, pictures) {
  const words = typed.toLowerCase().split(/\s+/).filter(Boolean);
  return providers.map((p) => ({
    ...p,
    models: p.models.filter((m) => (!pictures || m.vision !== false) && words.every((w) => m.name.toLowerCase().includes(w) || m.id.toLowerCase().startsWith(w) || p.name.toLowerCase().split(/[\s(]+/).some((x) => x.startsWith(w)))),
  })).filter((p) => p.models.length);
}

function Picker({ label, hint, value, empty, list, loading, pictures, onPick }) {
  const id = useId();
  const [open, setOpen] = useState(false);
  const [typed, setTyped] = useState('');
  const [at, setAt] = useState(0);
  const box = useRef(null);
  const button = useRef(null);
  const groups = useMemo(() => matching(list?.providers || [], typed, pictures), [list, typed, pictures]);
  const ids = groups.flatMap((g) => g.models.map((m) => m.id));
  const own = ids.includes(typed.trim()) ? '' : typed.trim(); // a name on your own server, or one that isn't listed yet
  const flat = [...(empty && !typed ? [''] : []), ...ids, ...(own ? [own] : [])];
  useEffect(() => {
    if (!open) return undefined;
    const away = (e) => { if (!box.current?.contains(e.target)) setOpen(false); };
    document.addEventListener('pointerdown', away);
    return () => document.removeEventListener('pointerdown', away);
  }, [open]);
  useEffect(() => { if (open) document.getElementById(`${id}-${at}`)?.scrollIntoView?.({ block: 'nearest' }); }, [open, at, id]);
  const close = () => { setOpen(false); setTyped(''); setAt(0); button.current?.focus(); };
  const pick = (m) => { onPick(m); close(); };
  const onKey = (e) => {
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); setAt((i) => Math.max(0, Math.min(flat.length - 1, i + (e.key === 'ArrowDown' ? 1 : -1)))); }
    else if (e.key === 'Enter') { e.preventDefault(); if (flat[at] !== undefined) pick(flat[at]); }
    else if (e.key === 'Escape') { e.preventDefault(); close(); }
    else if (e.key === 'Tab') setOpen(false);
  };
  const row = (m, text, end) => {
    const i = flat.indexOf(m);
    return (
      <div key={m || 'none'} id={`${id}-${i}`} role="option" aria-selected={m === value} className={`fcs-model${i === at ? ' is-at' : ''}`}
        onPointerMove={() => setAt(i)} onClick={() => pick(m)}>
        <span>{text}</span>{end && <span>{end}</span>}
      </div>
    );
  };
  return (
    <Field label={label} hint={hint}>
      <div className="fcs-picker" ref={box}>
        <button ref={button} type="button" className="msk-select" aria-haspopup="listbox" aria-expanded={open} aria-label={`${label}: ${value || empty || 'none yet'}`}
          onClick={() => { setOpen(!open); setAt(0); setTyped(''); }}>{value || empty || 'Pick a model'}</button>
        {open && (
          <div className="fcs-models">
            <input className="msk-input" autoFocus role="combobox" aria-expanded="true" aria-controls={`${id}-list`} aria-activedescendant={`${id}-${at}`} aria-label={`Search for a ${label.toLowerCase()}`}
              placeholder="Search" value={typed} onChange={(e) => { setTyped(e.target.value); setAt(0); }} onKeyDown={onKey} />
            <div id={`${id}-list`} role="listbox" aria-label={label}>
              {empty && !typed && row('', empty)}
              {groups.map((g) => (
                <div key={g.id} role="group" aria-label={g.name}>
                  <div className="fcs-maker" aria-hidden="true">{g.name}</div>
                  {g.models.map((m) => row(m.id, m.name, cost(m, g.id)))}
                </div>
              ))}
              {own && row(own, `Use “${own}”`)}
            </div>
            {loading && <p className="msk-hint" role="status">Looking for models</p>}
            {!loading && !groups.length && !own && <p className="msk-hint">None yet. Add a key below, or install Ollama.</p>}
          </div>
        )}
      </div>
    </Field>
  );
}

// `ai`: the AI settings on the page. `reset`: as SecretField takes it.
export function AiModels({ ai, put, reset }) {
  const [list, setList] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [added, setAdded] = useState([]);
  const [tried, setTried] = useState(null); // {busy} or {ok, message}
  const now = useRef(ai);
  useEffect(() => { now.current = ai; }, [ai]);
  const calls = useRef(0);
  const look = useCallback((refresh) => {
    const mine = ++calls.current;
    setLoading(true);
    return api(`/ai/models${refresh ? '?refresh=true' : ''}`, { method: 'POST', body: { ai: now.current } })
      .then((d) => { if (mine === calls.current) { setList(d); setError(''); } }, (e) => { if (mine === calls.current) setError(e.message); })
      .finally(() => { if (mine === calls.current) setLoading(false); });
  }, []);
  // again when a key or the server changes, once the typing stops
  const asks = JSON.stringify([ai.keys, ai.base_url]);
  const first = useRef(true);
  useEffect(() => {
    const t = setTimeout(() => look(false), first.current ? 0 : 700);
    first.current = false;
    return () => clearTimeout(t);
  }, [asks, look]);

  const keys = ai.keys || {};
  const takers = (list?.keys || []).map((k) => k.provider);
  const shown = [...new Set([...Object.keys(keys).filter((k) => keys[k]), ...added])].sort((a, b) => rank(a) - rank(b));
  const more = takers.filter((k) => !shown.includes(k)).sort((a, b) => rank(a) - rank(b) || a.localeCompare(b));
  const listed = (id) => list?.providers.find((p) => p.id === id);
  const looks = ai.vision_model || ai.model;
  const blind = LOGINS.includes(looks.split('/')[0]);

  const tryIt = async () => {
    setTried({ busy: true });
    try { setTried(await api('/ai/try', { method: 'POST', body: { ai } })); } catch (e) { setTried({ ok: false, message: e.message }); }
  };
  return (
    <>
      <Picker label="Model" value={ai.model} list={list} loading={loading} onPick={(m) => { put('ai.model', m); setTried(null); }} />
      <Picker label="Model for pictures" value={ai.vision_model} empty="The same one" pictures list={list} loading={loading} onPick={(m) => put('ai.vision_model', m)}
        hint={looks && blind ? 'Your login can’t look at pictures. Pick another one to tag scenes.' : undefined} />
      {ai.model && (
        <Field label="Check">
          <button type="button" className="msk-btn msk-sm" disabled={tried?.busy} onClick={tryIt}>{tried?.busy ? 'Asking' : 'Try it'}</button>
          <span role="status" className={tried && !tried.busy ? (tried.ok ? 'state state-ready' : 'msk-field-error') : ''}>{tried?.message}</span>
        </Field>
      )}
      {shown.map((k) => (
        <SecretField key={k} id={`set-ai.keys.${k}`} label={`${nameOf(k)} key`} aria-label={`${nameOf(k)} key`} reset={reset} value={keys[k] || ''}
          hint={keys[k] && !loading && list ? (listed(k) ? `${listed(k).models.length} models` : 'No models with this key') : undefined}
          onChange={(v) => put('ai.keys', { ...keys, [k]: v })} />
      ))}
      <Field label="Add a key" htmlFor="set-ai-add">
        <select id="set-ai-add" className="msk-select" value="" disabled={!more.length} onChange={(e) => setAdded((xs) => [...xs, e.target.value])}>
          <option value="">Choose who it is from</option>
          {more.map((k) => <option key={k} value={k}>{nameOf(k)}</option>)}
        </select>
        <button type="button" className="msk-btn msk-sm" disabled={loading} onClick={() => look(true)}>{loading ? 'Looking' : 'Look again'}</button>
        {error && <span className="msk-field-error" role="alert">{error}</span>}
      </Field>
    </>
  );
}
