/**
 * node scripts/intermissions/render.mjs                             Offline gallery
 * node scripts/intermissions/render.mjs slipstream "Film B" "Film C"  Also render two cards
 * node scripts/intermissions/render.mjs --thumbs                    The small pictures the app shows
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
const thumbs = process.argv[2] === '--thumbs';
const [style, ...names] = process.argv.slice(thumbs ? 3 : 2);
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

if (style || thumbs) {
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
