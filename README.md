<p align="center">
  <picture>
    <source media="(prefers-reduced-motion: reduce)" srcset="docs/screenshots/fanscut-hero.webp" />
    <img src="docs/screenshots/fanscut-hero.gif" width="100%" alt="Three movies are cut into scenes. The best ones become one new movie, and the people in the cinema throw their popcorn. FansCut: make the cut you’d rather watch." />
  </picture>
</p>

<h1 align="center">FansCut</h1>

<p align="center"><strong>Make new cuts of the movies and shows you already own.</strong></p>

<p align="center">
  <a href="https://github.com/jhd3197/FansCut/releases/latest"><img src="https://img.shields.io/github/v/release/jhd3197/FansCut?style=flat-square&amp;label=version&amp;color=00aeef&amp;labelColor=04202c" alt="Latest version" /></a>
  <a href="https://github.com/jhd3197/FansCut/releases"><img src="https://img.shields.io/github/downloads/jhd3197/FansCut/total?style=flat-square&amp;color=00aeef&amp;labelColor=04202c" alt="Downloads" /></a>
  <a href="docs/docker.md"><img src="https://img.shields.io/badge/docker-amd64_%7C_arm64-00aeef?style=flat-square&amp;labelColor=04202c" alt="Docker image for amd64 and arm64" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-00aeef?style=flat-square&amp;labelColor=04202c" alt="MIT license" /></a>
  <a href="https://discord.gg/ckxXtbke3s"><img src="https://img.shields.io/badge/Discord-join_us-00aeef?style=flat-square&amp;labelColor=04202c" alt="Join the FansCut Discord" /></a>
</p>

<p align="center">
  <strong><a href="https://github.com/jhd3197/FansCut/releases/latest">Download FansCut</a></strong> ·
  <a href="#start-with-one-thats-ready">Try a ready cut</a> ·
  <a href="https://fanscut.com/community/">Community</a> ·
  <a href="#make-your-own-with-ai">Make one with AI</a> ·
  <a href="#put-it-on-a-server">Docker</a> ·
  <a href="https://fanscut.com">Website</a>
</p>

You know those fan ports of old games, where you bring your own copy of the game? FansCut is that for movies.

A **cut** is a small file that says which scenes to take. It has no video in it, so people can share it. You bring
your own movies, and FansCut makes the new one from them on your computer. Your files stay as they are.

## Start with one that’s ready

<p align="center">
  <a href="https://github.com/jhd3197/took"><img src="https://raw.githubusercontent.com/jhd3197/took/main/assets/poster.jpg" width="31%" alt="Took · A winding road leads to a mountain beneath a dragon" /></a>
  <a href="https://github.com/jhd3197/leaf"><img src="https://raw.githubusercontent.com/jhd3197/leaf/main/assets/poster.jpg" width="31%" alt="Leaf Cut · Four travelers look out over their village" /></a>
  <a href="https://github.com/jhd3197/waltz"><img src="https://raw.githubusercontent.com/jhd3197/waltz/main/assets/poster.jpg" width="31%" alt="Waltz · A golden bird flies out of a pop-up book" /></a>
</p>

- **[Took](https://github.com/jhd3197/took)** follows a book’s 19 chapters through three extended films, all in one 5 h 12 min cut.
- **[Leaf Cut](https://github.com/jhd3197/leaf)** turns 80 episodes into two movies. The recaps go and the quiet scenes stay. Volume II is a draft.
- **[Waltz](https://github.com/jhd3197/waltz)** brings together 25 songs from 17 animated films in five volumes. Fireworks in one film light the way into the next.

Choose a poster to see which files you need. **[Open FansCut Community](https://fanscut.com/community/)** to see
what you can make from your library, or browse the [community repository](https://github.com/jhd3197/fanscut-community).

## Make your own with AI

Tell Claude Code, Codex or another agent what you want to watch. FansCut gives you [the prompt to copy](docs/ask-ai.md). The
agent finds the scenes, makes the cut and shows it to you.

You can also do it by hand. [Move scenes around](docs/timelines.md), and hear every join before you make the movie.

<img src="docs/screenshots/readme-arrange.webp" width="100%" alt="The editor, with a film playing and its scenes in a row below" />

## What else it does

- **Skips the filler.** It knows which anime episodes are [filler](docs/filler-data.md), finds
  [openings and recaps](docs/trimming.md), and shows how long the season gets.
- **Plays a whole series as one movie.** It [joins the films](docs/virtual-movies.md) while you watch, so there is no
  second copy on your disk.
- **Puts it in Plex** with one button, with its poster and subtitles. Without Plex you get a normal video file.

<img src="docs/screenshots/readme-filler.webp" width="100%" alt="A season in FansCut, with the filler episodes unticked and the openings marked" />

## Get it

| System | What to take from the [latest release](https://github.com/jhd3197/FansCut/releases/latest) |
|---|---|
| **Windows** | The file that ends in `win-x64-installer.exe`. Choose **Install for me only**. |
| **macOS** | `osx-arm64-app.zip` for Apple silicon, `osx-x64-app.zip` for Intel |
| **Linux** | `linux-x64.tar.gz` or `linux-arm64.tar.gz` |
| **Server or NAS** | [Docker](#put-it-on-a-server) |

Python and FFmpeg are inside. The downloads aren’t signed, so Windows and macOS ask before they open one:
[what to click](docs/install.md).

## What you need

- **Your own films or shows as files,** such as MKV or MP4. Discs and streaming apps don’t work, and FansCut comes
  with no films.
- **Space** for the movie it makes, and twice that while it builds a cut with many scenes. A joined series needs
  almost none.
- **Not needed:** Plex, an AI, or an NVIDIA graphics card. The card makes building several times faster.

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
