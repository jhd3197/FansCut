// The small still of each scene, made by scripts/intermissions/render.mjs --thumbs.
const THUMBS = import.meta.glob('./thumbs/*.webp', { eager: true, query: '?url', import: 'default' });
export const thumb = (style) => THUMBS[`./thumbs/${style}.webp`];
