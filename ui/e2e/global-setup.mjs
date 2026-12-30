// Builds the throwaway world the e2e server runs in: a temp folder with a
// config, a data and output dir, and a tiny media library for the folder
// source. Run by playwright.config.js just before `python -m fanscut serve`
// (as part of the webServer command, so it always precedes the server).
//
// Usage: node e2e/global-setup.mjs   (prints nothing; exits non-zero on error)
import { execFileSync } from 'node:child_process';
import { copyFileSync, mkdirSync, rmSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { E2E_PORT, E2E_ROOT, E2E_CONFIG } from './paths.mjs';

const SHOW = 'Harbor Lights';
const EPISODES = [
  ['Season 01', 'Harbor Lights - S01E01.mkv'],
  ['Season 01', 'Harbor Lights - S01E02.mkv'],
  ['Season 01', 'Harbor Lights - S01E03.mkv'],
  ['Season 02', 'Harbor Lights - S02E01.mkv'],
];

rmSync(E2E_ROOT, { recursive: true, force: true });
const media = join(E2E_ROOT, 'media');
mkdirSync(media, { recursive: true });
const clip = join(E2E_ROOT, 'episode.mkv');
execFileSync('ffmpeg', ['-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=size=160x120:rate=12',
  '-t', '6', '-an', '-c:v', 'libx264', '-g', '12', clip]);
for (const [season, file] of EPISODES) {
  const dir = join(media, SHOW, season);
  mkdirSync(dir, { recursive: true });
  copyFileSync(clip, join(dir, file));
}
// Films for virtual movies: two that fit together and one with a larger picture. The ids are
// a real series', so the series finder has something to find.
const movies = join(E2E_ROOT, 'movies');
for (const [name, size, tone] of [['Tide Pool (2001) {tmdb-862}', '160x120', 300], ['Tide Pool Two (2003) {tmdb-863}', '160x120', 500],
  ['Tide Pool Three (2005) {tmdb-10193}', '320x240', 700]]) {
  mkdirSync(join(movies, name), { recursive: true });
  execFileSync('ffmpeg', ['-v', 'error', '-f', 'lavfi', '-i', `testsrc2=size=${size}:rate=12`,
    '-f', 'lavfi', '-i', `sine=frequency=${tone}:sample_rate=48000`, '-t', '75', '-c:v', 'libx264', '-preset', 'ultrafast',
    '-g', '12', '-c:a', 'ac3', join(movies, name, 'film.mkv')]);
}
mkdirSync(join(E2E_ROOT, 'data'), { recursive: true });
mkdirSync(join(E2E_ROOT, 'output'), { recursive: true });

// JSON is valid YAML, so the config needs no YAML writer.
const config = {
  server: { host: '127.0.0.1', port: E2E_PORT, auth: 'none' },
  paths: { data_dir: join(E2E_ROOT, 'data'), output_dir: join(E2E_ROOT, 'output') },
  library: { folder: { path: media }, movies: { path: movies } },
  marcarr: { url: '' },
  // no internet during the run: catalogues from cache only, no filler fetches
  catalogues: { offline: true },
  community: { share_url: '' },
  fillers: { use_jikan: false },
  // nothing scheduled in the background while the specs click around
  schedule: {
    prune: '', sweep_renders: '', library_refresh: '', fillers_refresh: '',
    cut_updates: '', library_check: '', categories: '',
  },
};
writeFileSync(E2E_CONFIG, `${JSON.stringify(config, null, 2)}\n`);
