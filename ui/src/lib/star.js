// @ts-check
// The star on GitHub. FansCut asks for it once in a browser, after somebody got their first cut.
export const REPO = 'https://github.com/jhd3197/FansCut';
const KEY = 'fanscut.star';

/** Whether it was asked already, or the star link was used. A browser that can't remember is
 *  never asked, or it would be asked every time. */
export function starAsked() {
  try { return localStorage.getItem(KEY) !== null; } catch { return true; }
}
export function starDone() {
  try { localStorage.setItem(KEY, '1'); } catch { /* starAsked says yes then */ }
}
