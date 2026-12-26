// @ts-check
// Drawing intermissions: a scene is drawn here, in the browser, once for each film it
// announces, and sent to FansCut, which keeps it.
import { api } from '../api.js';

const AT_ONCE = 6; // scenes drawn side by side, on at most half the processor's cores

export const canDraw = () => typeof Worker !== 'undefined' && typeof OffscreenCanvas !== 'undefined';

// One scene as a blob of JPEGs; `tick` hears how far it is (0 to 1).
function drawn(worker, about, tick) {
  return new Promise((resolve, reject) => {
    worker.onmessage = ({ data }) => {
      if (data.error) reject(new Error(data.error));
      else if (data.blob) resolve(data.blob);
      else tick(data.done);
    };
    worker.onerror = (e) => { e.preventDefault?.(); reject(new Error('This browser could not draw the intermissions')); };
    worker.postMessage(about);
  });
}

/**
 * Draw `style` for each title and keep it on the server.
 * @param {string} style
 * @param {string[]} titles
 * @param {{ onProgress?: (done: number) => void, signal?: AbortSignal }} [opts] progress is 0 to 1
 */
export async function drawScenes(style, titles, { onProgress, signal } = {}) {
  if (!titles.length) return;
  if (!canDraw()) throw new Error('This browser can’t draw intermissions. Open this page in a current Chrome, Edge, Firefox or Safari');
  const { width, height, frames, fps } = await api('/virtual/intermissions');
  const at = titles.map(() => 0);
  const tell = (i, n) => { at[i] = n; onProgress?.(at.reduce((a, b) => a + b, 0) / titles.length); };
  const left = titles.map((_, i) => i);
  const workers = [];
  const stop = () => { for (const w of workers) w.terminate(); };
  signal?.addEventListener('abort', stop);
  const cores = (typeof navigator !== 'undefined' && navigator.hardwareConcurrency) || 4;
  try {
    await Promise.all(Array.from({ length: Math.min(AT_ONCE, Math.ceil(cores / 2), titles.length) }, async () => {
      const worker = new Worker(new URL('./worker.js', import.meta.url), { type: 'module' });
      workers.push(worker);
      while (left.length && !signal?.aborted) {
        const i = left.shift();
        const blob = await drawn(worker, { style, title: titles[i], width, height, frames, fps }, (n) => tell(i, n * 0.95));
        if (signal?.aborted) return;
        await api(`/virtual/intermissions/${encodeURIComponent(style)}?title=${encodeURIComponent(titles[i])}`, { method: 'PUT', body: blob, read: true });
        tell(i, 1);
      }
    }));
  } finally {
    stop();
    signal?.removeEventListener('abort', stop);
  }
}

// The drawing function for a preview on the page: draw(canvas, style, seconds, title).
let ready = null;
export function loadCards() {
  ready ??= Promise.all([
    import('./cards.js'), import('./fonts.js'), import('../../brand/logo-white.svg?raw'),
  ]).then(async ([cards, fonts, logo]) => {
    // the page has the others under the same names
    await fonts.loadFonts(document.fonts, fonts.FONTS.filter(([name]) => name === 'Mono'));
    await Promise.all(['600 32px Outfit', '700 69px Oswald'].map((f) => document.fonts.load(f)));
    return cards.createCards(logo.default);
  }).catch((e) => { ready = null; throw e; });
  return ready;
}

// The plain card as fanscut/virtual/cards.py makes it, for the preview.
export function drawPlain(canvas, t, title, seconds) {
  const c = canvas.getContext('2d');
  const { width, height } = canvas;
  const unit = Math.min(height, width * 9 / 16);
  c.globalAlpha = 1;
  c.fillStyle = '#0B0E14';
  c.fillRect(0, 0, width, height);
  c.globalAlpha = Math.max(0, Math.min(1, t / 0.6, (seconds - t) / 0.6));
  c.textAlign = 'center';
  c.textBaseline = 'middle';
  for (const { text, size, y, colour } of [
    { text: 'Intermission', size: 0.112, y: 0.4, colour: '#FFFFFF' },
    { text: `Next: ${title}`, size: 0.049, y: 0.55, colour: '#B8C0CC' },
    { text: `starts in ${Math.max(1, seconds - Math.floor(t))}`, size: 0.042, y: 0.64, colour: '#8A94A3' },
  ]) {
    c.font = `600 ${unit * size}px Outfit, sans-serif`;
    c.letterSpacing = '0px';
    c.fillStyle = colour;
    c.fillText(text, width / 2, height / 2 + (y - 0.5) * unit, width * 0.86);
  }
  c.globalAlpha = 1;
}
