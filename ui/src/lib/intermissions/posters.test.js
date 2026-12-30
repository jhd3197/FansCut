import { existsSync, readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';
import { drawnPoster, titleSize } from './posters.js';

describe('drawnPoster', () => {
  it('fits what the cut is about, and stays the same for a title', () => {
    expect(['dragonfire', 'spellbound', 'firefly']).toContain(drawnPoster('Low Water', ['Fantasy', 'Drama']).scene);
    expect(['saddle', 'outlaw', 'paintedsky']).toContain(drawnPoster('Westerns').scene);
    expect(drawnPoster('Low Water')).toEqual(drawnPoster('Low Water', null));
  });

  it('has a picture for every scene it can pick', () => {
    const named = readFileSync('src/lib/intermissions/posters.js', 'utf8').match(/\[('\w+'(, )?)+\]/g)
      .flatMap((list) => list.match(/\w+/g));
    expect(new Set(named).size).toBeGreaterThan(25);
    for (const scene of named) expect(existsSync(`src/lib/intermissions/posters/${scene}.webp`), scene).toBe(true);
  });
});

describe('titleSize', () => {
  it('goes down with a longer title, never up', () => {
    const [a, b, c] = ['Took', 'The Long Way Home', 'Everything That Happened Between the Harbour and the Hills'].map(titleSize);
    expect(a).toBe(18);
    expect(b).toBeLessThanOrEqual(a);
    expect(c).toBeLessThan(b);
    expect(c).toBeGreaterThan(5);
  });
});
