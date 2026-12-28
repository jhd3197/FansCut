// The pieces of the settings page that are more than one field: caches, Plex
// sign-in, schedules, notification targets, the webhook URL and the tag lists.
// They sit inside the kit's SettingsSection / Field rows and use its classes.
import { useState } from 'react';
import { Field, SettingsCard, ToggleSwitch } from '@marcarr/settings-kit';
import { api } from '../../lib/api.js';
import { useAct } from '../../lib/hooks.js';
import { useApi } from '../../lib/store.js';
import { GetProgram, usePrograms } from '../../components/Tools.jsx';
import { ErrorBox, Loading } from '../../components/ui.jsx';
import { EditTag } from '../../components/v2.jsx';
import { tagName, toggleIn } from './model.js';

const mb = (b) => (b >= 1048576 ? `${(b / 1048576).toFixed(1)} MB` : `${Math.round(b / 1024)} KB`);
const cap = (s) => s.charAt(0).toUpperCase() + s.slice(1);

/** The kit's bare switch, without a label column (for rows that carry their own). */
export function Toggle({ on, onChange, label, disabled }) {
  return <ToggleSwitch on={!!on} onChange={onChange} aria-label={label} disabled={disabled} />;
}

// Cache sizes and hit counts, each with a clear button.
export function CachePanel() {
  const c = useApi('/system/cache');
  const { act, busy } = useAct();
  const clear = (name) => act(() => api(`/system/cache/${name}/clear`, { method: 'POST' })).then(c.reload);
  if (!c.data) return <Field label="Caches"><Loading /></Field>;
  const { art, library, http } = c.data;
  const rows = [
    ['art', 'Posters and backdrops', `${art.images} images · ${mb(art.bytes)} of ${mb(art.max_bytes)} · ${art.counts.hit} hits, ${art.counts.miss} fetched, ${art.counts.error} failed`],
    ['library', 'Library listings', `${library.entries} lists · ${library.hits} hits, ${library.stale} served while refreshing, ${library.failures} failures`],
    ['http', 'Catalogue lookups', `${http.rows} replies · ${mb(http.bytes)}`],
  ];
  return rows.map(([name, label, detail]) => (
    <Field key={name} label={label}>
      <span className="msk-hint" style={{ flex: '1 1 260px' }}>{detail}</span>
      <button className="msk-btn msk-sm" type="button" disabled={busy} onClick={() => clear(name)}
        aria-label={`Clear ${label.toLowerCase()}`}>Clear</button>
    </Field>
  ));
}

// The programs FansCut runs: where each one is, or a button that gets it.
export function ProgramRows() {
  const { programs, get, busy, error, reload } = usePrograms();
  if (!programs) return error ? <ErrorBox error={error} onRetry={reload} /> : <Loading what="Looking for them" />;
  return programs.map((p) => (
    <Field key={p.id} label={p.name} top>
      <div className="fcs-program">
        <span>{p.about}</span>
        {p.found && <span className={p.restart ? 'state state-look' : 'state state-ready'}>{p.restart ? 'Restart this computer to use it' : p.ours ? 'Ready, downloaded by FansCut' : 'Ready'}</span>}
        {p.found && p.at && <span className="tool-at">{p.at}</span>}
        {!p.found && <GetProgram p={p} get={get} busy={busy} />}
      </div>
    </Field>
  ));
}

// Sign in with Plex: open plex.tv to approve, then FansCut saves the token.
export function PlexSignIn({ onDone }) {
  const [state, setState] = useState(null);
  const start = async () => {
    try {
      const pin = await api('/plex/pin', { method: 'POST' });
      window.open(pin.auth_url, '_blank', 'noopener');
      setState({ text: 'Approve FansCut in the Plex tab that opened…' });
      for (let i = 0; i < 90; i += 1) {
        await new Promise((r) => setTimeout(r, 2000));
        const r = await api(`/plex/pin/${pin.id}`, { method: 'POST', body: {} });
        if (r.done) {
          setState({ ok: true, text: `Signed in${r.url ? `; using ${r.url}` : ''}.` });
          onDone(r);
          return;
        }
      }
      setState({ ok: false, text: 'Timed out waiting for Plex. Try again.' });
    } catch (e) {
      setState({ ok: false, text: e.message });
    }
  };
  return (
    <>
      <button className="msk-btn msk-sm" type="button" onClick={start}>Sign in with Plex</button>
      {state && (
        <span role="status" className="msk-status" style={{ color: state.ok === false ? 'var(--bad)' : undefined }}>
          {state.ok != null && <span className={state.ok ? 'msk-dot msk-dot-ok' : 'msk-dot msk-dot-bad'} />}
          {state.text}
        </span>
      )}
    </>
  );
}

// Scheduled tasks: when each runs, run it now, change its cron. Saved as you go.
export function Schedules() {
  const q = useApi('/schedules');
  const { act, busy } = useAct();
  const [edit, setEdit] = useState({});
  if (!q.data) return null;
  const save = (name) => act(() => api(`/schedules/${name}`, { method: 'PUT', body: { cron: edit[name] ?? '' } }), 'Schedule saved')
    .then(() => setEdit((e) => { const n = { ...e }; delete n[name]; return n; }));
  return q.data.map((t) => (
    <Field key={t.name} label={t.description} hint={(
      <>
        {t.when}{t.next_run ? ` · next ${t.next_run.replace('T', ' ')}` : ''}
        {t.last_run ? ` · last ${t.last_run.replace('T', ' ')}` : ''}
        {t.last_error ? <span style={{ color: 'var(--bad)' }}> · failed: {t.last_error}</span> : null}
      </>
    )}>
      <input className="msk-input msk-mono" style={{ width: 150, flex: '0 0 150px' }} aria-label={`${t.name} schedule`} placeholder="off"
        value={edit[t.name] ?? t.cron} onChange={(e) => setEdit((x) => ({ ...x, [t.name]: e.target.value }))} />
      {edit[t.name] != null && edit[t.name] !== t.cron && (
        <button className="msk-btn msk-sm msk-pri" type="button" disabled={busy} onClick={() => save(t.name)}>Save</button>
      )}
      {t.running
        ? <button className="msk-btn msk-sm" type="button" onClick={() => act(() => api(`/schedules/${t.name}/cancel`, { method: 'POST' }))}>Stop</button>
        : <button className="msk-btn msk-sm" type="button" disabled={busy} onClick={() => act(() => api(`/schedules/${t.name}/run`, { method: 'POST' }), 'Started')}>Run now</button>}
    </Field>
  ));
}

// Where to send "job done / failed" messages. Saved with the rest of the settings.
export function NotifyTargets({ value, onChange }) {
  const list = value || [];
  const set = (i, k, v) => onChange(list.map((t, j) => (j === i ? { ...t, [k]: v } : t)));
  const flip = (i, t, ev, on) => set(i, 'events', on ? [...t.events, ev] : t.events.filter((x) => x !== ev));
  return (
    <>
      {list.length === 0 && <Field label="Targets"><span className="msk-hint">None yet.</span></Field>}
      {list.map((t, i) => (
        <Field key={i} label={`Target ${i + 1}`}>
          <input className="msk-input msk-mono" style={{ flex: '1 1 260px', width: 'auto' }} aria-label="Notification URL" placeholder="https://ntfy.sh/my-topic"
            value={t.url} onChange={(e) => set(i, 'url', e.target.value)} />
          <select className="msk-select" aria-label="Format" value={t.format} onChange={(e) => set(i, 'format', e.target.value)}>
            <option value="json">JSON webhook</option><option value="discord">Discord</option><option value="ntfy">ntfy</option>
          </select>
          <label className="fcs-check"><input type="checkbox" checked={t.events.includes('done')}
            onChange={(e) => flip(i, t, 'done', e.target.checked)} /> done</label>
          <label className="fcs-check"><input type="checkbox" checked={t.events.includes('failed')}
            onChange={(e) => flip(i, t, 'failed', e.target.checked)} /> failed</label>
          <button className="msk-btn msk-sm" type="button" aria-label="Remove" onClick={() => onChange(list.filter((_, j) => j !== i))}>Remove</button>
        </Field>
      ))}
      <Field label="">
        <button className="msk-btn msk-sm" type="button" onClick={() => onChange([...list, { url: '', format: 'json', events: ['done', 'failed'] }])}>Add a target</button>
      </Field>
    </>
  );
}

// The Sonarr webhook URL with FansCut's API key in it (a new key: Access).
export function WebhookUrl() {
  const key = useApi('/auth/key', { quiet: true });
  const [shown, setShown] = useState(false);
  const k = key.data?.api_key;
  if (!k) return <span className="msk-hint">Only an admin can see the webhook URL.</span>;
  const url = `${window.location.origin}/api/webhooks/sonarr?apikey=${shown ? k : '•'.repeat(12)}`;
  return (
    <>
      <code className="msk-mono" style={{ flex: '1 1 280px', minWidth: 0, overflowWrap: 'anywhere', fontSize: 12.5 }}>{url}</code>
      <button type="button" className="msk-btn msk-sm" onClick={() => setShown((v) => !v)}>{shown ? 'Hide' : 'Show'}</button>
    </>
  );
}

const DETECT = [['auto', 'Found automatically'], ['ai', 'Checked by AI'], ['person', 'Needs a person']];
const EXTEND = [
  ['none', 'Don’t extend'],
  ['ambient', 'Add ambient and establishing shots'],
  ['filler', 'Also add filler from the same franchise'],
];

// The occasion tags: pick one to see what it looks and listens for, and whether it is searched closely.
function OccasionBox({ tags, on, onToggle, closely, setClosely }) {
  const [pick, setPick] = useState(null);
  const sel = tags.find((t) => t.id === pick) || tags[0];
  if (!sel) return null;
  const close = closely.includes(sel.id);
  const nClose = tags.filter((t) => closely.includes(t.id)).length;
  const looks = sel.cues?.see?.length ? `${cap(sel.cues.see.join(', '))}.` : sel.hint;
  return (
    <SettingsCard className="fcs-occ">
      <section aria-label="Occasion tags">
        <Field label={<span className="fcs-group-head"><Toggle on={on} onChange={onToggle} label="Use Occasion tags when analysing films" /> Occasion</span>}>
          <span className="msk-hint msk-mono">{tags.length} tags · {nClose} searched closely</span>
        </Field>
        <div className={`fcs-occ-body${on ? '' : ' is-off'}`}>
          <div className="fcs-chips">
            {tags.map((t) => (
              <button key={t.id} type="button" className={`fcs-tg${t.id === sel.id ? ' is-on' : ''}`} aria-pressed={t.id === sel.id}
                onClick={() => setPick(t.id)}>
                {closely.includes(t.id) && <span className="fcs-close-dot" aria-label="searched closely" />}
                {tagName(t)}
              </button>
            ))}
            <span className="fcs-legend"><span className="fcs-close-dot" aria-hidden="true" />searched closely</span>
          </div>
          <div className="fcs-occ-pick">
            <div className="fcs-occ-name">{tagName(sel)}</div>
            {looks && <div><div className="fcs-lab">Looks for</div><div className="msk-hint">{looks}</div></div>}
            {sel.cues?.hear?.length > 0 && (
              <div>
                <div className="fcs-lab">Listens for</div>
                <div className="fcs-hears">{sel.cues.hear.map((w) => <span key={w} className="msk-mono">{w}</span>)}</div>
              </div>
            )}
            <div className="fcs-line">
              <Toggle on={close} disabled={!on} label="Search closely"
                onChange={(v) => setClosely(v ? [...new Set([...closely, sel.id])] : closely.filter((x) => x !== sel.id))} />
              <span>Search closely</span>
            </div>
          </div>
        </div>
      </section>
    </SettingsCard>
  );
}

/** Which tag families analysis uses, FansCut's own tags, and how tags shape cuts. */
export function TagsBody({ get, put }) {
  const vocab = useApi('/scenes/vocab', { quiet: true });
  const [draft, setDraft] = useState('');
  const v = vocab.data;
  const off = get('scenes.families_off') || [];
  const custom = get('scenes.custom_tags') || [];
  const closely = get('scenes.search_closely') ?? [];
  const auto = get('scenes.auto_accept') ?? 0.75;
  const add = () => {
    const t = draft.trim();
    if (!t) return;
    if (!custom.includes(t)) put('scenes.custom_tags', [...custom, t]);
    setDraft('');
  };
  const family = (f) => (v?.tags || []).filter((t) => t.family === f);
  const flip = (f) => (on) => put('scenes.families_off', toggleIn(off, f, on));
  return (
    <>
      <Field label="AI moments" htmlFor="set-auto-accept" hint="This sure or more: a tag straight away, marked AI. Below: a proposal.">
        <input id="set-auto-accept" type="range" min="50" max="100" step="5" className="fcs-range"
          value={Math.round(auto * 100)} onChange={(e) => put('scenes.auto_accept', Number(e.target.value) / 100)} />
        <output className="msk-mono" htmlFor="set-auto-accept">{auto >= 1 ? 'Never' : `${Math.round(auto * 100)}%`}</output>
      </Field>
      <Field label="Signals" hint="Faces, shots, brightness and sound. Used to pick posters and extend cuts; never shown as tags.">
        <Toggle on={!!get('scenes.signals')} onChange={(x) => put('scenes.signals', x)} label="Measure signals after indexing a film" />
        <span className="msk-hint">Measure signals after indexing a film</span>
      </Field>
      <Field label="Extending cuts" top>
        <div role="radiogroup" aria-label="Extending cuts" className="fcs-radios">
          {EXTEND.map(([x, label]) => {
            const on = (get('scenes.extend') ?? 'ambient') === x;
            return (
              <label key={x} className="fcs-check">
                <input type="radio" name="extending-cuts" checked={on} onChange={() => put('scenes.extend', x)} /> {label}
              </label>
            );
          })}
        </div>
      </Field>
      <Field label="Your own tags" htmlFor="set-custom-tag" hint="Kept on this server, never shared.">
        {custom.length > 0 && (
          <span className="tags-row" style={{ flex: '1 1 100%' }}>
            {custom.map((t) => <EditTag key={t} name={t} onRemove={() => put('scenes.custom_tags', custom.filter((x) => x !== t))} />)}
          </span>
        )}
        <input id="set-custom-tag" className="msk-input" placeholder="great hall" maxLength={60} style={{ flex: '1 1 200px', width: 'auto' }}
          value={draft} onChange={(e) => setDraft(e.target.value)}
          onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); add(); } }} />
        <button className="msk-btn msk-sm" type="button" onClick={add} disabled={!draft.trim()}>Add</button>
      </Field>

      {!v && !vocab.loading && <p className="msk-hint">The tag list is not available.</p>}
      {!v && vocab.loading && <Loading />}
      {v && (v.families || []).includes('occasion') && (
        <OccasionBox tags={family('occasion')} on={!off.includes('occasion')} onToggle={flip('occasion')}
          closely={closely} setClosely={(x) => put('scenes.search_closely', x)} />
      )}
      {v && (
        <SettingsCard>
          <section aria-label="Tag groups">
            {(v.families || []).filter((f) => f !== 'occasion').map((f) => {
              const on = !off.includes(f);
              const ts = family(f);
              return (
                <Field key={f} top label={(
                  <span className="fcs-group-head">
                    <Toggle on={on} onChange={flip(f)} label={`Use ${cap(f)} tags when analysing films`} />
                    {cap(f)} <span className="msk-hint msk-mono">{ts.length}</span>
                  </span>
                )}>
                  <div className={`fcs-chips${on ? '' : ' is-off'}`}>
                    {ts.map((t) => <span key={t.id} className="fcs-tg" title={t.hint}>{tagName(t)}</span>)}
                  </div>
                </Field>
              );
            })}
          </section>
        </SettingsCard>
      )}
      {v && (v.cut_tags || []).length > 0 && (
        <section aria-labelledby="tags-made">
          <h3 id="tags-made" className="fcs-h3">Tags FansCut makes itself</h3>
          <SettingsCard>
            {DETECT.map(([d, label]) => {
              const ts = (v.cut_tags || []).filter((t) => t.detect === d);
              if (!ts.length) return null;
              return (
                <Field key={d} label={label} top>
                  <div className="fcs-made">
                    {ts.map((t) => (
                      <div key={t.id}>
                        <span className="fcs-tg" title={t.hint}>{tagName(t)}</span>
                        {t.how && <span className="msk-hint"> {cap(t.how)}.</span>}
                      </div>
                    ))}
                  </div>
                </Field>
              );
            })}
          </SettingsCard>
        </section>
      )}
    </>
  );
}

/** Compare the running version to the latest GitHub release. */
/** Check GitHub Releases for the latest tag. Used by AboutPanel's Updates row. */
export function useCheckUpdates(version) {
  const [state, setState] = useState(null);
  const [busy, setBusy] = useState(false);
  const check = async () => {
    setBusy(true);
    setState(null);
    try {
      const r = await fetch('https://api.github.com/repos/jhd3197/FansCut/releases/latest');
      if (!r.ok) throw new Error('Could not reach GitHub');
      const latest = await r.json();
      const tag = String(latest.tag_name || '').replace(/^v/, '');
      const running = String(version || '').replace(/[.]dev\d+$/, '');
      if (!tag) throw new Error('No latest release');
      if (tag === running) setState({ ok: true, text: `You are on the latest release (v${tag}).` });
      else setState({ ok: true, text: `Latest release is v${tag}. This build is ${version || 'unknown'}.` });
    } catch (e) {
      setState({ ok: false, text: e.message });
    } finally {
      setBusy(false);
    }
  };
  return { state, busy, check };
}
