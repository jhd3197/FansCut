import { describe, expect, it } from 'vitest';
import { sectionFromSearch } from '@marcarr/settings-kit';
import { setPath, tagName, toggleIn } from './Settings.jsx';
import {
  SECTIONS, connectionTestBody, moduleRows, pickSection, registrationText, saveBody, settingsOf,
} from './settings/model.js';

describe('settings helpers', () => {
  it('shows tag names, never the fc: id', () => {
    expect(tagName({ id: 'fc:filler', name: 'Filler' })).toBe('Filler');
    expect(tagName({ id: 'fc:close-up' })).toBe('close up');
  });

  it('keeps switched-off families as a list', () => {
    expect(toggleIn([], 'mood', false)).toEqual(['mood']);
    expect(toggleIn(['mood'], 'mood', false)).toEqual(['mood']);
    expect(toggleIn(['mood', 'content'], 'mood', true)).toEqual(['content']);
  });

  it('sets nested poster weights without touching the rest', () => {
    const cfg = { posters: { layout: 'frame', weights: { exposure: 30, detail: 20 } } };
    const next = setPath(cfg, 'posters.weights.detail', 45);
    expect(next.posters.weights).toEqual({ exposure: 30, detail: 45 });
    expect(next.posters.layout).toBe('frame');
    expect(cfg.posters.weights.detail).toBe(20);
  });
});

describe('sections (docs/SETTINGS-SPEC.md)', () => {
  it('puts the shared sections first and About last, with Backup just before it', () => {
    const ids = SECTIONS.map((s) => s.id);
    expect(ids.slice(0, 6)).toEqual(['general', 'access', 'marcarr', 'sources', 'ai', 'tags']);
    expect(ids.slice(-3)).toEqual(['notify', 'backup', 'about']);
    expect(SECTIONS.at(-1)).toEqual({ id: 'about', label: 'About' });
    expect(ids.indexOf('system')).toBeLessThan(ids.indexOf('notify'));
  });

  it('reads ?section=, ?tab=, an old #hash and aliases', () => {
    expect(pickSection('?section=render', '', sectionFromSearch)).toBe('render');
    expect(pickSection('?tab=posters', '', sectionFromSearch)).toBe('posters');
    expect(pickSection('', '#ai', sectionFromSearch)).toBe('ai');
    expect(pickSection('?section=about', '', sectionFromSearch)).toBe('about');
    expect(pickSection('?section=nope', '', sectionFromSearch)).toBe('general');
    expect(pickSection('', '', sectionFromSearch)).toBe('general');
  });
});

describe('saving', () => {
  const saved = { ai: { model: 'a', api_key: '••••' }, library: { plex: { url: 'u', token: '••••' }, path_mappings: [] },
    env_locked: [] };

  it('sends only the changed sections; Clear sends an empty secret, the mask keeps the stored one', () => {
    const draft = { ...saved, ai: { model: 'b', api_key: '' }, env_locked: ['x'] };
    expect(saveBody(['ai', 'env_locked'], draft)).toEqual({ ai: { model: 'b', api_key: '' } });
    expect(saveBody(['ai'], { ...saved, ai: { model: 'a', api_key: '••••' } })).toEqual({
      ai: { model: 'a', api_key: '••••' },
    });
  });

  it('sends a typed secret and keeps an unset one empty', () => {
    const draft = { ...saved, library: { plex: { url: 'v', token: 'new' }, path_mappings: [{ remote: '/a', local: '/b' }] } };
    expect(saveBody(['library'], draft).library).toEqual({ plex: { url: 'v', token: 'new' }, path_mappings: [{ remote: '/a', local: '/b' }] });
    expect(saveBody(['ai'], { ai: { api_key: '' } })).toEqual({ ai: { api_key: '' } });
  });

  it('drops the restart extras from a reply', () => {
    expect(settingsOf({ ai: {}, restart_required: true, restart_fields: ['server.port'] })).toEqual({ ai: {} });
  });
});

describe('Marcarr status', () => {
  it('maps Marcarr module states to the kit pills', () => {
    const rows = moduleRows({ modules: {
      shots: { enabled: true, state: 'on', effective: 'on', reason: '' },
      scenes: { enabled: true, state: 'on', effective: 'degraded', reason: 'Runs without subtitles' },
      tags: { enabled: false, state: 'needs_approval', detail: '' },
      faces: { enabled: false, state: 'forced_off', effective: 'forced_off', reason: 'Turned off in Settings' },
      cast: { enabled: false, state: 'unavailable', detail: 'Needs Plex' },
      signals: { enabled: false, state: 'off' },
    } });
    expect(Object.fromEntries(rows.map((r) => [r.name, r.status]))).toEqual({
      shots: 'on', scenes: 'degraded', tags: 'pending', faces: 'blocked', cast: 'blocked', signals: 'off',
    });
    expect(rows.find((r) => r.name === 'tags').reason).toMatch(/approval/);
    expect(rows.find((r) => r.name === 'cast').reason).toBe('Needs Plex');
    expect(moduleRows(null)).toEqual([]);
  });

  it('describes the registration', () => {
    expect(registrationText(null)).toMatch(/Checking/);
    expect(registrationText({ state: 'registered' })).toMatch(/Registered/);
    expect(registrationText({ state: 'pending' })).toMatch(/Registering/);
    expect(registrationText({ state: 'failed', error: 'refused' })).toBe('refused');
    expect(registrationText({ state: 'failed', error: '' })).toMatch(/did not accept/);
    expect(registrationText({ state: 'off' })).toMatch(/Not registering/);
  });
});

describe('connectionTestBody (secretForTest)', () => {
  const saved = { marcarr: { url: 'http://marcarr:7470', api_key: 'stored-key' } };

  it('reuses the stored key only when the URL is unchanged', () => {
    const draft = { marcarr: { url: 'http://marcarr:7470', api_key: '••••' } };
    expect(connectionTestBody(draft, saved, 'marcarr.url', 'marcarr.api_key', 'api_key')).toEqual({
      url: 'http://marcarr:7470', api_key: 'stored-key',
    });
  });

  it('does not send the stored key to a new URL, and Clear sends empty', () => {
    const moved = { marcarr: { url: 'http://other:7470', api_key: '••••' } };
    expect(connectionTestBody(moved, saved, 'marcarr.url', 'marcarr.api_key', 'api_key')).toEqual({
      url: 'http://other:7470', api_key: '',
    });
    const cleared = { marcarr: { url: 'http://marcarr:7470', api_key: '' } };
    expect(connectionTestBody(cleared, saved, 'marcarr.url', 'marcarr.api_key', 'api_key')).toEqual({
      url: 'http://marcarr:7470', api_key: '',
    });
  });

  it('sends a typed key and uses the custom field name', () => {
    const draft = { library: { plex: { url: 'http://plex:32400', token: 'new-token' } } };
    const prev = { library: { plex: { url: 'http://plex:32400', token: 'old' } } };
    expect(connectionTestBody(draft, prev, 'library.plex.url', 'library.plex.token', 'token')).toEqual({
      url: 'http://plex:32400', token: 'new-token',
    });
  });
});
