// Watching a cut on its page: from the films before it is made, the finished movie after that.
// Works for a cut that isn't in My cuts yet (`url`: its repo, `extra`: another one there) and for one that is (`id`).
import { useEffect, useMemo } from 'react';
import { useApi } from '../lib/store.js';
import { CutPlayer } from './CutPlayer.jsx';
import { enc } from './kit.jsx';

// What the server says to play, as the player wants it.
export function toPlay(data, ask) {
  const total = data.total || 0;
  return {
    total,
    pieces: data.pieces.map((p) => ({
      src: p.src, a: p.start, b: p.end, at: p.at, dur: p.end - p.start,
      url: `/api/cuts/preview/clip?${ask}&src=${enc(p.src)}&start=${p.start}&end=${p.end}`,
    })),
    blocks: data.scenes.map((s) => ({
      src: s.src, on: s.have, left: total ? (s.at / total) * 100 : 0, width: total ? (s.dur / total) * 100 : 0,
    })),
  };
}

// `films`: [{src, title}] of the cut; `again`: changes when there may be another movie to show.
export function CutPreview({ id, url, extra, films, again, what = 'film' }) {
  const ask = id ? `id=${enc(id)}` : `url=${enc(url)}${extra ? `&extra=${enc(extra)}` : ''}`;
  const { data, error, reload } = useApi(`/cuts/preview?${ask}`, { quiet: true });
  useEffect(() => { reload(); }, [reload, again]);
  const ready = useMemo(() => (data ? toPlay(data, ask) : null), [data, ask]);
  const order = useMemo(() => films.map((f) => f.src), [films]);
  const name = (src) => films.find((f) => f.src === src)?.title || '';
  const playable = ready?.pieces.length > 0;
  return (
    <section className="make-watch" aria-label="Preview">
      {playable ? <CutPlayer ready={ready} cover={`/api/cuts/preview/still?${ask}`} srcOrder={order} srcName={name} />
        : (
          <div className="cut2-stage make-nothing" role="status">
            {error ? <p>The preview didn’t load. <button type="button" className="txt" onClick={reload}>Try again</button></p>
              : data ? <p>You can watch it here once one of its {what}s is in your library.</p>
                : <span className="cp-spin" aria-label="Loading the preview" />}
          </div>
        )}
      {playable && <p className="make-watch-note">{data.made ? 'This is your finished movie.' : data.rough ? `Played from your ${what}s, scene after scene. Effects and its own sound come with the finished movie.` : `Played from your ${what}s, scene after scene, the way the finished movie goes.`}</p>}
    </section>
  );
}
