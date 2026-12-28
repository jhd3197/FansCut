// The prompt somebody copies into an AI agent on their computer (Claude Code, Codex). The agent
// reads /agent.md, which this FansCut serves: how to look at films, make a cut and share it.

export const IDEAS = [
  { id: 'teaser', label: 'A teaser', note: 'About a minute, no spoilers', ask: 'I want a teaser of about a minute, without spoilers.' },
  { id: 'shorter', label: 'A shorter version', note: 'The same story in less time', ask: 'I want a shorter version that keeps the story. Ask me how long it should be.' },
  { id: 'person', label: 'One character’s story', note: 'It asks you who', ask: 'I want the story of one character. Ask me who.' },
  { id: 'song', label: 'Scenes over a song', note: 'A song or speech from the film', ask: 'I want scenes laid over a song or a speech from the film, like a music video. Ask me which one.' },
  { id: 'other', label: 'Something else', note: 'You tell it what', ask: 'Ask me what I want to make, and give me two or three ideas.' },
];

/** `film` is one of /library/movies, `cut` one of /cuts, `locked` when this FansCut wants its key. */
export function agentPrompt({ at, idea = 'teaser', film = null, cut = null, locked = false }) {
  const name = film && `${film.title}${film.year ? ` (${film.year})` : ''}${film.edition ? `, ${film.edition}` : ''}`;
  return [
    `Help me make my own cut with FansCut. It runs at ${at}. First read ${at}/agent.md and follow it.`,
    '',
    (IDEAS.find((x) => x.id === idea) || IDEAS[0]).ask,
    cut ? `Start from my cut "${cut.title}" (id ${cut.id}). Make a new one and leave that one as it is.`
      : film ? `The film is ${name}. Its key is ${film.key}` : 'Ask me which film.',
    locked && 'It needs an API key. Tell me when, and I’ll give it to you.',
    'When I’m happy with it, ask me if I want to share it.',
  ].filter((x) => x !== false).join('\n');
}

/** The address of the page with things chosen: askTo({ film: key }) or askTo({ cut: id }). */
export function askTo(chosen = {}) {
  const q = new URLSearchParams(Object.entries(chosen).filter(([, v]) => v)).toString();
  return q ? `/ask-ai?${q}` : '/ask-ai';
}
