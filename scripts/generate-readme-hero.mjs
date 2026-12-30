/**
 * node scripts/generate-readme-hero.mjs            Render the loop and the still
 * node scripts/generate-readme-hero.mjs 1 4 8.5    Preview single times in work/fc-hero/
 *
 * Three films, the scenes somebody picks from them, and the new movie, with the popcorn crowd in
 * front. The crowd and the pictures are the app's own (ui/src/lib), so nothing here is from a real
 * film. The GIF and the still go in docs/screenshots/, an MP4 stays in work/fc-hero/.
 * Needs `npm ci` in ui/, FFmpeg, and Chrome or Edge (or CHROME_PATH).
 */
import { execFileSync } from 'node:child_process';
import { mkdirSync, rmSync, writeFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { join } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const root = fileURLToPath(new URL('../', import.meta.url));
const need = createRequire(join(root, 'ui/package.json'));
const { chromium } = need('@playwright/test');
const { createServer } = await import(pathToFileURL(join(root, 'ui/node_modules/vite/dist/node/index.js')).href);
const work = join(root, 'work/fc-hero');
const frames = join(work, 'frames');
const out = join(root, 'docs/screenshots/fanscut-hero');
const SECONDS = 11.5, FPS = 20, STILL = 9.35;
const times = process.argv.slice(2).map(Number);

rmSync(frames, { recursive: true, force: true });
mkdirSync(frames, { recursive: true });
const server = await createServer({ root: join(root, 'ui'), configFile: false, logLevel: 'error', server: { port: 0 } });
await server.listen();
const home = server.resolvedUrls.local[0];
let browser;
for (const how of process.env.CHROME_PATH ? [{ executablePath: process.env.CHROME_PATH }] : [{}, { channel: 'chrome' }, { channel: 'msedge' }]) {
  browser = await chromium.launch(how).catch(() => null);
  if (browser) break;
}
if (!browser) throw Error('No Chrome or Edge found. Set CHROME_PATH.');
try {
  const page = await browser.newPage();
  page.on('pageerror', (e) => { throw e; });
  await page.route('**/hero.html', (r) => r.fulfill({ contentType: 'text/html', body: '<!doctype html><canvas></canvas>' }));
  await page.goto(`${home}hero.html`);
  await page.evaluate(stage, { SECONDS, FPS });
  const picture = async (i) => Buffer.from((await page.evaluate((n) => window.picture(n), i)).split(',')[1], 'base64');
  if (times.length) {
    for (const t of times) writeFileSync(join(work, `at-${t}.png`), await picture(Math.round(t * FPS)));
  } else {
    const all = Math.round(SECONDS * FPS);
    for (let i = 0; i < all; i += 1) writeFileSync(join(frames, `${String(i).padStart(4, '0')}.png`), await picture(i));
    const ffmpeg = (...args) => execFileSync('ffmpeg', ['-v', 'error', '-y', ...args], { stdio: 'inherit' });
    const input = ['-framerate', String(FPS), '-i', join(frames, '%04d.png')];
    ffmpeg(...input, '-c:v', 'libx264', '-crf', '14', '-pix_fmt', 'yuv420p', '-movflags', '+faststart', join(work, 'FansCut.mp4'));
    ffmpeg(...input, '-filter_complex', 'fps=50/3,scale=900:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=128[p];[b][p]paletteuse=dither=none:diff_mode=rectangle', '-loop', '0', `${out}.gif`);
    ffmpeg('-i', join(frames, `${String(Math.round(STILL * FPS)).padStart(4, '0')}.png`), '-frames:v', '1', '-quality', '88', `${out}.webp`);
  }
} finally {
  await browser.close();
  await server.close();
}

// Runs in the page. 1280 x 640, drawn at 1.5 times that.
async function stage({ SECONDS, FPS }) {
  let seed = 4;
  Math.random = () => (seed = seed * 16807 % 2147483647) / 2147483647; // the same loop every time
  const { Crowd } = await import('/src/lib/fans.js');
  const font = new FontFace('Outfit', 'url(/src/fonts/Outfit.woff2)', { weight: '100 900' });
  document.fonts.add(await font.load());
  const load = async (src) => { const i = new Image(); i.src = src; await i.decode(); return i; };
  const logo = await load('/src/brand/logo-ink.svg');
  const FILMS = await Promise.all(['dragonfire', 'ronin', 'sunvault'].map((n) => load(`/src/lib/intermissions/posters/${n}.webp`)));

  const W = 1280, H = 640, K = 1.5, SKY = '#00aeef', INK = '#04202c', LIT = '#fff4d6';
  const canvas = document.querySelector('canvas');
  canvas.width = W * K; canvas.height = H * K;
  const c = canvas.getContext('2d');
  const { min, max, sin, PI, round, floor } = Math;
  const mix = (a, b, p) => a + (b - a) * p;
  const at = (from, to, t) => min(1, max(0, (t - from) / (to - from)));
  const soft = (p) => p * p * (3 - 2 * p);
  const land = (p) => 1 + 2.4 * (p - 1) ** 3 + 1.4 * (p - 1) ** 2; // a little too far, then back
  const go = (from, to, t) => soft(at(from, to, t));

  // ---- the crowd: everything it does is worked out before the first picture is drawn
  const HEAD = 41, layer = () => { const el = new OffscreenCanvas(W * K, H * K); const x = el.getContext('2d'); x.scale(K, K); return x; };
  const CHEERS = [[6.05, 0.7, 1.5], [6.6, 0.25, 1.4], [8.15, 0.5, 1.6], [8.75, 0.2, 1.4], [8.95, 0.8, 1.4]];
  const crowd = new Crowd();
  crowd.seat(W, H - HEAD * 1.7, HEAD, 3, 0);
  crowd.gaze = { x: 860, y: -60 };
  const total = round(SECONDS * FPS), lead = round(0.6 * FPS), rows = [];
  let clock = 0;
  for (let i = -FPS * 3; i < total; i += 1) {
    const t = i / FPS;
    for (const [when, where, power] of CHEERS) if (i === round(when * FPS)) {
      const had = new Set(crowd.kernels);
      crowd.cheer(where * W, power, clock);
      // here the popcorn is what it is about: more of it than in the app, and up to the top
      for (const k of crowd.kernels.filter((x) => !had.has(x))) for (let n = 0; n < 2; n += 1) {
        crowd.kernels.push({ ...k, x: k.x + (Math.random() - 0.5) * 90, vx: k.vx * 1.3 + (Math.random() - 0.5) * 260, vy: -560 - Math.random() * 560, r: k.r * (1.2 + Math.random() * 0.8), row: n ? 0 : k.row });
      }
    }
    for (let k = 0; k < 3; k += 1) { clock += 1 / FPS / 3; crowd.update(1 / FPS / 3, clock); }
    // a crowd that only sits is drawn every fourth time: that halves the GIF
    const calm = !crowd.kernels.length && crowd.fans.every((f) => f.joy < 0.02 && f.arms[0] + f.arms[1] < 0.02);
    if (i >= -lead) {
      if (calm && rows.length && i % 4) rows.push(rows[rows.length - 1]);
      else { const x = layer(); crowd.draw(x, clock, H); rows.push(x.canvas); }
    }
    if (t > 7.9) crowd.gaze = { x: 640, y: -60 };
    if (t > 10.6) crowd.gaze = { x: 860, y: -60 };
  }

  // ---- pictures
  const box = (x, y, w, h, r) => { c.beginPath(); c.roundRect(x, y, w, h, r); };
  // a part of a film's picture, filling a box: `u`, `v` its middle, `z` how close
  function part(film, x, y, w, h, u, v, z) {
    const img = FILMS[film], sw = min(img.width, img.width / z), sh = sw * h / w;
    const sx = min(img.width - sw, max(0, u * img.width - sw / 2)), sy = min(img.height - sh, max(0, v * img.height - sh / 2));
    c.drawImage(img, sx, sy, sw, sh, x, y, w, h);
  }
  function say(lines, p, gone, x = 64, y = 176, size = 82) {
    if (p <= 0 || gone >= 1) return;
    c.save();
    c.font = `800 ${size}px Outfit`; c.letterSpacing = `${-size * 0.03}px`; c.fillStyle = INK;
    lines.forEach((line, i) => {
      const q = soft(min(1, max(0, p * 1.35 - i * 0.35)));
      c.globalAlpha = q * (1 - gone);
      c.fillText(line, x, y + i * size * 1.02 + (1 - q) * 34 - gone * 26);
    });
    c.restore();
  }

  // The scenes of the three films. The picked ones have their place in the new movie.
  const TW = 122, TH = 76, GAP = 12, LEFT = 566, TOP = 62;
  const LOOK = [
    [[0.4, 0.25, 1.7], [0.86, 0.42, 2.6], [0.42, 0.24, 2.4], [0.5, 0.32, 1.05], [0.62, 0.52, 2.2]],
    [[0.5, 0.3, 2.4], [0.5, 0.3, 1.1], [0.42, 0.52, 2.0], [0.82, 0.3, 2.4], [0.55, 0.42, 1.5]],
    [[0.5, 0.4, 1.05], [0.2, 0.3, 2.2], [0.5, 0.27, 1.6], [0.5, 0.42, 1.6], [0.8, 0.5, 2.4]],
  ];
  const PICKED = { '0.0': 0, '1.1': 1, '2.2': 2, '0.3': 3, '1.4': 4, '2.0': 5 };
  const SCREEN = { x: 560, y: 34, w: 650, h: 277 };
  const cut = Object.entries(PICKED).sort((a, b) => a[1] - b[1]).map(([k]) => k.split('.').map(Number));

  function scene(t) {
    c.setTransform(K, 0, 0, K, 0, 0);
    c.fillStyle = SKY; c.fillRect(0, 0, W, H);
    c.fillStyle = '#14b4f0'; // clouds, as on the website
    for (const [x, y, r] of [[1010, 210, 150], [1150, 130, 170], [1270, 250, 150], [40, 330, 110], [170, 370, 90], [610, 400, 130]]) { c.beginPath(); c.arc(x, y, r, 0, 7); c.fill(); }

    // the films
    say(['Bring your', 'own movies.'], at(0.1, 0.8, t), go(2.5, 2.75, t));
    for (let f = 0; f < 3; f += 1) {
      const p = land(at(0.15 + f * 0.18, 0.75 + f * 0.18, t)), turn = go(2.6 + f * 0.06, 3.1 + f * 0.06, t);
      if (p <= 0 || turn >= 1) continue;
      const w = 196, h = 288, x = 572 + f * 222, y = mix(-330, 40, p) + 4 * sin(t * 2.2 + f * 2);
      c.save();
      c.translate(x + w / 2, y + h / 2); c.rotate([-0.05, 0.025, 0.06][f] * (1 - turn)); c.scale(1 - 0.35 * turn, 1 - 0.7 * turn);
      c.globalAlpha = 1 - at(0.6, 1, turn);
      box(-w / 2 - 6, -h / 2 - 6, w + 12, h + 12, 16); c.fillStyle = LIT; c.fill();
      box(-w / 2, -h / 2, w, h, 11); c.clip(); c.drawImage(FILMS[f], -w / 2, -h / 2, w, w * 1.5);
      c.restore();
    }

    // their scenes: some are picked, the others fall away
    say(['Cut them', 'with AI.'], at(2.75, 3.4, t), go(5.3, 5.55, t));
    const join = go(5.0, 5.55, t), grow = go(5.6, 6.0, t), away = go(7.95, 8.3, t);
    for (let f = 0; f < 3; f += 1) for (let i = 0; i < 5; i += 1) {
      const p = land(at(2.8 + f * 0.08 + i * 0.05, 3.2 + f * 0.08 + i * 0.05, t));
      if (p <= 0) continue;
      const slot = PICKED[`${f}.${i}`], kept = slot !== undefined;
      let x = LEFT + i * (TW + GAP), y = TOP + f * (TH + GAP), w = TW, h = TH, ring = 0;
      if (kept) {
        if (grow >= 1) continue;
        ring = land(at(3.55 + slot * 0.17, 3.8 + slot * 0.17, t));
        x = mix(x, 560 + slot * 108.4, join); y = mix(y, 130, join) - 26 * sin(PI * join); w = mix(w, 108.4, join); h = mix(h, 72, join);
      } else {
        const fall = max(0, t - 4.65 - ((f * 5 + i * 3) % 7) * 0.04);
        y += 900 * fall * fall;
        if (y > H) continue;
      }
      const pad = ring * 5 * (1 - join);
      c.save();
      c.globalAlpha = min(1, max(0, p)) * (kept ? 1 - grow : 1);
      c.translate(x + w / 2, y + h / 2); c.scale(p, p);
      if (pad > 0) { box(-w / 2 - pad, -h / 2 - pad, w + pad * 2, h + pad * 2, 12); c.fillStyle = LIT; c.fill(); }
      box(-w / 2, -h / 2, w, h, mix(8, 0, join)); c.clip();
      part(f, -w / 2, -h / 2, w, h, ...LOOK[f][i]);
      if (!kept && t > 4.3) { c.globalAlpha = 0.55 * at(4.3, 4.6, t); c.fillStyle = SKY; c.fillRect(-w / 2, -h / 2, w, h); }
      c.restore();
    }

    // the new movie
    say(['Watch your', 'new movie.'], at(5.7, 6.3, t), away);
    if (grow > 0 && away < 1) {
      const s = SCREEN, w = s.w, h = mix(72, s.h, grow), y = mix(130, s.y, grow) - 420 * away * away;
      c.save();
      c.globalAlpha = min(1, grow * 1.6);
      box(s.x - 9, y - 9, w + 18, h + 18, 18); c.fillStyle = INK; c.fill();
      box(s.x, y, w, h, 10); c.clip();
      const n = max(0, (t - 5.85) / 0.36), [f, i] = cut[floor(n) % cut.length], [u, v, z] = LOOK[f][i];
      part(f, s.x, y, w, h, u, v, z * (1 + 0.05 * (n % 1)));
      c.restore();
    }

    // what it is for
    const p = at(8.2, 8.95, t), gone = go(10.95, 11.3, t);
    if (p > 0 && gone < 1) {
      const q = land(p);
      c.save();
      c.globalAlpha = min(1, p * 2) * (1 - gone); c.translate(W / 2, 92 - 20 * gone); c.scale(mix(0.7, 1, q), mix(0.7, 1, q));
      c.drawImage(logo, -106, -26, 212, 52);
      c.restore();
      c.save(); c.textAlign = 'center';
      say(['Make the cut', 'you’d rather watch.'], at(8.3, 9.0, t), gone, W / 2, 206, 84);
      c.restore();
    }
  }

  window.picture = (i) => {
    scene(i / FPS);
    c.setTransform(1, 0, 0, 1, 0, 0);
    // the last moment becomes the one before the first, so the loop has no jump
    const back = max(0, (i - (total - lead)) / lead);
    c.drawImage(rows[i + lead], 0, 0);
    if (back > 0) { c.globalAlpha = back; c.drawImage(rows[i - total + lead], 0, 0); c.globalAlpha = 1; }
    return canvas.toDataURL('image/png');
  };
}
