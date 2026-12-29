import { describe, expect, it } from 'vitest';
import { KIND_BADGE, previewHeadline } from './NewCut.jsx';

describe('template preview headline', () => {
  it('names the length, scene count, parts and sources', () => {
    expect(previewHeadline({
      runtime_label: '12 min', segment_count: 4, part_count: 1, source_count: 2,
    })).toBe('12 min · 4 scenes · 1 part · 2 sources');
    expect(previewHeadline({
      runtime_label: '26s', segment_count: 1, part_count: 1, source_count: 1,
    })).toBe('26s · 1 scene · 1 part · 1 source');
  });

  it('labels each built-in kind', () => {
    expect(KIND_BADGE.supercut).toBe('Supercut');
    expect(KIND_BADGE.merge).toBe('Joined films');
  });
});
