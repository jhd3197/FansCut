// Settings, on Marcarr's shared settings kit (@marcarr/settings-kit) so FansCut,
// Marcarr and Doblarr look like one product: docs/SETTINGS-SPEC.md in the marcarr repo.
// One draft for the whole page; Save sends only the config sections that changed.
// Secrets come back as "••••" and go back unchanged unless a new one was typed
// or Clear set the field to "".
import { useEffect, useRef, useState } from 'react';
import { Link, useLocation, useNavigate } from 'react-router';
import {
  AboutPanel,
  AuthPanel,
  Field,
  MarcarrConnectionPanel,
  NumberField,
  PathField,
  SecretField,
  Segmented,
  SelectField,
  SettingsCard,
  SettingsSection,
  SettingsShell,
  TextField,
  ToggleField,
  UnsavedChangesDialog,
  UrlField,
  sectionFromSearch,
  searchWithSection,
  useDraft,
  useUnsavedGuard,
} from '@marcarr/settings-kit';
import '@marcarr/settings-kit/tokens.css';
import '@marcarr/settings-kit/settings.css';
import './Settings.css';
import { api } from '../lib/api.js';
import { useAct } from '../lib/hooks.js';
import { foundApps } from '../lib/labels.js';
import { toast } from '../lib/toast.js';
import { useApi } from '../lib/store.js';
import { ErrorBox, Loading } from '../components/ui.jsx';
import {
  SECTIONS, connectionTestBody, getPath, moduleRows, pickSection, registrationText, saveBody, setPath, settingsOf,
} from './settings/model.js';
import {
  CachePanel, NotifyTargets, PlexSignIn, ProgramRows, Schedules, TagsBody, WebhookUrl, useCheckUpdates,
} from './settings/parts.jsx';

export { setPath, tagName, toggleIn } from './settings/model.js';

const CODECS = [
  { value: 'auto', label: 'Automatic (HEVC 10-bit for HDR, H.264 otherwise)' },
  { value: 'hevc', label: 'HEVC 10-bit (keeps HDR)' },
  { value: 'h264', label: 'H.264 (plays everywhere, no HDR)' },
];
const PRESETS = ['ultrafast', 'superfast', 'veryfast', 'faster', 'fast', 'medium', 'slow', 'slower', 'veryslow'];
const LAYOUTS = [['frame', 'Frame'], ['strip', 'Strip'], ['grid', 'Grid']];
const STILLS = [['2', '2'], ['4', '4'], ['6', '6']];
const QUALITY = [['low', 'Low'], ['medium', 'Medium'], ['high', 'High']];
const WEIGHTS = [['exposure', 'Exposure'], ['contrast', 'Contrast'], ['color', 'Colour'], ['detail', 'Detail']];
const opts = (xs) => xs.map((x) => ({ value: x, label: x }));

/** How long the process has been running, for AboutPanel's Uptime row. */
function formatUptime(seconds) {
  const s = Math.max(0, Math.round(Number(seconds) || 0));
  if (s < 60) return `${s} s`;
  const m = Math.round(s / 60);
  if (m < 60) return `${m} min`;
  const h = Math.floor(m / 60);
  const rem = m % 60;
  return rem ? `${h} h ${rem} min` : `${h} h`;
}


export function Settings() {
  const loaded = useApi('/settings');
  const status = useApi('/status', { quiet: true });
  const fillers = useApi('/fillers');
  const marcarr = useApi('/settings/marcarr', { quiet: true });
  // useDraft keeps unsaved edits when /settings is refetched with the same values.
  const loadedSettings = loaded.data ? settingsOf(loaded.data) : null;
  const { saved, draft, setDraft, changed, dirty, discard, commit, reset } = useDraft(loadedSettings);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState(null);
  const [restart, setRestart] = useState(null);
  const [tests, setTests] = useState({});
  const { act, busy } = useAct();

  const { search, hash } = useLocation();
  const rawNavigate = useNavigate();
  const [leaving, setLeaving] = useState(null);
  const { wrapNavigate } = useUnsavedGuard({
    when: dirty,
    onBlock: (tx) => setLeaving(tx),
  });
  const go = wrapNavigate(rawNavigate);
  const active = pickSection(search, hash, sectionFromSearch);
  // ?section= is same-page, so wrapNavigate lets it through.
  const pick = (id) => go({ search: searchWithSection(search, id), hash: '' }, { replace: true });
  const updates = useCheckUpdates(status.data?.version);

  // useDraft already warns before unload. FansCut uses BrowserRouter, which
  // has no useBlocker, so in-app <Link> clicks go through this capture-phase
  // guard and the kit UnsavedChangesDialog. wrapNavigate covers programmatic
  // go(). ?section= changes stay on this page and are not blocked.
  useEffect(() => {
    if (!dirty) return undefined;
    const onClick = (e) => {
      if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
      const a = e.target instanceof Element ? e.target.closest('a[href]') : null;
      if (!a || a.getAttribute('target') === '_blank' || a.hasAttribute('download')) return;
      const url = new URL(a.href, window.location.href);
      if (url.origin !== window.location.origin || url.pathname === window.location.pathname) return;
      e.preventDefault();
      e.stopPropagation();
      const href = `${url.pathname}${url.search}${url.hash}`;
      setLeaving({
        proceed: () => rawNavigate(href),
        reset: () => {},
      });
    };
    document.addEventListener('click', onClick, true);
    return () => document.removeEventListener('click', onClick, true);
  }, [dirty, rawNavigate]);

  const test = async (service, body) => {
    setTests((t) => ({ ...t, [service]: { testing: true } }));
    try {
      const r = await api(`/settings/test/${service}`, { method: 'POST', body });
      const out = { ok: r.ok, text: r.message };
      setTests((t) => ({ ...t, [service]: out }));
      return out;
    } catch (e) {
      const out = { ok: false, text: e.message };
      setTests((t) => ({ ...t, [service]: out }));
      return out;
    }
  };
  // PathField Test always hits the folder endpoint; each field keeps its own result.
  const testPath = (value) => test('folder', { path: value });
  // check the saved connections once, so each source shows whether it is connected
  const probed = useRef(false);
  useEffect(() => {
    if (!saved || probed.current) return;
    probed.current = true;
    const lib = saved.library;
    queueMicrotask(() => {
      for (const svc of ['plex', 'sonarr', 'radarr', 'jellyfin']) {
        if (lib?.[svc]?.url) void test(svc, {});
      }
    });
  }, [saved]);

  if (loaded.error && !loaded.data) return <div className="page"><ErrorBox error={loaded.error} onRetry={loaded.reload} /></div>;
  if (!draft || !saved) return <div className="page"><Loading /></div>;

  const get = (path) => getPath(draft, path);
  const put = (path, v) => setDraft((d) => setPath(d, path, v));
  const locked = (path) => (draft.env_locked || []).includes(path);
  const hintFor = (path, hint) => (locked(path) ? [hint, 'Set by the environment'].filter(Boolean).join(' ') : hint);
  const text = (path, label, hint, { placeholder, mono = true } = {}) => (
    <TextField key={path} id={`set-${path}`} label={label} hint={hintFor(path, hint)} mono={mono}
      placeholder={placeholder} disabled={locked(path)} value={get(path) ?? ''} onChange={(v) => put(path, v)}
      aria-label={label} />
  );
  const num = (path, label, hint, { min, max, step } = {}) => (
    <NumberField key={path} id={`set-${path}`} label={label} hint={hintFor(path, hint)} min={min} max={max}
      step={step} disabled={locked(path)} value={get(path) ?? ''} onChange={(v) => put(path, v)}
      aria-label={label} />
  );
  const secret = (path, label, hint) => (
    <SecretField key={path} id={`set-${path}`} label={label} hint={hintFor(path, hint)} reset={reset}
      disabled={locked(path)} value={get(path) ?? ''} onChange={(v) => put(path, v)} aria-label={label} />
  );
  const toggle = (path, label, description) => (
    <ToggleField key={path} label={label} description={description} disabled={locked(path)}
      on={!!get(path)} onChange={(v) => put(path, v)} aria-label={label} />
  );
  const select = (path, label, options, hint) => (
    <SelectField key={path} id={`set-${path}`} label={label} hint={hintFor(path, hint)} options={options}
      disabled={locked(path)} value={String(get(path) ?? '')} onChange={(v) => put(path, v)}
      aria-label={label} />
  );
  const result = (service) => (tests[service] && !tests[service].testing ? tests[service] : null);
  const testing = (service) => !!tests[service]?.testing;

  const save = async () => {
    if (!dirty || saving) return;
    setSaving(true);
    setSaveError(null);
    try {
      const reply = await api('/settings', { method: 'PUT', body: saveBody(changed, draft) });
      commit(settingsOf(reply));
      setRestart(!!reply.restart_required);
      toast('Settings saved');
      loaded.reload();
      status.reload();
      marcarr.reload();
    } catch (e) {
      setSaveError(e.message);
      toast(`Could not save: ${e.message}`, { ok: false });
    } finally {
      setSaving(false);
    }
  };
  const onDiscard = () => { discard(); setTests({}); setSaveError(null); };

  const detect = () => act(async () => {
    const r = await api('/settings/detect', { method: 'POST' });
    commit(settingsOf(r.settings));
    return r;
  }, foundApps);
  // Plex sign-in saved the token (and maybe the URL) on the server: mark both copies
  const plexSigned = (r) => {
    const mark = (c) => {
      let n = setPath(c, 'library.plex.token', '••••');
      if (r.url) n = setPath(n, 'library.plex.url', r.url);
      return n;
    };
    const next = mark(draft);
    commit(mark(saved));
    setDraft(next);
    test('plex', {});
  };
  const refreshFillers = () => act(async () => {
    const r = await api('/fillers/refresh', { method: 'POST' });
    await fillers.reload();
    if (!r.ok) throw new Error(r.message);
    return r;
  }, (r) => r.message || 'Filler data refreshed');

  const lib = draft.library;
  const maps = lib.path_mappings || [];
  const setMaps = (next) => put('library.path_mappings', next);
  const st = status.data;
  const restartRequired = restart ?? !!st?.restart_required;
  const f = fillers.data;
  const mst = marcarr.data;
  const marcarrLocked = ['marcarr.url', 'marcarr.api_key', 'marcarr.register_key'].filter(locked);

  const app = (service, name, desc, urlPath, placeholder, keyPath, keyLabel, keyField, extra) => (
    <SettingsCard key={service}>
      <UrlField id={`set-${urlPath}`} label={name} hint={hintFor(urlPath, desc)} placeholder={placeholder}
        disabled={locked(urlPath)} value={get(urlPath) ?? ''} onChange={(v) => put(urlPath, v)}
        testing={testing(service)} result={result(service)} relatedKey={get(keyPath)}
        aria-label={name}
        onTest={() => test(service, connectionTestBody(draft, saved, urlPath, keyPath, keyField))} />
      {secret(keyPath, keyLabel)}
      {extra}
    </SettingsCard>
  );

  return (
    <div className="page fcs-page">
      <SettingsShell sections={SECTIONS} active={active} onSelect={pick} dirty={dirty} saving={saving}
        onSave={save} onDiscard={onDiscard} restartRequired={restartRequired}
        error={saveError}>
        {active === 'general' && (
          <SettingsSection id="general" title="General">
            <p className="msk-hint">Saved to config.yaml. Settings apply right away; the address, port and data folder need a restart.</p>
            {text('server.host', 'Listen address', 'Interface the web server binds to. 0.0.0.0 for every network.', { placeholder: '127.0.0.1' })}
            {num('server.port', 'Port', null, { min: 1, max: 65535 })}
            {toggle('community.ask', 'Ask to share', 'When a cut is done, ask if you want to share it with the community.')}
          </SettingsSection>
        )}

        {active === 'access' && (
          <AuthPanel adminSet={!!saved.server?.api_key}
            description="FansCut's admin API key. Sonarr's webhook URL carries it, and so does every API call when sign-in needs a key."
            onRenewAdminKey={async () => (await api('/auth/key/regenerate', { method: 'POST' })).api_key}>
            <Field label="Sign-in" hint="server.auth in config.yaml.">
              <span className="msk-mono">{draft.server?.auth === 'api_key' ? 'API key required' : 'Not required (trusted network)'}</span>
            </Field>
            <Field label="Viewer key" hint="A read-only key, set in config.yaml (server.viewer_key).">
              <span className="msk-hint">{saved.server?.viewer_key ? 'Set' : 'Not set'}</span>
            </Field>
          </AuthPanel>
        )}

        {active === 'marcarr' && (
          <MarcarrConnectionPanel url={get('marcarr.url') ?? ''} apiKey={get('marcarr.api_key') ?? ''}
            registerKey={get('marcarr.register_key') ?? ''} reset={reset}
            urlDisabled={locked('marcarr.url')} apiKeyDisabled={locked('marcarr.api_key')}
            registerKeyDisabled={locked('marcarr.register_key')}
            urlHint={locked('marcarr.url') ? 'Set by the environment' : undefined}
            apiKeyHint={locked('marcarr.api_key') ? 'Set by the environment' : undefined}
            registerKeyHint={locked('marcarr.register_key') ? 'Set by the environment' : undefined}
            onChange={(p) => setDraft((d) => {
              let n = d;
              if (p.url !== undefined) n = setPath(n, 'marcarr.url', p.url);
              if (p.apiKey !== undefined) n = setPath(n, 'marcarr.api_key', p.apiKey);
              if (p.registerKey !== undefined) n = setPath(n, 'marcarr.register_key', p.registerKey);
              return n;
            })}
            onTest={() => test('marcarr', connectionTestBody(draft, saved, 'marcarr.url', 'marcarr.api_key', 'api_key'))}
            testing={testing('marcarr')} result={result('marcarr')}
            status={registrationText(mst)} modules={moduleRows(mst)}>
            {marcarrLocked.length > 0 && (
              <Field label="Environment"><span className="msk-hint">{marcarrLocked.join(', ')} come from the environment; edits here are not used.</span></Field>
            )}
            {toggle('marcarr.register_app', 'Register', 'Tell Marcarr at start which analysis FansCut needs, so its Connected apps list FansCut.')}
            {text('marcarr.app_url', 'FansCut address', 'Where Marcarr can reach FansCut (shown there). Empty = not sent.', { placeholder: 'http://fanscut:6464' })}
            {num('marcarr.timeout', 'Timeout', 'Seconds.', { min: 1 })}
          </MarcarrConnectionPanel>
        )}

        {active === 'sources' && (
          <SettingsSection id="sources" title="Sources"
            actions={<button className="msk-btn msk-sm" type="button" disabled={busy} onClick={detect}>Find apps on this computer</button>}>
            <p className="msk-hint">Find apps reads Plex, Radarr and Sonarr&apos;s own settings on this computer and fills any empty URL or key.</p>
            {app('plex', 'Plex', 'Shows and movies. Leave sections empty for every show library.', 'library.plex.url', 'http://plex:32400',
              'library.plex.token', 'Plex token', 'token',
              <Field label="Plex account"><PlexSignIn onDone={plexSigned} /></Field>)}
            {app('sonarr', 'Sonarr', 'Series, episodes and file paths, plus webhooks.', 'library.sonarr.url', 'http://sonarr:8989',
              'library.sonarr.api_key', 'Sonarr API key', 'api_key')}
            {app('radarr', 'Radarr', 'Movie files and editions, as timeline sources.', 'library.radarr.url', 'http://radarr:7878',
              'library.radarr.api_key', 'Radarr API key', 'api_key')}
            {app('jellyfin', 'Jellyfin', 'Only to keep your categories there as collections. Films are not read from it.', 'library.jellyfin.url', 'http://jellyfin:8096',
              'library.jellyfin.api_key', 'Jellyfin API key', 'api_key')}
            <SettingsCard>
              <p className="msk-hint" style={{ margin: '10px 0 0' }}>Media folders, plain mode (no Sonarr needed): one subfolder per series. Movies: one subfolder per movie; &apos;{'{tmdb-123}'}&apos; in the name sets the id.</p>
              <PathField id="set-library.folder.path" label="Series folder" placeholder="/media"
                disabled={locked('library.folder.path')} hint={hintFor('library.folder.path')}
                value={get('library.folder.path') ?? ''} onChange={(v) => put('library.folder.path', v)}
                aria-label="Series folder" onTest={testPath} />
              <PathField id="set-library.movies.path" label="Movies folder" placeholder="/movies"
                disabled={locked('library.movies.path')} hint={hintFor('library.movies.path')}
                value={get('library.movies.path') ?? ''} onChange={(v) => put('library.movies.path', v)}
                aria-label="Movies folder" onTest={testPath} />
            </SettingsCard>
            <SettingsCard>
              <p className="msk-hint" style={{ margin: '10px 0 0' }}>Path mapping: when a server sees files under a different path than FansCut does.</p>
              {maps.length === 0 && <Field label="Mappings"><span className="msk-hint">No mappings yet.</span></Field>}
              {maps.map((m, i) => (
                <Field key={i} label={`Mapping ${i + 1}`}>
                  <input className="msk-input msk-mono" style={{ flex: '1 1 160px', width: 'auto' }} aria-label={`Remote prefix ${i + 1}`} placeholder="remote, e.g. /tv" value={m.remote}
                    onChange={(e) => setMaps(maps.map((x, j) => (j === i ? { ...x, remote: e.target.value } : x)))} />
                  <span className="msk-hint" aria-hidden="true">→</span>
                  <input className="msk-input msk-mono" style={{ flex: '1 1 160px', width: 'auto' }} aria-label={`Local prefix ${i + 1}`} placeholder="local, e.g. /media/tv" value={m.local}
                    onChange={(e) => setMaps(maps.map((x, j) => (j === i ? { ...x, local: e.target.value } : x)))} />
                  <button className="msk-btn msk-sm" type="button" aria-label={`Remove mapping ${i + 1}`}
                    onClick={() => setMaps(maps.filter((_, j) => j !== i))}>Remove</button>
                </Field>
              ))}
              <Field label=""><button className="msk-btn msk-sm" type="button" onClick={() => setMaps([...maps, { remote: '', local: '' }])}>Add mapping</button></Field>
            </SettingsCard>
          </SettingsSection>
        )}

        {active === 'ai' && (
          <SettingsSection id="ai" title="AI">
            <p className="msk-hint">Turns cut notes into cuts and tags scenes. Models go through Prompture: claude/…, google/…, ollama/…, or a bare name for the OpenAI-compatible endpoint in Base URL.</p>
            {text('ai.model', 'Model', 'Provider and name, e.g. claude/claude-opus-5-5 or ollama/qwen3:8b.', { placeholder: 'ollama/qwen3:8b' })}
            {text('ai.vision_model', 'Vision model', 'Looks at frame grids when tagging scenes. Empty uses Model.', { placeholder: 'ollama/qwen3-vl:8b' })}
            {text('ai.base_url', 'Base URL', 'Only for a bare model name (OpenAI-compatible) or a remote Ollama.', { placeholder: 'http://localhost:11434/v1' })}
            {secret('ai.api_key', 'API key', 'Prefer FANSCUT_AI_API_KEY over the config file.')}
            {secret('catalogues.tmdb_api_key', 'TMDB key', 'Cast for films outside Plex (scene tagging). Prefer FANSCUT_TMDB_API_KEY.')}
            {num('ai.timeout', 'Timeout', 'Seconds.', { min: 5 })}
          </SettingsSection>
        )}

        {active === 'tags' && (
          <SettingsSection id="tags" title="Tags">
            <TagsBody get={get} put={put} />
          </SettingsSection>
        )}

        {active === 'programs' && (
          <SettingsSection id="programs" title="Programs">
            <p className="msk-hint">Free programs that FansCut uses. One you installed yourself comes first.</p>
            <ProgramRows />
          </SettingsSection>
        )}

        {active === 'output' && (
          <SettingsSection id="output" title="Output">
            <PathField id="set-paths.output_dir" label="Output folder" disabled={locked('paths.output_dir')}
              hint={hintFor('paths.output_dir')} value={get('paths.output_dir') ?? ''}
              onChange={(v) => put('paths.output_dir', v)} aria-label="Output folder"
              onTest={testPath} />
            {num('render.ephemeral_days', 'Remove after', 'Days, for renders without “keep”. 0 keeps everything until you delete it.', { min: 0 })}
            {toggle('render.keep', 'Keep renders', 'Keep renders by default. Off plus a day count = watch and clean up.')}
            {text('render.language', 'Audio language', 'Preferred audio track, e.g. jpn or eng. Empty uses the first track.', { placeholder: 'jpn' })}
            {select('render.series_layout', 'Series fan cut layout', [
              { value: 'folder', label: 'Plex folder (poster and .nfo)' },
              { value: 'flat', label: 'Single file (legacy name)' },
            ], 'A Plex-style folder with poster.jpg and a .nfo, still named “Title - fan cut.<hash>”. Flat keeps the file directly in the output folder.')}
          </SettingsSection>
        )}

        {active === 'plex-out' && (
          <SettingsSection id="plex-out" title="Add to Plex">
            <p className="msk-hint">After every build. Needs Plex under Sources; without it, files still land in the output folder.</p>
            {toggle('render.plex_refresh', 'Rescan', 'Rescan the Plex libraries after a build, so Plex picks up the new file right away.')}
            {text('render.plex_collection', 'Collection', 'Builds are added to this collection. Empty turns it off.', { placeholder: 'FansCut', mono: false })}
            {toggle('render.poster', 'Poster', 'Write poster.jpg next to each build: the cut’s own poster when it has one, else a frame from the build.')}
          </SettingsSection>
        )}

        {active === 'render' && (
          <SettingsSection id="render" title="Rendering">
            <p className="msk-hint">Stream copy is used when files match; these apply to re-encodes.</p>
            {select('ffmpeg.container', 'Container', opts(['mkv', 'mp4']))}
            <SelectField id="set-ffmpeg.video_codec" label="Video encoder" options={CODECS} value={get('ffmpeg.video_codec') ?? 'auto'}
              onChange={(v) => put('ffmpeg.video_codec', v)} hint="Automatic picks HEVC 10-bit for HDR sources, so HDR stays HDR, and H.264 otherwise." />
            {toggle('ffmpeg.nvenc', 'NVIDIA GPU', `Encode on an NVIDIA GPU (${get('ffmpeg.video_codec') === 'h264' ? 'h264_nvenc' : get('ffmpeg.video_codec') === 'hevc' ? 'hevc_nvenc' : 'h264_nvenc / hevc_nvenc'})`)}
            {num('ffmpeg.crf', 'Quality (CRF)', 'Lower is better and bigger. 18–23 is typical.', { min: 0, max: 51 })}
            {select('ffmpeg.preset', 'Encoder preset', opts(PRESETS))}
            {text('ffmpeg.audio_bitrate', 'Audio bitrate', 'For stereo. Surround sound is always 5.1 in AC-3 at 640k.')}
            <PathField label="ffmpeg binary" value={get('ffmpeg.binary') ?? ''} hint="Set in config.yaml." readOnly />
            <PathField label="ffprobe binary" value={get('ffmpeg.probe_binary') ?? ''} hint="Set in config.yaml." readOnly />
            <PathField label="EffectCraft" value={get('render.effectcraft_cli') || 'Not set'} hint="Renders segments with effects and grades. Empty keeps everything in ffmpeg. Set in config.yaml." readOnly />
            {toggle('render.effectcraft_grade', 'EffectCraft grades', 'Send segment colour grades through EffectCraft')}
          </SettingsSection>
        )}

        {active === 'cut' && (
          <SettingsSection id="cut" title="Cut defaults">
            <p className="msk-hint">Used for every series unless it has its own settings.</p>
            {select('cut.preset', 'Preset', opts(['canon_only', 'canon_mixed', 'everything', 'custom']))}
            {select('cut.unknown_policy', 'Unlabelled episodes', opts(['keep', 'skip']))}
            {num('cut.pad', 'Pad', 'Seconds kept around each cut.', { min: 0, step: 0.5 })}
            {num('cut.merge_gap', 'Merge gap', 'Seconds; closer pieces join into one.', { min: 0, step: 0.5 })}
            {num('cut.min_segment', 'Min segment', 'Seconds; shorter pieces are dropped.', { min: 0, step: 0.5 })}
            {select('cut.transition', 'Transition', opts(['none', 'fade']))}
            {toggle('cut.keep_intro_first_episode', 'Opening', 'Keep the OP in the first episode')}
          </SettingsSection>
        )}

        {active === 'markers' && (
          <SettingsSection id="markers" title="Markers">
            <p className="msk-hint">Community markers: tags other people made for films you own.</p>
            {toggle('markers.check', 'Check daily', 'Check for newer markers daily')}
            {toggle('markers.auto_install', 'Install', 'Install new markers without asking')}
            {toggle('markers.share', 'Share yours', 'Offer my markers to the community index (timestamps and tags only)')}
            {toggle('markers.reviewed_only', 'Reviewed only', 'Only moments I reviewed')}
            {toggle('markers.share_people', 'People', 'Include who is on screen')}
            {text('markers.index_url', 'Index')}
          </SettingsSection>
        )}

        {active === 'posters' && (
          <SettingsSection id="posters" title="Posters">
            <Field label="Layout"><Segmented label="Layout" value={get('posters.layout') ?? 'frame'} options={LAYOUTS} onChange={(x) => put('posters.layout', x)} /></Field>
            {toggle('posters.title', 'Title', 'Title on the poster')}
            <Field label="Stills per scene">
              <Segmented label="Stills per scene" value={String(get('posters.stills') ?? 4)} options={STILLS} onChange={(x) => put('posters.stills', Number(x))} />
            </Field>
            <Field label="Scoring" hint="How a still is picked." top>
              <div className="fcs-sliders">
                {WEIGHTS.map(([k, label]) => {
                  const val = Number(get(`posters.weights.${k}`) ?? 0);
                  return (
                    <label key={k} htmlFor={`set-w-${k}`}>
                      <span>{label}</span>
                      <input id={`set-w-${k}`} type="range" min="0" max="50" value={val} className="fcs-range"
                        onChange={(e) => put(`posters.weights.${k}`, Number(e.target.value))} />
                      <output className="msk-mono" htmlFor={`set-w-${k}`}>{val}</output>
                    </label>
                  );
                })}
              </div>
            </Field>
            {text('posters.ai_model', 'AI posters', "Draws a poster from the cut's stills. The key comes from the environment (OPENAI_API_KEY for openai/…). Empty = off.", { placeholder: 'openai/gpt-image-2' })}
            <Field label="AI quality"><Segmented label="Quality" value={get('posters.ai_quality') ?? 'medium'} options={QUALITY} onChange={(x) => put('posters.ai_quality', x)} /></Field>
          </SettingsSection>
        )}

        {active === 'auto' && (
          <SettingsSection id="auto" title="Automation">
            <Field label="Sonarr webhook" hint="Add a Webhook connection in Sonarr (Settings, Connect) with this URL. The key in it is FansCut's API key (a new one: Access).">
              <WebhookUrl />
            </Field>
            {toggle('automation.sonarr_webhook', 'Accept webhooks', 'Accept Sonarr webhooks (new episode → detect + render)')}
            {toggle('automation.auto_detect', 'Detect first', 'Run OP/ED detection first')}
            {toggle('automation.keep', 'Keep', 'Keep webhook renders')}
            <h3 className="fcs-h3">Scheduled tasks</h3>
            <p className="msk-hint">Cron: minute hour day month weekday, local time. Empty = off. Saved as you go.</p>
            <Schedules />
          </SettingsSection>
        )}

        {active === 'data' && (
          <SettingsSection id="data" title="Filler data">
            <p className="msk-hint">AniFiller data is downloaded at runtime from the AniFiller project; nothing is bundled. Check their terms before relying on it.</p>
            {toggle('catalogues.offline', 'Offline mode', 'Never call AniList, Jikan or GitHub')}
            <Field label="Filler data">
              <button className="msk-btn msk-sm" type="button" onClick={refreshFillers} disabled={busy}>Refresh filler data</button>
              {f && <span className="msk-hint">{f.shows} show(s) in {f.files} file(s) · <span className="msk-mono">{f.dir}</span></span>}
            </Field>
          </SettingsSection>
        )}

        {active === 'system' && (
          <SettingsSection id="system" title="Caches & network">
            <CachePanel />
            {toggle('art.cache_remote', 'Remote art', 'Cache TMDB and TVDB art here, so browsers never contact those sites.')}
            {num('art.cache_mb', 'Art cache size', 'MB. The oldest images go first past this.', { min: 16 })}
            {num('network.timeout', 'Server timeout', 'Seconds to wait for Sonarr, Radarr and Plex.', { min: 2 })}
            {text('network.proxy', 'Outbound proxy', 'For internet calls (catalogues, GitHub, TMDB). Empty = none.', { placeholder: 'http://proxy:3128' })}
            {toggle('network.proxy_bypass_local', 'Proxy bypass', 'Reach LAN servers (Plex, Sonarr, Radarr) directly')}
          </SettingsSection>
        )}

        {active === 'notify' && (
          <SettingsSection id="notify" title="Notifications">
            <p className="msk-hint">Sent when a job finishes. Saved with the rest of the settings.</p>
            <NotifyTargets value={get('notify.targets')} onChange={(v) => put('notify.targets', v)} />
          </SettingsSection>
        )}

        {active === 'backup' && (
          <SettingsSection id="backup" title="Backup">
            <Field label="Config backups">
              <span className="msk-hint">Every save keeps the previous config.yaml as a timestamped .bak copy next to it (the last 5).</span>
            </Field>
          </SettingsSection>
        )}

        {active === 'about' && (
          <AboutPanel
            version={st ? `${st.version}${st.commit ? ` (${st.commit})` : ''}` : '…'}
            versionHint="This is the version that’s running."
            uptime={st ? formatUptime(st.uptime_seconds) : undefined}
            uptimeHint="How long this process has been running."
            updates={updates.state ? (
              <span role="status" className="msk-status" style={{ color: updates.state.ok === false ? 'var(--bad)' : undefined }}>
                {updates.state.text}
              </span>
            ) : null}
            onCheckUpdates={updates.check}
            checkingUpdates={updates.busy}
            checkLabel="Check"
            dataFolder={draft.paths?.data_dir ?? ''}
            onCopyDataFolder={async (path) => {
              try {
                await navigator.clipboard.writeText(path);
                toast('Path copied');
              } catch {
                toast('Could not copy', { ok: false });
              }
            }}
            logs={(
              <>
                <Link className="msk-btn msk-sm" to="/logs">Open logs</Link>
                <Link className="msk-btn msk-sm" to="/health">Health</Link>
              </>
            )}
            links={[
              { label: 'Source', href: 'https://github.com/jhd3197/FansCut' },
              { label: 'Docs', href: 'https://github.com/jhd3197/FansCut/blob/dev/docs/index.md' },
              { label: 'Star on GitHub', href: 'https://github.com/jhd3197/FansCut' },
            ]}
            support={<span className="msk-hint">If FansCut is useful, star the project on GitHub — it helps others find it. MIT license.</span>}
          />
        )}
      </SettingsShell>
      <UnsavedChangesDialog transaction={leaving} onResolved={() => setLeaving(null)} />
    </div>
  );
}
