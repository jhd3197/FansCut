// The settings page's plain logic (no React): sections, paths, save payloads,
// and how Marcarr's module states map to the shared kit's pills.
// docs/SETTINGS-SPEC.md in the marcarr repo sets the section ids, labels and order.

// Shared sections first, FansCut's own in slot 11, then Notifications,
// Backup, and About last.
import { secretForTest } from '@marcarr/settings-kit';

// An address of all the settings; /settings by itself is the short page.
export const allSettings = ({ search, hash }) => Boolean(hash) || /[?&](section|tab)=/.test(search);

export const SECTIONS = [
  { id: 'general', label: 'General' },
  { id: 'access', label: 'Access' },
  { id: 'marcarr', label: 'Marcarr' },
  { id: 'sources', label: 'Sources' },
  { id: 'ai', label: 'AI' },
  { id: 'tags', label: 'Tags' },
  { id: 'programs', label: 'Programs' },
  { id: 'output', label: 'Output' },
  { id: 'plex-out', label: 'Add to Plex' },
  { id: 'render', label: 'Rendering' },
  { id: 'cut', label: 'Cut defaults' },
  { id: 'markers', label: 'Markers' },
  { id: 'posters', label: 'Posters' },
  { id: 'auto', label: 'Automation' },
  { id: 'data', label: 'Filler data' },
  { id: 'system', label: 'Caches & network' },
  { id: 'notify', label: 'Notifications' },
  { id: 'backup', label: 'Backup' },
  { id: 'about', label: 'About' },
];
export const SECTION_IDS = SECTIONS.map((s) => s.id);

// Older links: /settings#ai (a hash), ?section=notifications, ?section=network.
const ALIASES = { notifications: 'notify', network: 'system' };

/** The section to show for a location: ?section=, then ?tab=, then a #hash. */
export function pickSection(search, hash, sectionFromSearch) {
  const ids = [...SECTION_IDS, ...Object.keys(ALIASES)];
  const params = new URLSearchParams(search.startsWith('?') ? search.slice(1) : search);
  if (!params.get('section') && !params.get('tab') && hash) params.set('section', hash.replace(/^#/, ''));
  const raw = sectionFromSearch(params.toString(), ids, 'general');
  return ALIASES[raw] || raw;
}

// Immutable set at a dotted path: setPath(cfg, 'library.sonarr.url', v)
export function setPath(obj, path, value) {
  const [head, ...rest] = path.split('.');
  return { ...obj, [head]: rest.length ? setPath(obj?.[head] ?? {}, rest.join('.'), value) : value };
}

export const getPath = (obj, path) => path.split('.').reduce((o, k) => o?.[k], obj);

// Keys the settings API adds to GET/PUT replies; they are not settings.
export const EXTRAS = ['env_locked', 'restart_required', 'restart_fields'];

/** The PUT body: only the top-level sections that changed, each whole.
 *  Secrets: "••••" keeps the stored value, "" (Clear) clears it, any other
 *  string is the new secret. Change does not dirty the draft until a value is typed. */
export function saveBody(changed, draft) {
  const body = {};
  for (const k of changed) {
    if (EXTRAS.includes(k)) continue;
    body[k] = draft[k];
  }
  return body;
}

/** Settings as the page keeps them: the reply without the restart extras. */
export function settingsOf(reply) {
  const out = { ...reply };
  delete out.restart_required;
  delete out.restart_fields;
  return out;
}

// Marcarr's module states (marcarr.modules: on, off, forced_off, needs_approval,
// unavailable, blocked; effective adds degraded) as the kit's pills.
const PILL = {
  on: 'on',
  effective: 'on',
  degraded: 'degraded',
  blocked: 'blocked',
  unavailable: 'blocked',
  forced_off: 'blocked',
  needs_approval: 'pending',
  off: 'off',
};

/** One ModuleStatusRow per module FansCut needs, from GET /api/settings/marcarr. */
export function moduleRows(status) {
  return Object.entries(status?.modules || {}).map(([name, m]) => {
    const state = m.effective || m.state || (m.enabled ? 'on' : 'off');
    let reason = m.reason || m.detail || '';
    if (state === 'needs_approval' && !reason) reason = 'Waiting for approval in Marcarr';
    return { name, status: PILL[state] || (m.enabled ? 'on' : 'off'), reason };
  });
}

/** The registration line under Marcarr's URL and key. */
export function registrationText(status) {
  if (!status) return 'Checking…';
  switch (status.state) {
    case 'registered': return 'Registered: Marcarr lists FansCut under Connected apps.';
    case 'pending': return 'Registering with Marcarr…';
    case 'failed': return status.error || 'Marcarr did not accept the registration.';
    default: return 'Not registering (turned off, or no Marcarr URL).';
  }
}

// A tag's display name: never the fc: id ("fc:filler" -> "filler" when the vocab has no name).
export const tagName = (t) => t.name || String(t.id ?? t).replace(/^fc:/, '').replace(/-/g, ' ');
// Families switched off are listed; switching one on removes it.
export const toggleIn = (list, item, on) => (on ? list.filter((x) => x !== item) : [...new Set([...list, item])]);


/** Body for a URL+key connection test: a masked key falls back to the stored
 *  secret only when the draft URL equals the saved URL (docs/SETTINGS-SPEC.md). */
export function connectionTestBody(draft, saved, urlPath, keyPath, keyField) {
  const draftUrl = getPath(draft, urlPath) ?? '';
  return {
    url: draftUrl,
    [keyField]: secretForTest(getPath(draft, keyPath) ?? '', {
      savedSecret: getPath(saved, keyPath) ?? '',
      draftUrl,
      savedUrl: getPath(saved, urlPath) ?? '',
    }),
  };
}
