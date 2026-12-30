import { expect, it } from 'vitest';
import { episodesInWords, filmsInWords } from './words.js';

it('says which episodes, in as few words as it takes', () => {
  expect(episodesInWords(['S01E04'])).toBe('episode 4');
  expect(episodesInWords(['S01E03', 'S01E01', 'S01E02', 'S01E21'])).toBe('episodes 1 to 3 and 21');
  // a later season keeps its codes: the files are called that
  expect(episodesInWords(['S01E34', 'S01E35', 'S02E01', 'S02E02', 'S02E03'])).toBe('episodes S01E34 to S01E35 and S02E01 to S02E03');
  expect(filmsInWords(1, 'episode')).toBe('One episode');
  expect(filmsInWords(3)).toBe('Three films');
});
