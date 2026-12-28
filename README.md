<p align="center">
  <picture>
    <source media="(prefers-reduced-motion: reduce)" srcset="docs/screenshots/fanscut-hero.png" />
    <img src="docs/screenshots/fanscut-hero.gif" width="100%" alt="FansCut. Filler-free copies for your Plex library. Your originals stay untouched." />
  </picture>
</p>

<h1 align="center">FansCut</h1>

<p align="center"><strong>Make your own cut of a film or show, or watch one somebody shared.</strong></p>

<p align="center">
  <a href="https://github.com/jhd3197/FansCut/actions/workflows/backend-ci.yml"><img src="https://github.com/jhd3197/FansCut/actions/workflows/backend-ci.yml/badge.svg" alt="Backend CI" /></a>
  <a href="docs/docker.md"><img src="https://img.shields.io/badge/Docker-amd64%20%7C%20arm64-00AEEF?style=flat-square&amp;labelColor=0F232C" alt="Docker for amd64 and arm64" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-00AEEF?style=flat-square&amp;labelColor=0F232C" alt="MIT license" /></a>
  <a href="https://discord.gg/ckxXtbke3s"><img src="https://img.shields.io/badge/Discord-Join-5865F2?style=flat-square&amp;logo=discord&amp;logoColor=white&amp;labelColor=0F232C" alt="Join the FansCut Discord" /></a>
  <a href="https://www.reddit.com/r/FansCut/"><img src="https://img.shields.io/badge/Reddit-r%2FFansCut-FF4500?style=flat-square&amp;logo=reddit&amp;logoColor=white&amp;labelColor=0F232C" alt="Visit r/FansCut" /></a>
</p>

<p align="center">
  <strong><a href="#quick-start">Quick start</a></strong> ·
  <a href="#what-you-need">What you need</a> ·
  <a href="#your-first-cut">Your first cut</a> ·
  <a href="#screenshots">Screenshots</a> ·
  <a href="#community-cuts">Community cuts</a> ·
  <a href="#build-from-source">Build from source</a> ·
  <a href="docs/index.md">Docs</a>
</p>

**FansCut is a free app that makes your own version of the films and shows you already have.** It runs on your computer or server and opens in the browser. Choose what stays, or add a cut somebody shared, and FansCut makes it from your own files. It comes with no films and downloads none. **Your originals stay untouched.**

## What you can make

| You want | How it works |
| --- | --- |
| A show without filler | Pick the episodes that stay and [trim](docs/trimming.md) repeated openings, endings and recaps. For anime, FansCut can load [which episodes are filler](docs/filler-data.md). The season becomes one file with a chapter per episode. |
| A cut somebody else made | [Add it](docs/discover.md) from the community list or from its GitHub link. It holds only times, so you need the same films or episodes. |
| A teaser, or any idea you have | Ask your own AI agent. FansCut gives you [a prompt to copy](docs/ask-ai.md) into Claude Code or Codex. The agent finds the scenes, makes the cut and shows it to you. |
| A chronological rewatch | [Arrange scenes](docs/timelines.md) from several episodes or movies into a new order. Save alternate versions with optional scenes. |
| A character or theme compilation | Connect [Marcarr](https://github.com/jhd3197/Marcarr) to [find and tag scenes](docs/scene-tagging.md) across films, then build a cut from a tag. |
| A Plex watch order | Turn a collection into a [playlist](docs/discover.md) without rendering another video. |
| A whole series as one movie | [Join the films](docs/virtual-movies.md) with intermissions. Your player reads the original files, so nothing is rendered or copied. One button adds it to Plex. |
| Magic night, heist night, Christmas | [Categories](docs/categories.md): FansCut's own film lists, kept as collections in Plex and Jellyfin with a poster. |
| An edit from written notes | With an optional model configured, [turn notes into a draft](docs/ai-cuts.md) and review the proposed ranges. |
| A cut that follows new episodes | Use the [Sonarr webhook](docs/automation.md) to queue detection and rendering when an episode arrives. |

## What you need

| | What it takes |
| --- | --- |
| Films and shows | Your own video files, such as MKV or MP4. Discs and streaming apps don't work. |
| Computer | Windows, macOS or Linux, or a server or NAS with Docker. The downloads have Python and FFmpeg inside. |
| Free space | As much as the file you make. A cut that jumps between many scenes needs twice that while it builds. A joined series needs almost none. |
| Graphics card | Not needed, but an NVIDIA card makes builds several times faster. [Better picture](docs/virtual-movies.md#a-better-picture) needs a card, and some of its steps an NVIDIA RTX card on Windows. |
| Plex, Jellyfin, Radarr, Sonarr | Not needed. FansCut connects to them if you have them. A joined series in Plex also needs [rclone](docs/virtual-movies.md#watch-it-in-plex), and WinFsp on Windows. FansCut gets them with a button. |
| AI model | Not needed. Only [drafts from notes](docs/ai-cuts.md) and [automatic scene tags](docs/scene-tagging.md) use one. |

**Using an AI agent?** Give Claude Code, Codex or any other the link to this page, or to a cut you want, and ask it to help you. [AGENTS.md](AGENTS.md) tells it how FansCut works.

<a href="docs/screenshots/08-arrange.png"><img src="docs/screenshots/frames/arrange.webp" width="100%" alt="Arrange editor showing nine scenes from three films, a preview, and a warning where a cut interrupts dialogue" /></a>

<sub>These are screenshots of the FansCut app with fictional library data, generated artwork and sample timings. Select any screenshot to see the full-size view.</sub>

## Quick start

You can start with a folder of shows. Plex, Sonarr, Radarr and Marcarr are optional.

**On your own computer,** get the file for Windows, macOS or Linux from the [latest release](https://github.com/jhd3197/FansCut/releases/latest) and open it. Python and FFmpeg are inside. The [install guide](docs/install.md#downloads) has the steps; on Windows, choose **Install for me only**.

**On a server,** use Docker. From the repository root on a Linux host with Docker Compose, create the working folders and copy the example configuration on first setup.

```bash
mkdir -p config data output
cp -n config.docker.example.yaml config/config.yaml
sudo chown 1000:1000 config data output
```

1. In [`docker-compose.yml`](docker-compose.yml), replace `/path/to/your/media` with your shows folder. Keep the `:/media:ro` suffix so the container can only read the originals.
2. Keep `./output` separate. To watch both versions in Plex, [mount the output folder](docs/docker.md#plex-and-the-output-folder) somewhere Plex scans.
3. Run `docker compose up -d` and open **[localhost:6464](http://localhost:6464)**. Connect other libraries in **Settings → Sources**.

The default image is `ghcr.io/jhd3197/fanscut:latest`. See the [Docker guide](docs/docker.md) for setup without cloning, different user IDs, path mappings, GPU encoding, Unraid and Synology.

## Your first cut

In the example below, *Harbor Lights* has ten 24-minute episodes. Episodes 3 and 7 are filler. Keeping the other eight and trimming repeated footage turns **4 hours into 2 hours 38 minutes**. The original season is still available in Plex.

<a href="docs/screenshots/02-episodes-filler-labels.png"><img src="docs/screenshots/frames/season.webp" width="100%" alt="Harbor Lights episode list with two filler episodes unchecked and colored bars marking openings, endings, recaps and previews" /></a>

1. **Choose a show.** Open **Library**, select the series, then **Build a cut**. For anime, check the MAL or AniList match and use **Settings → Filler data → Refresh filler data** to load [community labels](docs/filler-data.md).
2. **Choose what stays.** Start with **Canon + mixed** or **Canon only**. Use the **Keep** checkbox to bring back a favorite episode or skip one yourself.
3. **Check the trims.** Run **Detect OP / ED** to find recurring openings, endings, recaps and previews. Open an episode to [adjust the ranges](docs/trimming.md).
4. **Review and render.** Select **Build cut** to compare runtimes. **Dry run** shows the command before you render. Follow progress in **Jobs**.

## Screenshots

| Browse your library | Review the cut list |
| --- | --- |
| <a href="docs/screenshots/01-library.png"><img src="docs/screenshots/frames/library.webp" width="100%" alt="Shows and movies in a fictional Plex library" /></a> | <a href="docs/screenshots/03-cut-plan-timeline.png"><img src="docs/screenshots/frames/build.webp" width="100%" alt="Build cut review with eight of ten episodes selected and the start and end of each chapter" /></a> |
| Pick a show or movie from Plex, Sonarr, Radarr or local folders. | Check each chapter and see exactly which episodes the preset skipped. |

| Discover community edits | Return to your cuts |
| --- | --- |
| <a href="docs/screenshots/09-discover.png"><img src="docs/screenshots/frames/discover.webp" width="100%" alt="Community cuts matched to the example library in Discover" /></a> | <a href="docs/screenshots/10-my-cuts.png"><img src="docs/screenshots/frames/my-cuts.webp" width="100%" alt="Saved cuts with posters, runtimes, build progress and Plex actions" /></a> |
| See which edits you can build from files you own. | Open a saved timeline, check for updates or play a finished cut in Plex. |

<details>
<summary><strong>Rendering, background jobs and Plex settings</strong></summary>

| Inspect a dry run | Track background jobs |
| --- | --- |
| <a href="docs/screenshots/04-dry-run.png"><img src="docs/screenshots/frames/dry.webp" width="100%" alt="Dry run with the output path, chapter count and FFmpeg command" /></a> | <a href="docs/screenshots/05-jobs.png"><img src="docs/screenshots/frames/jobs.webp" width="100%" alt="A timeline rendering while opening detection waits in the queue" /></a> |

### Add the finished cut to Plex

Set up Plex in **Settings → Sources** and choose **Build and add to Plex** on a cut's page, or **Add to Plex** once it is built. Open **Settings → Add to Plex** to choose whether to rescan after each build, add cuts to a collection and write posters.

<a href="docs/screenshots/06-settings.png"><img src="docs/screenshots/frames/plex.webp" width="100%" alt="Add to Plex settings for library scans, collection name and posters" /></a>

</details>

## Community cuts

A [cut file](docs/cut-files.md) shares your edit decisions without sharing the video. Someone else can apply those choices to their own episodes. For edits that rearrange scenes, [timeline cuts](docs/timelines.md) can use audio and video fingerprints to line up the cut points with a different release.

Open **Discover** to see which sources you have and which are missing. You can also choose **Add by repo URL** to install a [community cut](docs/discover.md). Check the sync report before rendering, especially if you own a different edition.

Made something good? FansCut asks if you want to [share it with the community](docs/community.md), and anyone with the same films can add it with one button.

## Build from source

Install Python 3.11+, a current Node.js LTS release and FFmpeg. From the repository root, run the setup script, build the web UI and start the server.

```bash
./dev.sh setup
npm --prefix ui run build
./dev.sh serve
```

On Windows, use `.\dev.ps1 setup` and `.\dev.ps1 serve` around the same npm command. See [installation](docs/install.md) for the Vite development server and CLI.

## Documentation and support

Ask for setup help in **#help** on the [FansCut Discord](https://discord.gg/ckxXtbke3s) or share your cut file on [r/FansCut](https://www.reddit.com/r/FansCut/). For feedback, include the source edition and a timestamp for the scene you want people to review.

- [Configuration](docs/configuration.md) · [Library health](docs/library-health.md) · [Troubleshooting](docs/troubleshooting.md) · [Known limits](docs/limits.md)
- [Automation and render cache](docs/automation.md) · [Interactive API docs on your server](http://localhost:6464/docs)
- [Contributing](CONTRIBUTING.md) · [Report a security issue](SECURITY.md) · [MIT license](LICENSE)

FansCut is a single-user app. Keep it on a trusted network and read the [access guide](docs/security.md) before enabling remote access.

Looking for dubbing? [Doblarr](https://github.com/jhd3197/Doblarr) is a separate project that can use the same media library.
