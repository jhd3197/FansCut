import { describe, expect, it } from 'vitest';
import { IDEAS, agentPrompt, askTo } from './agent.js';

const at = 'http://nas:6464';

describe('agentPrompt', () => {
  it('sends the agent to the guide of this FansCut', () => {
    const text = agentPrompt({ at });
    expect(text).toContain('It runs at http://nas:6464. First read http://nas:6464/agent.md');
    expect(text).toContain('Ask me which film.');
    expect(text).toContain('ask me if I want to share it');
    expect(text).not.toContain('key');
  });
  it('names the film by its key', () => {
    const film = { key: 'plex-movie:7', title: 'Tide Pool', year: 2001, edition: 'Extended' };
    expect(agentPrompt({ at, film })).toContain('The film is Tide Pool (2001), Extended. Its key is plex-movie:7');
  });
  it('leaves the cut it starts from alone', () => {
    const text = agentPrompt({ at, idea: 'shorter', cut: { id: 'c1', title: 'Low Water' } });
    expect(text).toContain('Start from my cut "Low Water" (id c1). Make a new one');
    expect(text).not.toContain('which film');
  });
  it('says when a key is needed', () => expect(agentPrompt({ at, locked: true })).toContain('needs an API key'));
  it('has a sentence for every idea', () => {
    expect(new Set(IDEAS.map((x) => agentPrompt({ at, idea: x.id }))).size).toBe(IDEAS.length);
  });
});

it('askTo keeps what was chosen', () => {
  expect(askTo()).toBe('/ask-ai');
  expect(askTo({ film: 'plex-movie:7' })).toBe('/ask-ai?film=plex-movie%3A7');
  expect(askTo({ film: undefined, cut: 'c1' })).toBe('/ask-ai?cut=c1');
});
