import { useEffect, useRef } from 'react';
import { api } from './api.js';
import { useAct, usePoll } from './hooks.js';
import { GOING } from './jobs.js';
import { useApi } from './store.js';

// Looks once by itself when there are ready-made cuts, or `sets`, nobody has checked yet.
export function useFinder(unchecked, sets) {
  const q = useApi('/virtual/sets');
  const { act, msg, busy, clear } = useAct();
  const asked = useRef(false);
  const job = q.data?.job;
  const active = GOING.includes(job?.status);
  usePoll(q.reload, 2500, active);
  const { reload } = q;
  const look = () => act(async () => { await api('/virtual/sets/look', { method: 'POST' }); await reload(); });
  const fresh = Boolean(q.data) && !active && !['failed', 'cancelled'].includes(job?.status) && (unchecked || (sets && q.data.sets.some((s) => s.state === 'unchecked')));
  useEffect(() => {
    if (!fresh || asked.current) return;
    asked.current = true;
    api('/virtual/sets/look', { method: 'POST' }).then(reload, () => {});
  }, [fresh, reload]);
  return { q, job, active, look, act, msg, busy, clear };
}

// The ready-made cuts this library has films for, and the search that says what each one takes.
export function useReadyMade({ sets = true } = {}) {
  const made = useApi('/virtual/ready', { quiet: true });
  const ready = made.data?.ready || [];
  const unchecked = ready.some((r) => !r.checked);
  const finder = useFinder(unchecked, sets);
  const { active } = finder;
  const { reload } = made;
  usePoll(reload, 5000, active && unchecked);
  useEffect(() => { if (unchecked && !active) reload(); }, [unchecked, active, reload]);
  return { ready, finder };
}
