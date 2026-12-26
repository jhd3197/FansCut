import { describe, expect, it } from 'vitest';
import { collectionInfo, covers, defaultCover, fitLines, marathonLines, posterName, roman } from './collectionPoster.js';

describe('collection cover metadata', () => {
  it('uses the entire collection even when a design only shows some films', () => {
    const films = Array.from({ length: 12 }, (_, i) => ({ year: 2022 - i }));
    expect(collectionInfo(films)).toEqual({ span: '2011 – 2022', count: '12-MOVIE COLLECTION' });
    expect(covers[defaultCover(films.length)].slots).toBe(9);
  });
  it('omits missing and duplicate years', () => {
    expect(collectionInfo([{}])).toEqual({ span: '', count: 'FEATURE FILM' });
    expect(collectionInfo([{year: null},{year: 2020},{year: 2020}]).span).toBe('2020');
  });
  it('selects templates by film count', () => {
    expect([1,2,3,4].map(defaultCover)).toEqual(['premiere','ribbon','velocity','archive']);
  });
  it('fits long names and keeps the full title in the available width', () => {
    const measure = s => s.length;
    expect(fitLines(measure,'The Glass Kingdom',10).lines).toEqual(['The Glass','Kingdom']);
    expect(fitLines(measure,'A'.repeat(30),15).scale).toBe(.5);
    expect(fitLines(measure,'Hello',10).scale).toBe(1);
  });
  it('names the films of a marathon, first to last', () => {
    expect([1, 4, 8, 9, 14, 40].map(roman)).toEqual(['I', 'IV', 'VIII', 'IX', 'XIV', 'XL']);
    expect(marathonLines(8)).toEqual({ count: 'THE MARATHON CUT', span: 'FILMS  I – VIII' });
  });
  it('keeps a movie name within the download directory', () => {
    expect(posterName('One: Two/Three')).toBe('One- Two-Three - poster.jpg');
  });
});
