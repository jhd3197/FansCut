# Install

FansCut runs from a ready-made download, as a Docker container or from source.
All three serve the web UI and the API on port `6464`.

Before you start, see [what you need](https://github.com/jhd3197/FansCut#what-you-need).

## Downloads

The [latest release](https://github.com/jhd3197/FansCut/releases/latest) has a
download for each system. Python and FFmpeg are inside, so there is nothing else
to install. Each file has a checksum in `SHA256SUMS`.

### Windows

Download the file that ends in `win-x64-installer.exe` and run it.

1. Choose **Install for me only**. Installed for all users, FansCut goes to
   Program Files, can't write its settings there and doesn't start.
2. Leave **Start FansCut** ticked at the end, or open **FansCut** from the Start
   menu. Your browser opens <http://127.0.0.1:6464>.
3. Keep the black window open while you use FansCut. Closing it stops FansCut.

The installer isn't signed, so Windows may ask if you want to run it.

The `win-x64.zip` file is the same without an installer: unzip it to a folder of
your own and double-click `FansCut.bat`. Settings and data are in `config` and
your films in `output`, both in FansCut's folder. To update the zip version, unzip
the new one to a new folder and move those two over.

### macOS

Download the file that ends in `osx-arm64-app.zip` for a Mac with Apple silicon, or
`osx-x64-app.zip` for an Intel one. Unzip it and open **FansCut**. The app isn't
signed, so macOS blocks it the first time: open **System Settings → Privacy &
Security** and choose **Open Anyway**.

Your films go to the `FansCut/output` folder in your home folder. The settings are
inside the app, so copy `FansCut.app/Contents/Resources/config` before you replace
the app with a newer one, and put it back afterwards.

### Linux

Download the `linux-x64` or `linux-arm64` file (`linux-musl` for Alpine), unpack it
and run `./fanscut` in its folder. Settings and data go to `config` and films to
`output` in that folder.

## Docker

```bash
mkdir -p config data output && chown 1000:1000 config data output
cp config.docker.example.yaml config/config.yaml   # edit it
# edit docker-compose.yml: point the /media volume at your library
docker compose up -d
```

Open <http://localhost:6464>. Compose pulls `ghcr.io/jhd3197/fanscut:latest`
(amd64 and arm64). `:latest` is the newest release from `main`, and `:dev`
follows the `dev` branch. Every release also gets an `:X.Y.Z` tag (and `:X.Y`)
to pin to. See [Docker](docker.md) for the full tag list.

The container runs as uid 1000, so `config`, `data` and `output` need to be
writable by it. For other ids, set `user:` or PUID/PGID. The library is
mounted read-only. FansCut never changes your originals; cuts go to the
output folder. For an NVIDIA GPU (NVENC), add the override:

```bash
docker compose -f docker-compose.yml -f docker-compose.gpu.yml up -d
```

[Docker](docker.md) covers PUID/PGID, Unraid and Synology, path mapping,
getting cuts into Plex, reverse proxies, upgrades and backups.

## From source

Use Python 3.11+, FFmpeg and FFprobe on your `PATH`. Without FFmpeg, FansCut
starts and offers to get it on Windows, or says the command. For the UI and tests,
use Node.js 22.22.2+ on the 22.x line or 24.15.0+ on the 24.x line.

```bash
./dev.sh setup      # pip install -e .[dev] and npm ci in ui/
npm --prefix ui run build
./dev.sh serve      # the API and built UI on :6464
```

For live UI edits, run `./dev.sh ui` in another terminal. Vite serves the UI
on port 5464 and forwards API calls to port 6464. Run `./dev.sh validate`
for lint, type checks, unit tests and the UI build.

On Windows use `.\dev.ps1` with the same commands. Without `dev.sh`,
`pip install -e ".[dev]"`, then `python -m fanscut serve`. To get the UI from
the Python server, run `npm run build` in `ui/` first.

## First start

1. FansCut connects to Plex, Radarr and Sonarr on the same computer by itself. If it finds
   none, the first page asks where your films are: choose **Set it up yourself** for a
   folder, or for apps on another computer.
2. The [ready-made movies](virtual-movies.md#ready-made) you have the films for are on the
   first page. **Add to Plex** puts one in your Plex, and **Add all to Plex** puts all of
   them there. If Plex needs a program for that first, the page names it.

## CLI

There's also a small CLI:

```text
fanscut serve | scan | doctor | fillers refresh | recipe ai
```

`fanscut` without a command is the same as `fanscut serve`.

`fanscut recipe validate --file` checks a timeline cut offline (see
[Timeline cuts](timelines.md)).

## Next steps

- [Configuration](configuration.md): sources, paths, secrets and defaults.
- [Security](security.md): read this before you open the port to other
  machines.
