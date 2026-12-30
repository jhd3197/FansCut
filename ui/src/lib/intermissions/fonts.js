// The scenes' lettering, under the names they use. A worker has none of the page's fonts.
import mono from '../../fonts/DMMono-500.woff2?url';
import oswald from '../../fonts/Oswald-700.woff2?url';
import outfit from '../../fonts/Outfit.woff2?url';

export const FONTS = [['Outfit', outfit, '100 900'], ['Mono', mono, '500'], ['Oswald', oswald, '700']];

export async function loadFonts(set, fonts) {
  await Promise.all(fonts.map(async ([name, url, weight]) => {
    const face = new FontFace(name, `url(${url})`, { weight });
    set.add(face);
    await face.load();
  }));
}
