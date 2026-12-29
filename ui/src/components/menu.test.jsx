// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { resetStore } from '../lib/store.js';
import { SettingsPage } from '../pages/SettingsHome.jsx';
import { Menu, PhoneMenu } from './Menu.jsx';

let update;
beforeEach(() => {
  vi.stubGlobal('fetch', vi.fn(async (url) => {
    const path = String(url);
    const body = path.includes('/api/update') ? update : path.includes('/api/status') ? { version: '0.1.9' } : {};
    return new Response(JSON.stringify(body), { headers: { 'content-type': 'application/json' } });
  }));
});
afterEach(() => { cleanup(); resetStore(); vi.unstubAllGlobals(); });

const out = { version: '0.1.9', latest: '0.1.10', newer: true, url: 'https://github.com/x/releases/tag/v0.1.10', docker: false };
const at = (ui, path = '/') => render(<MemoryRouter initialEntries={[path]}>{ui}</MemoryRouter>);

it('says there is a newer version, in the menu and on the settings page', async () => {
  update = out;
  at(<><Menu running={0} /><PhoneMenu running={0} /></>);
  expect((await screen.findByRole('link', { name: 'FansCut 0.1.10 is out' })).getAttribute('href')).toBe('/settings?part=about');
  expect(await screen.findByRole('img', { name: 'FansCut 0.1.10 is out' })).toBeTruthy(); // the dot on a phone
  cleanup();
  at(<SettingsPage />, '/settings?part=about');
  expect((await screen.findByRole('link', { name: 'Get FansCut 0.1.10' })).getAttribute('href')).toBe(out.url);
});

it('gives the commands instead of a download in Docker', async () => {
  update = { ...out, docker: true };
  at(<SettingsPage />, '/settings?part=about');
  expect(await screen.findByText('Run docker compose pull, then docker compose up -d')).toBeTruthy();
  expect(screen.queryByText('Get it')).toBeNull();
});

it('only shows the version when there is nothing newer', async () => {
  update = { ...out, latest: '0.1.9', newer: false };
  at(<><Menu running={0} /><PhoneMenu running={0} /></>);
  expect(await screen.findByRole('link', { name: 'FansCut 0.1.9' })).toBeTruthy();
  expect(screen.queryByText(/is out/)).toBeNull();
  expect(screen.queryByRole('img', { name: /is out/ })).toBeNull();
});
