import { useNavigate } from 'react-router';
import { api } from './api.js';
import { rise } from './crowd.js';
import { useAct, useFrom } from './hooks.js';
import { toast } from './toast.js';
import { leftOut } from './virtual.js';

// Join films (or a whole collection, or what a cut file says) and open the new movie's page.
export function useJoinFilms() {
  const nav = useNavigate();
  const from = useFrom();
  const { act, msg, busy, clear } = useAct();
  // toPlex: ask for it in Plex at once; that waits until the movie is prepared
  const join = (body, toPlex = false) => act(async () => {
    const v = await api(body.cut || body.ready ? '/virtual/from-cut' : '/virtual', { method: 'POST', body });
    if (v.missing?.length) toast(leftOut(v.missing), { ok: false, ms: 15000 });
    if (toPlex) await api(`/virtual/${encodeURIComponent(v.id)}/plex`, { method: 'POST', body: {} });
    rise({ mood: 'sit' });
    nav(`/virtual/${encodeURIComponent(v.id)}`, { state: from });
  });
  return { join, msg, busy, clear };
}
