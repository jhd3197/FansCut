// The page behind a cut's link: what it is, what it needs, and a way into FansCut.
const esc = (s) => String(s).replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
const plural = (n, one) => `${n} ${one}${n === 1 ? '' : 's'}`;

export function length(seconds) {
  const m = Math.max(1, Math.round(seconds / 60));
  return m < 60 ? `${m} min` : `${Math.floor(m / 60)} h${m % 60 ? ` ${m % 60} min` : ''}`;
}

export function what({ made, type, count, sources, seconds }) {
  const show = sources.some((s) => s.episodes);
  const n = made === 'scenes' ? plural(count, 'scene') : show ? plural(count, 'episode') : plural(count, 'film');
  return `${type === 'teaser' ? 'Teaser, ' : ''}${n}${made === 'scenes' ? '' : ' in one'}, ${length(seconds)}`;
}

const need = (s) => esc(s.title + (s.episodes ? `, ${plural(s.episodes, 'episode')}` : s.edition ? `, ${s.edition}` : '') + (s.optional ? ' (only for one version)' : ''));

const CSS = `
:root{color-scheme:dark}
body{margin:0;background:#0A1A21;color:#F5FAFC;font:16px/1.5 "DM Sans",system-ui,sans-serif}
main{max-width:640px;margin:0 auto;padding:56px 20px 72px}
h1{margin:0 0 8px;font:700 clamp(32px,7vw,48px)/1.08 Outfit,system-ui,sans-serif;text-wrap:balance}
h2{margin:36px 0 10px;font:600 20px/1.2 Outfit,system-ui,sans-serif}
p{margin:0 0 12px;max-width:60ch;overflow-wrap:anywhere}
.dim{color:#A9BDC7}
ul{margin:0;padding:0;list-style:none}
li{padding:9px 0;border-top:1px solid #1B3A47;overflow-wrap:anywhere}
li:first-child{border-top:0}
.go{display:flex;flex-wrap:wrap;gap:10px;margin-top:24px}
a{color:#7FD6F7}
a.btn{padding:10px 18px;border-radius:8px;border:1px solid #234453;color:#F5FAFC;font-weight:600;text-decoration:none}
a.main{border-color:#00AEEF;background:#00AEEF;color:#04202C}
a:focus-visible{outline:2px solid #FFBE98;outline-offset:3px}`;

const html = (title, about, body) => `<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>${esc(title)}</title><meta name="description" content="${esc(about)}">
<meta property="og:title" content="${esc(title)}"><meta property="og:description" content="${esc(about)}">
<style>${CSS}</style></head><body><main>${body}</main></body></html>`;

const GET = 'https://github.com/jhd3197/FansCut';

export const cutPage = (id, e) => html(`${e.name}, a FansCut cut`, e.note || what(e), `
<h1>${esc(e.name)}</h1>
<p class="dim">${esc(what(e))}${e.by ? `. Shared by ${esc(e.by)}` : ''}</p>
${e.note ? `<p>${esc(e.note)}</p>` : ''}
<div class="go"><a class="btn main" href="http://127.0.0.1:6464/community/${esc(id)}">Open in my FansCut</a><a class="btn" href="${GET}">Get FansCut</a></div>
<h2>What you need</h2>
<ul>${e.sources.map((s) => `<li>${need(s)}</li>`).join('')}</ul>
<p class="dim" style="margin-top:20px">FansCut makes this from your own files. No video is shared here, only <a href="/cuts/${esc(id)}.json">where each one starts and stops</a>.</p>`);

export const homePage = (n) => html('FansCut community', 'Cuts of films and shows you own, shared by the people who made them.', `
<h1>FansCut community</h1>
<p>${n ? `${plural(n, 'cut')} shared so far.` : 'Nobody has shared a cut yet.'} See which ones your own films can make in FansCut, under Community.</p>
<div class="go"><a class="btn main" href="http://127.0.0.1:6464/community">Open in my FansCut</a><a class="btn" href="${GET}">Get FansCut</a></div>`);

export const missingPage = () => html('Not here', 'This cut is not shared.', `
<h1>This cut isn’t here</h1><p>Its maker may have taken it down. <a href="/">All shared cuts</a></p>`);
