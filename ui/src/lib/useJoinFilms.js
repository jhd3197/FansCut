import { useNavigate } from 'react-router';
import { api } from './api.js';
import { useAct, useFrom } from './hooks.js';

// Join films (or a whole collection) and open the new movie's page.
export function useJoinFilms() {
  const nav = useNavigate();
  const from = useFrom();
  const { act, msg, busy, clear } = useAct();
  const join = (body) => act(async () => {
    const v = await api('/virtual', { method: 'POST', body });
    nav(`/virtual/${encodeURIComponent(v.id)}`, { state: from });
  });
  return { join, msg, busy, clear };
}
