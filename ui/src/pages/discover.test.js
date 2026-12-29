import { describe, expect, it } from 'vitest';
import { communityKindLabel, communitySources } from './Discover.jsx';

const took = {
  kind: 'community',
  poster_kind: 'merge',
  name: 'Took',
  tagline: 'The Hobbit, as one film',
  repo: 'https://github.com/jhd3197/took',
  source: 'jhd3197/took',
  sources: [
    { tmdb: 555, title: 'Tide Pool' },
    { tmdb: 120, title: 'The Fellowship of the Ring', optional: true, edition: 'Extended' },
  ],
};

describe('community gallery', () => {
  it('uses the index kind as the badge, not a generic community label', () => {
    expect(communityKindLabel(took)).toBe('Joined films');
    expect(communityKindLabel({ kind: 'community', poster_kind: 'supercut' })).toBe('Supercut');
    expect(communityKindLabel({ kind: 'community' })).toBe('Community cut');
  });

  it('lists sources with optional and edition', () => {
    expect(communitySources(took)).toBe(
      'Tide Pool · The Fellowship of the Ring (Extended, optional)',
    );
  });
});
