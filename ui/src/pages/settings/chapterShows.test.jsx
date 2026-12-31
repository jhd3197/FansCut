import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { afterEach, expect, it, vi } from 'vitest';
import { resetStore } from '../../lib/store.js';
import { ChapterShows } from './ChapterShows.jsx';

const show = {
  id: 'harbor', title: 'Harbor Lights', published: false,
  volumes: [
    { number: 1, title: 'Storm', mode: 'chapters', episodes: 3, reason: '' },
    { number: 2, title: 'Sunrise', mode: 'full', episodes: 0, reason: 'No chapter markers.' },
    { number: 3, title: 'Sunset', mode: 'missing', episodes: 0, reason: 'File unavailable.' },
  ],
};

function open(overrides = {}, post = () => Response.json({ message: 'Added to Plex.' })) {
  const sent = [];
  vi.stubGlobal('fetch', vi.fn(async (url, init) => {
    if (init.method === 'POST') {
      sent.push([url, init.body]);
      return post();
    }
    return Response.json({ plex: true, drive: false, shows: [show], ...overrides });
  }));
  render(<MemoryRouter><ChapterShows /></MemoryRouter>);
  return sent;
}

afterEach(() => { cleanup(); resetStore(); vi.unstubAllGlobals(); });

it('shows what is available and publishes only after a click', async () => {
  const sent = open();
  await screen.findByText('2 full volumes · 3 chapter episodes');
  expect(screen.getByText('Chapter drive off')).toBeTruthy();
  expect(screen.getByText('Full volume only')).toBeTruthy();
  expect(screen.getByText('No chapter markers.')).toBeTruthy();
  expect(screen.getByText('Missing')).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: 'Check again' }));
  expect(sent).toEqual([]);
  fireEvent.click(screen.getByRole('button', { name: 'Add to Plex — Harbor Lights' }));
  await screen.findByText('Added to Plex.');
  expect(sent).toEqual([['/api/chapter-shows/harbor/publish', undefined]]);
});

it('explains how to register a new show', async () => {
  open({ shows: [] });
  await screen.findByText('fanscut chapters add FOLDER');
  expect(screen.getByText('fanscut chapters add FILE')).toBeTruthy();
  expect(JSON.parse(screen.getByText(/first.mp4/).textContent).volumes).toHaveLength(2);
  expect(screen.queryByRole('button', { name: /Add to Plex/ })).toBeNull();
});

it('keeps existing volume numbers and refreshes the plan after publication', async () => {
  const volumes = [{ ...show.volumes[0], title: 'I · Storm' }, show.volumes[1]];
  const state = { shows: [{ ...show, volumes }] };
  open(state, () => {
    state.shows = [{ ...show, published: true, volumes: [volumes[0]] }];
    state.drive = true;
    return Response.json({ message: 'Added to Plex.' });
  });
  await screen.findByText('I · Storm');
  expect(screen.getByText('2. Sunrise')).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: /Add to Plex/ }));
  await screen.findByRole('button', { name: /Update in Plex/ });
  expect(screen.getByText('Chapter drive on')).toBeTruthy();
  expect(screen.queryByText('2. Sunrise')).toBeNull();
});

it.each([{ plex: false }, { shows: [{ ...show, volumes: [show.volumes[2]] }] }])(
  'disables adding when disconnected or all volumes are missing', async (state) => {
    const sent = open(state);
    const add = await screen.findByRole('button', { name: /Add to Plex/ });
    expect(add.disabled).toBe(true);
    fireEvent.click(add);
    expect(sent).toEqual([]);
  }
);

it('reports failures when updating an existing show', async () => {
  open({ drive: true, shows: [{ ...show, published: true }] },
    () => Response.json({ detail: 'Plex is offline.' }, { status: 503 }));
  fireEvent.click(await screen.findByRole('button', { name: /Update in Plex/ }));
  expect((await screen.findByRole('alert')).textContent).toContain('Plex is offline.');
  expect(screen.getByText('Chapter drive on')).toBeTruthy();
});
