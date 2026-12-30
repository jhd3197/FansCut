# Make a cut with your AI agent

Tell an AI agent what you want, such as "a teaser of about a minute, without spoilers", and it
makes the cut with FansCut. It works with any agent that can run commands on a computer, such
as Claude Code or Codex. You need no extra install and no AI settings in FansCut.

1. In **My cuts**, open **Ask Claude Code or Codex**. You can also start from a film's page,
   and a cut has **Change it with AI**.
2. Choose what it should make and from which film, or let it ask you.
3. Press **Copy the prompt** and paste it into your agent.

The first time, FansCut reads the film to find its scenes and lines, which takes some minutes. Then
the agent reads the subtitles, looks at frames, writes the cut and gives you a link to
watch it in FansCut. Tell it what to change until you like it.

## What it does and doesn't do

- It makes cuts through [FansCut's API](index.md). Your films are only read, as always.
- It asks you before it builds a film and before it shares anything.
- To choose scenes, the agent reads subtitles and frames of your film. If its AI model runs
  online, it sends them there, as with any file you ask it about. FansCut uploads none of it.
- The agent has to run on a computer that can open your FansCut. An AI website can't.
- When FansCut [needs its API key](security.md), the agent asks you for it. The prompt doesn't
  hold the key.

## Share it at the end

When you're happy, the agent asks whether you want to share the cut. You can do that
[from FansCut](community.md#share-a-cut) without an account. Or let the agent put it on GitHub:
it makes a public repository with the cut file and a README, and opens a pull request to the
[community list](https://github.com/jhd3197/fanscut-community). You see both files before
anything goes online. Stars on that repository are the votes for your cut, and FansCut shows
them on the cut's page.

## What the agent reads

`http://localhost:6464/agent.md`, a page your FansCut serves with its own address in it. It says
how to find films and scenes, what a cut file looks like, and what to ask you first. You can give
that address to an agent yourself, without the prompt.
