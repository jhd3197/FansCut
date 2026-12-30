// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { rise } from '../lib/crowd.js';
import { REPO, starDone } from '../lib/star.js';
import { CrowdMoment } from './Crowd.jsx';

beforeEach(() => { localStorage.clear(); vi.useFakeTimers(); });
afterEach(() => { cleanup(); vi.useRealTimers(); });

const show = () => render(<MemoryRouter><CrowdMoment /></MemoryRouter>);
const getOne = () => { act(() => rise({ mood: 'sit' })); };
const wait = (ms) => act(() => { vi.advanceTimersByTime(ms); });
const ask = () => screen.queryByRole('heading', { name: 'Do you like FansCut?' });

it('asks for a star when the crowd has gone down, and only once', () => {
  show();
  getOne();
  wait(2000);
  expect(ask()).toBeNull();
  wait(1200);
  expect(ask()).toBeTruthy();
  expect(screen.getByRole('link', { name: 'Give it a star' }).getAttribute('href')).toBe(REPO);
  fireEvent.click(screen.getByRole('button', { name: 'No thanks' }));
  expect(ask()).toBeNull();
  getOne();
  wait(6000);
  expect(ask()).toBeNull();
});

it('sends the crowd away with a click anywhere, and asks nothing', () => {
  show();
  act(() => rise({ mood: 'cheer', line: 'Tide is ready', to: '/cuts/t1' }));
  wait(100);
  expect(screen.getByText('Tide is ready')).toBeTruthy();
  fireEvent.pointerDown(screen.getByText('Tide is ready')); // reading it isn't leaving
  wait(400);
  expect(screen.getByText('Tide is ready')).toBeTruthy();
  fireEvent.pointerDown(document.body);
  wait(400);
  expect(screen.queryByText('Tide is ready')).toBeNull();
  expect(ask()).toBeNull();
});

it('goes away with Escape', () => {
  show();
  getOne();
  wait(6000);
  fireEvent.keyDown(document, { key: 'Escape' });
  expect(ask()).toBeNull();
});

it('never asks somebody who used the star link', () => {
  starDone();
  show();
  getOne();
  wait(6000);
  expect(ask()).toBeNull();
});

it('never asks where it could not remember the answer', () => {
  const get = vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => { throw new Error('blocked'); });
  show();
  getOne();
  wait(6000);
  expect(ask()).toBeNull();
  get.mockRestore();
});
