<h1><img src="docs/screenshots/readme-banner.webp" width="100%" alt="FansCut. Make the cut you’d rather watch." /></h1>

FansCut edits the shows and films you already own and puts the result in Plex. Your originals
stay untouched.

**[Get FansCut for Windows, macOS or Linux](https://github.com/jhd3197/FansCut/releases/latest)**, or [put it on a server](#put-it-on-a-server).

## Start with one that’s ready

<a href="https://github.com/jhd3197/took"><img src="docs/screenshots/readme-took.webp" width="100%" alt="Took: a dragon flies past a mountain at sunset, with a road leading up to it" /></a>

[Took](https://github.com/jhd3197/took) turns three long films into one movie of 5 h 12 min. You need the films. FansCut makes
the movie from your copies.

## Or make your own

Ask your own AI for it. FansCut gives you [a prompt to copy](docs/ask-ai.md) into Claude Code or Codex. The agent
finds the scenes, makes the cut and shows it to you.

Leave out the filler. FansCut knows which episodes are [filler](docs/filler-data.md), finds the
[openings and recaps](docs/trimming.md), and shows how long the season gets.

<img src="docs/screenshots/readme-filler.webp" width="100%" alt="A season in FansCut, with the filler episodes unticked and the openings marked" />

[Move scenes around](docs/timelines.md), and hear every join before you make the movie.

<img src="docs/screenshots/readme-arrange.webp" width="100%" alt="The editor, with a film playing and its scenes in a row below" />

[Play a whole series as one movie](docs/virtual-movies.md). FansCut joins the films while you watch, so it needs
no second copy on your disk.

## What you need

Your own films or shows as files, such as MKV or MP4. Discs and streaming apps don’t work, and FansCut comes
with no films.

Space for the movie it makes, and twice that while it builds a cut with many scenes. A joined series needs
almost none. An NVIDIA graphics card makes building several times faster, but you don’t need one. You don’t
need Plex either.

## Put it on a server

```bash
git clone https://github.com/jhd3197/FansCut
cd FansCut
mkdir -p config data output
cp -n config.docker.example.yaml config/config.yaml
sudo chown 1000:1000 config data output
```

In `docker-compose.yml`, write your films’ folder in place of `/path/to/your/media`. Then run
`docker compose up -d` and open `localhost:6464`.

The [Docker guide](docs/docker.md) has Unraid, Synology and graphics cards. FansCut is for one person on a
home network. Read [how to protect it](docs/security.md) before you open it to the internet.

## Help

Using an AI agent? Give Claude Code, Codex or another one the link to this page, or to a cut you want, and ask it
to help you. [AGENTS.md](AGENTS.md) tells it how FansCut works.

Ask on [Discord](https://discord.gg/ckxXtbke3s) or [Reddit](https://www.reddit.com/r/FansCut/), or look in [the guides](docs/index.md). To change the code, start with
[CONTRIBUTING](CONTRIBUTING.md). FansCut is free, under the [MIT licence](LICENSE).
