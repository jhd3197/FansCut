// Draws what a virtual movie's intermissions still lack while its page is open: after it was
// made, or when a film was added or renamed. Then the movie is prepared again with them.
import { useEffect, useState } from 'react';
import { api } from '../api.js';
import { canDraw, drawScenes } from './draw.js';

export function useScenes(v, reload) {
  const [state, setState] = useState(null); // {need, done} or {need, error}
  // steady while they are drawn: the list of what is missing gets shorter on every look
  const need = v?.undrawn?.length && v.state !== 'blocked' ? JSON.stringify([v.id, v.style, ...v.films.map((f) => f.title)]) : '';
  useEffect(() => {
    if (!need || !canDraw()) return undefined;
    const stop = new AbortController();
    drawScenes(v.style, v.undrawn, { signal: stop.signal, onProgress: (done) => setState({ need, done }) }).then(
      () => { if (!stop.signal.aborted) reload(); },
      (e) => { if (!stop.signal.aborted) setState({ need, error: `The intermissions could not be drawn: ${e.message}` }); },
    );
    return () => stop.abort();
  }, [need]); // eslint-disable-line react-hooks/exhaustive-deps

  const again = Boolean(v?.restyle);
  useEffect(() => {
    if (again) api(`/virtual/${encodeURIComponent(v.id)}/prepare`, { method: 'POST' }).then(reload, () => {});
  }, [again]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!need) return null;
  if (!canDraw()) return { error: 'This browser can’t draw the intermissions, so a plain card plays. Open this page in a current Chrome, Edge, Firefox or Safari.' };
  return state?.need === need ? state : { done: 0 };
}
