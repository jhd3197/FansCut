// Newer versions of the cuts that came from GitHub. It is asked once an hour at most: GitHub
// limits how often that can be done.
import { useEffect, useState } from 'react';
import { api } from './api.js';

const HOUR = 3600000;
let asked = { at: 0, installs: [] };

/** For tests: forget what was asked. */
export const forgetUpdates = () => { asked = { at: 0, installs: [] }; };

// [the cuts that have a newer version, call this once one of them is updated]
export function useUpdates() {
  const [installs, setInstalls] = useState(asked.installs);
  useEffect(() => {
    if (Date.now() - asked.at < HOUR) return undefined;
    let on = true;
    asked = { at: Date.now(), installs: asked.installs };
    api('/cuts/updates').then((r) => { asked = { ...asked, installs: r.installs || [] }; if (on) setInstalls(asked.installs); }, () => {});
    return () => { on = false; };
  }, []);
  const updated = (id) => {
    asked = { ...asked, installs: asked.installs.map((u) => (u.id === id ? { ...u, update: false } : u)) };
    setInstalls(asked.installs);
  };
  return [installs.filter((u) => u.update), updated];
}
