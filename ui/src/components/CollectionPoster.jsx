import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { artUrl, artFallback } from '../lib/api.js';
import { collectionInfo, covers, defaultCover, drawCollectionPoster, posterName } from '../lib/collectionPoster.js';
import logoUrl from '../brand/logo-white.svg';
import './CollectionPoster.css';

function load(url) {
  if (!url) return Promise.resolve(null);
  const image = new Image();
  image.crossOrigin = 'anonymous';
  image.src = url;
  return image.decode().then(() => image, () => null);
}

async function panelArt(film, backdrop) {
  if (film.file) {
    const url = URL.createObjectURL(film.file);
    try { return await load(url); } finally { URL.revokeObjectURL(url); }
  }
  if (film.src) return load(film.src);
  if (backdrop && film.key) {
    const wide = await load(artUrl(film.key, 'backdrop', 1200));
    if (wide) return wide;
  }
  const ref = film.art || film.key;
  if (!ref) return null;
  return await load(artUrl(ref, 'poster', 800)) || load(artFallback(ref, 'poster', 800));
}

// `use`: what to do with the finished poster, as {label, note, onUse(jpeg)}.
export function CollectionPoster({ collection, use }) {
  const films = collection.films;
  const [name, setName] = useState(collection.name);
  const [style, setStyle] = useState(collection.style || defaultCover(films.length));
  const [color, setColor] = useState(collection.color || covers[style].color);
  const [branded, setBranded] = useState(collection.branded !== false);
  const [backdrop, setBackdrop] = useState(false);
  const [order, setOrder] = useState(() => films.map((_,i) => i));
  const [focus, setFocus] = useState(() => films.map(f => f.focus));
  const [files, setFiles] = useState({});
  const [loaded, setLoaded] = useState(null);
  const canvas = useRef(null);
  const uploads = useRef(null);
  const [panel, setPanel] = useState(0);
  const [count, setCount] = useState(collection.count ?? collectionInfo(films).count);
  const [span, setSpan] = useState(collection.span ?? collectionInfo(films).span);
  const [busy, setBusy] = useState(false);
  const slots = covers[style].slots;
  const selection = useMemo(() => ({
    sources: order.slice(0, slots).map(i => ({ ...films[i], file: files[i] ?? films[i].file })),
    backdrop,
  }), [films, files, backdrop, order, slots]);
  const ready = loaded?.selection === selection;
  const selected = order[panel];
  const full = style === 'double' || style === 'archive';
  const positions = useMemo(() => order.map((index, i) => {
    if (focus[index] != null) return focus[index];
    if (style === 'velocity') return i === 0 ? .23 : .34;
    return style === 'ribbon' ? .43 : .5;
  }), [focus, order, style]);

  useEffect(() => {
    let cancelled = false;
    Promise.all([
      Promise.all(selection.sources.map(f => panelArt(f, selection.backdrop))),
      load(logoUrl),
      ...['700 40px Oswald', '800 40px Outfit', '500 18px "DM Mono"'].map(font => document.fonts.load(font).catch(() => null)),
    ]).then(([images, logo]) => {
      if (!cancelled) setLoaded({ selection, images, logo });
    });
    return () => { cancelled = true; };
  }, [selection]);

  useLayoutEffect(() => {
    if (!ready) return;
    const panels = selection.sources.map((film, i) => ({
      ...film, image: loaded.images[i], focus: positions[i],
    }));
    drawCollectionPoster(canvas.current, {
      style, name: name.trim() || collection.name, color, count, span, panels,
      logo: branded ? loaded.logo : null,
    });
  }, [ready, selection, loaded, positions, style, name, collection.name, color, count, span, branded]);

  function swap(index) {
    const next = [...order];
    next[next.indexOf(index)] = selected;
    next[panel] = index;
    setOrder(next);
  }

  async function send() {
    setBusy(true);
    try {
      await use.onUse(await new Promise(done => canvas.current.toBlob(done, 'image/jpeg', .94)));
    } finally { setBusy(false); }
  }

  function download() {
    const a = document.createElement('a');
    a.download = posterName(name.trim() || collection.name);
    a.href = canvas.current.toDataURL('image/jpeg', .94);
    a.click();
  }

  return (
    <div className="cover-editor">
      <div className="cover-proof">
        <canvas ref={canvas} width="1200" height="1800" role="img" aria-label="Collection poster preview" aria-busy={!ready} />
        {!ready && <span role="status">Loading artwork…</span>}
      </div>
      <div className="cover-controls">
        <label>Title
          <input className="inp" value={name} onChange={e => setName(e.target.value)} maxLength={120} />
        </label>
        <div className="cover-pair cover-lines">
          <label>First line<input className="inp" value={count} onChange={e => setCount(e.target.value)} maxLength={60} /></label>
          <label>Second line<input className="inp" value={span} onChange={e => setSpan(e.target.value)} maxLength={60} /></label>
        </div>
        <div className="cover-pair">
          <label>Design
            <select className="inp" aria-label="Design" value={style} onChange={e => {
              setStyle(e.target.value); setColor(covers[e.target.value].color); setPanel(0);
            }}>
              {Object.entries(covers).map(([id, design]) => <option key={id} value={id}>{design.label}</option>)}
            </select>
          </label>
          <label>Accent<input type="color" value={color} onChange={e => setColor(e.target.value)} /></label>
        </div>
        <div className="row wrap">
          <label><input type="checkbox" checked={branded} onChange={e => setBranded(e.target.checked)} /> FansCut logo</label>
          {films[0].key && <label><input type="checkbox" checked={backdrop} onChange={e => setBackdrop(e.target.checked)} /> Prefer backdrops</label>}
        </div>
        <div className="cover-art">
          <div className="row wrap">
            {selection.sources.map((film,i) => (
              <button type="button" key={order[i]} aria-label={'Edit panel ' + (i+1)} aria-pressed={panel === i}
                title={film.title} onClick={() => setPanel(i)}>{i+1}</button>
            ))}
          </div>
          <label>Artwork for panel {panel+1}
            <select className="inp" aria-label={'Artwork for panel ' + (panel+1)} value={selected} onChange={e => swap(Number(e.target.value))}>
              {films.map((f,i) => <option key={i} value={i}>{files[i]?.name || f.title}{f.year ? ' (' + f.year + ')' : ''}</option>)}
            </select>
          </label>
          <div className="row wrap">
            <input type="file" ref={uploads} hidden accept="image/png,image/jpeg,image/webp" onChange={e => {
              const file = e.target.files[0];
              if (file) setFiles({ ...files, [selected]: file });
              e.target.value = '';
            }} />
            <button className="btn btn-sm" type="button" onClick={() => uploads.current.click()}>Choose image</button>
            {files[selected] && <button type="button" className="btn btn-sm" onClick={() => setFiles({ ...files, [selected]: null })}>Restore</button>}
          </div>
          {(!full || backdrop || files[selected] || films[selected].file) && <label>Crop position
            <input type="range" min="0" max="1" step=".01" value={positions[panel]}
              onChange={e => setFocus(focus.map((v,i) => i === selected ? Number(e.target.value) : v))} />
          </label>}
          {ready && loaded.images.includes(null) && <span role="status" className="c-warn tiny">
            Missing images in panels {loaded.images.flatMap((im,i) => im ? [] : [i+1]).join(', ')}. Using film titles.
          </span>}
        </div>
        <div className="row wrap">
          {use && <button type="button" className="btn btn-primary" onClick={send} disabled={!ready || busy}>{use.label}</button>}
          <button type="button" className={`btn${use ? '' : ' btn-primary'}`} onClick={download} disabled={!ready}>Download JPEG</button>
        </div>
        <span className="tiny muted">1200 × 1800 px · {use?.note || 'Plex artwork stays unchanged.'}</span>
      </div>
    </div>
  );
}
