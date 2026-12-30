// Draws one intermission off the page: every picture of it as a JPEG, in one blob.
// The scenes (cards.js) are written for a page, so what they take from it is stood in for
// here.
import { createCards } from './cards.js';
import { FONTS, loadFonts } from './fonts.js';
import { measuredPath } from './path.js';
import logo from '../../brand/logo-white.svg?raw';

globalThis.document = { createElement: () => new OffscreenCanvas(300, 150), createElementNS: measuredPath };
globalThis.DOMParser = class {
  parseFromString(svg) {
    return { querySelector: () => ({ getAttribute: () => svg.match(/<path[^>]*\sd="([^"]+)"/)[1] }) };
  }
};

let draw = null;

self.onmessage = async ({ data }) => {
  const { style, title, width, height, frames, fps } = data;
  try {
    if (!draw) {
      await loadFonts(self.fonts, FONTS);
      draw = createCards(logo);
    }
    const canvas = new OffscreenCanvas(width, height);
    canvas.getContext('2d', { alpha: false, willReadFrequently: true });
    const parts = [];
    for (let i = 0; i < frames; i += 1) {
      draw(canvas, style, i / fps, title);
      parts.push(await canvas.convertToBlob({ type: 'image/jpeg', quality: 0.95 }));
      if (i % 12 === 11) self.postMessage({ done: (i + 1) / frames });
    }
    self.postMessage({ blob: new Blob(parts, { type: 'application/octet-stream' }) });
  } catch (e) {
    self.postMessage({ error: e.message || 'drawing failed' });
  }
};
