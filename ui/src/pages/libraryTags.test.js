import { describe, expect, it } from 'vitest';
import { compareMoments, filterMoments, foundByValues } from './LibraryTags.jsx';

const rows = [
  { id: '1', start: 10, end: 20, status: 'accepted', found_by: 'dialogue' },
  { id: '2', start: 5, end: 8, status: 'proposed', found_by: 'look-add' },
  { id: '3', start: 30, end: 40, status: 'rejected', found_by: 'look-add' },
  { id: '4', start: 50, end: 60, status: 'accepted', found_by: '' },
];

describe('library tag filters', () => {
  it('hides rejected by default and can show them', () => {
    expect(filterMoments(rows).map((r) => r.id)).toEqual(['1', '2', '4']);
    expect(filterMoments(rows, { status: 'rejected' }).map((r) => r.id)).toEqual(['3']);
    expect(filterMoments(rows, { status: 'all' }).map((r) => r.id)).toEqual(['1', '2', '3', '4']);
  });

  it('filters by found_by so a look-add Christmas tag is easy to find', () => {
    expect(filterMoments(rows, { foundBy: 'look-add' }).map((r) => r.id)).toEqual(['2']);
    expect(filterMoments(rows, { status: 'all', foundBy: 'look-add' }).map((r) => r.id)).toEqual(['2', '3']);
    expect(foundByValues(rows)).toEqual(['dialogue', 'look-add']);
  });

  it('sorts proposed first, then by found_by label', () => {
    const live = filterMoments(rows);
    expect([...live].sort((a, b) => compareMoments(a, b, 'status')).map((r) => r.id)).toEqual(['2', '1', '4']);
    expect([...live].sort((a, b) => compareMoments(a, b, 'found_by')).map((r) => r.id)).toEqual(['1', '2', '4']);
    expect([...live].sort((a, b) => compareMoments(a, b, 'time')).map((r) => r.id)).toEqual(['2', '1', '4']);
  });
});
