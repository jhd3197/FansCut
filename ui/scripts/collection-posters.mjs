// node ui/scripts/collection-posters.mjs collections.json output/posters
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { chromium } from '@playwright/test';
import { build } from 'vite';
import { covers, posterName } from '../src/lib/collectionPoster.js';

const [manifest, destination = 'output/posters'] = process.argv.slice(2);
if (!manifest) throw Error('Pass the path of a collection JSON file.');
const collections = JSON.parse(readFileSync(manifest, 'utf8'));
if (!Array.isArray(collections) || !collections.length) throw Error('Expected a list of collections.');
const names = new Set();
for (const item of collections) {
  if (!item.name?.trim() || !item.films?.length || (item.style && !Object.hasOwn(covers, item.style))) {
    throw Error('Each collection needs a name, films and a valid design.');
  }
  const key = posterName(item.name).toLowerCase();
  if (names.has(key)) throw Error('Duplicate output name: ' + key);
  names.add(key);
  for (const f of item.films) {
    const bytes = readFileSync(resolve(dirname(manifest), f.path));
    const type = bytes[0] === 137 ? 'png' : bytes[0] === 82 ? 'webp' : 'jpeg';
    f.src = 'data:image/' + type + ';base64,' + bytes.toString('base64');
    delete f.path;
  }
}

const root = fileURLToPath(new URL('../', import.meta.url));
const bundle = await build({
  root, configFile: false, logLevel: 'error', define: { 'process.env.NODE_ENV': '"production"' },
  build: { write: false, lib: { entry: join(root,'scripts/poster-studio.jsx'), name: 'Studio', formats: ['iife'] } },
});
const { output } = Array.isArray(bundle) ? bundle[0] : bundle;
const css = output.find(f => f.fileName.endsWith('.css')).source;
const js = output.find(f => f.type === 'chunk').code;
const html = () => `<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Collection posters · FansCut</title><style>${css}</style>
<div id="root"></div><script id="collections" type="application/json">${JSON.stringify(collections).replaceAll('<', '\\u003c')}</script>
<script>${js.replaceAll('</script', '<\\/script')}</script></html>`;

mkdirSync(destination, { recursive: true });
const browser = await chromium.launch({
  executablePath: process.env.CHROME_PATH,
  channel: !process.env.CHROME_PATH && !existsSync(chromium.executablePath()) ? 'chrome' : undefined,
});
try {
  const page = await browser.newPage();
  page.on('pageerror', err => console.error(err.message));
  await page.setContent(html());
  for (const [i, collection] of collections.entries()) {
    await page.locator('nav button').nth(i).click();
    await page.locator('canvas[aria-busy=false]').waitFor();
    if (await page.locator('.cover-art [role=status]').count()) throw Error('Unreadable art for ' + collection.name);
    const { jpeg, thumb } = await page.locator('canvas').evaluate(canvas => {
      const tile = document.createElement('canvas');
      tile.width = 120; tile.height = 180;
      tile.getContext('2d').drawImage(canvas,0,0,120,180);
      return { jpeg: canvas.toDataURL('image/jpeg',.94).split(',')[1], thumb: tile.toDataURL('image/jpeg',.9) };
    });
    collection.thumb = thumb;
    const file = join(destination, posterName(collection.name));
    writeFileSync(file, Buffer.from(jpeg, 'base64'));
    console.log(file);
  }
  writeFileSync(join(destination, 'index.html'), html());
} finally {
  await browser.close();
}
