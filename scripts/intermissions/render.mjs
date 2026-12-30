/**
 * node scripts/intermissions/render.mjs                             Offline gallery
 * node scripts/intermissions/render.mjs slipstream "Film B" "Film C"  Also render two cards
 * node scripts/intermissions/render.mjs --thumbs                    The small pictures the app shows
 * node scripts/intermissions/render.mjs --posters                   The posters of cuts that have none
 *
 * Requires the UI dev dependencies, Playwright Chromium or Chrome, and FFmpeg.
 * The 12-second scope frame and both silent tracks match the virtual MKV prototype.
 */
import { spawn } from 'node:child_process';
import { once } from 'node:events';
import { existsSync, mkdirSync, readFileSync, renameSync, writeFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = fileURLToPath(new URL('../../', import.meta.url));
const output = join(root, 'output/intermissions');
const thumbs = process.argv[2] === '--thumbs', posters = process.argv[2] === '--posters';
const [style, ...names] = process.argv.slice(thumbs || posters ? 3 : 2);
// Where the middle of a poster is in the scene (960 wide), and the colour under its title when
// the scene's own lower edge isn't it. ui/src/lib/intermissions/posters.js says which cut gets which.
const POSTERS = {
  orbit: [606], spellbound: [698], firefly: [480], dragonfire: [712], jumpgate: [697], silhouette: [724],
  vespers: [752], cutaway: [696, '#0c0808'], threshold: [728], nightwatch: [710],
  secondwind: [790, '#10243a'], ronin: [718], skyrail: [250], saddle: [692, '#ecd8ac'], outlaw: [742],
  paintedsky: [560], landfall: [756, '#dcc592'], blacksail: [697], sunvault: [700], apex: [742, '#141517'],
  house: [480], popcorn: [728, '#ffcf3c'], vinyl: [760, '#17121a'], timepiece: [700], daybreak: [716],
  tide: [740, '#0d4a5e'], bluehour: [705], northlight: [700], atrium: [724], windowseat: [704, '#3b2c4d'],
  fold: [724],
};
const LOGO = ['popcorn', 'vinyl'];  // the bucket and the label have one printed on
const read = name => readFileSync(new URL(name, import.meta.url), 'utf8');
const art = join(root, 'ui/src/lib/intermissions');  // the scenes live with the app that draws them
const template = read('preview.html');
const styles = Array.from(template.matchAll(/<button value="(\w+)"/g), match => match[1]);
if (style && (!styles.includes(style) ||
    !names.length || names.some(name => !name.trim()))) {
  throw Error('Expected a style (' + styles.join(', ') + ') followed by one or more film titles.');
}
const html = template
  .replaceAll(/FONT\(([-\w]+)\)/g, (_, file) =>
    'data:font/woff2;base64,' + readFileSync(join(root, 'ui/src/fonts', file+'.woff2')).toString('base64'))
  .replace('/* CARDS */', () => readFileSync(join(art, 'cards.js'), 'utf8').replace('export function', 'function'))
  .replace('/* BRAND */', () => JSON.stringify(read('../../ui/src/brand/logo-white.svg')));
mkdirSync(output, {recursive: true});
writeFileSync(join(output, 'index.html'), html);
console.log('Gallery:', join(output, 'index.html'));

if (style || thumbs || posters) {
  const { chromium } = createRequire(join(root, 'ui/package.json'))('playwright');
  const browser = await chromium.launch({
    executablePath: process.env.CHROME_PATH,
    channel: !process.env.CHROME_PATH && !existsSync(chromium.executablePath()) ? 'chrome' : undefined,
  });
  try {
    const page = await browser.newPage();
    await page.emulateMedia({ reducedMotion: 'reduce' });
    await page.setContent(html);
    await page.evaluate(() => document.fonts.ready);
    if (thumbs) {
      mkdirSync(join(art, 'thumbs'), {recursive: true});
      for (const name of styles) {
        const data = await page.evaluate(name => {
          const canvas = document.querySelector('canvas');
          draw(canvas, name, 4.4, 'Your next film');
          const small = document.createElement('canvas');
          small.width = 480; small.height = 204;
          const c = small.getContext('2d');
          c.imageSmoothingQuality = 'high';
          c.drawImage(canvas, 0, 0, 480, 204);
          return small.toDataURL('image/webp', .8).split(',')[1];
        }, name);
        writeFileSync(join(art, 'thumbs', name + '.webp'), Buffer.from(data, 'base64'));
      }
      console.log(styles.length, 'thumbs in', join(art, 'thumbs'));
    }
    if (posters) {
      mkdirSync(join(art, 'posters'), {recursive: true});
      for (const [name, [middle, under]] of Object.entries(POSTERS)) {
        const data = await page.evaluate(({name, middle, under, logo}) => {
          // the picture only: no words, no logo, none of the thin lines that go with them
          const g = CanvasRenderingContext2D.prototype, {fillText, fill, fillRect} = g;
          g.fillText = () => {};
          g.fill = function (...a) { if (logo || a[1] !== 'evenodd') fill.apply(this, a); };
          g.fillRect = function (x, y, w, h) { if (h > 2 || w < 12) fillRect.call(this, x, y, w, h); };
          const canvas = document.querySelector('canvas');
          draw(canvas, name, 4.4, ' ');
          Object.assign(g, {fillText, fill, fillRect});
          const k = canvas.width / 960, poster = document.createElement('canvas');
          poster.width = 480; poster.height = 720;
          const c = poster.getContext('2d');
          c.imageSmoothingQuality = 'high';
          // the lower edge as one colour, for the title to stand on
          c.drawImage(canvas, (middle-170)*k, 392*k, 340*k, 16*k, 0, 0, 1, 1);
          const edge = [...c.getImageData(0, 0, 1, 1).data].slice(0, 3);
          const ground = under || '#' + edge.map(v => v.toString(16).padStart(2, '0')).join('');
          c.drawImage(canvas, (middle-170)*k, 0, 340*k, 408*k, 0, 0, 480, 576);
          const fade = c.createLinearGradient(0, 430, 0, 576);
          fade.addColorStop(0, ground + '00');
          fade.addColorStop(1, ground);
          c.fillStyle = fade; c.fillRect(0, 430, 480, 147);
          c.fillStyle = ground; c.fillRect(0, 576, 480, 144);
          return poster.toDataURL('image/webp', .82).split(',')[1];
        }, {name, middle, under, logo: LOGO.includes(name)});
        writeFileSync(join(art, 'posters', name + '.webp'), Buffer.from(data, 'base64'));
      }
      console.log(Object.keys(POSTERS).length, 'posters in', join(art, 'posters'));
    }
    const dir = join(output, style || '');
    mkdirSync(dir, {recursive: true});
    for (const [i, name] of names.entries()) {
      const base = join(dir, 'card' + (i+1));
      const enc = spawn('ffmpeg', [
        '-v', 'error', '-y', '-f', 'image2pipe', '-framerate', '24000/1001', '-i', '-',
        '-f', 'lavfi', '-i', 'anullsrc=r=48000:cl=5.1(side):d=12',
        '-map', '0:v', '-map', '1:a', '-map', '1:a',
        '-vf', 'scale=out_color_matrix=bt709:out_range=tv,setsar=1',
        '-colorspace', 'bt709', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-crf', '16',
        '-threads:v', '4', '-preset', 'veryfast', '-g', '48',
        '-c:a', 'ac3', '-b:a', '448k', base + '.tmp.mkv',
      ], {stdio: ['pipe','ignore','inherit']});
      const done = once(enc, 'close');
      try {
        for (let frame = 0; frame < 288; frame++) {
          const data = await page.evaluate(({style, time, name}) => {
            const canvas = document.querySelector('canvas');
            draw(canvas, style, time, name);
            return canvas.toDataURL('image/jpeg', .98).split(',')[1];
          }, {style, time: frame*1001/24000, name});
          if (!enc.stdin.write(Buffer.from(data, 'base64'))) await once(enc.stdin, 'drain');
        }
      } finally {
        enc.stdin.end();
      }
      if ((await done)[0]) throw Error('FFmpeg failed for ' + name);
      renameSync(base + '.tmp.mkv', base + '.mkv');
      console.log(base + '.mkv', name);
    }
  } finally {
    await browser.close();
  }
}
