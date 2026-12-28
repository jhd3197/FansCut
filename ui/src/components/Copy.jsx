// A command or a folder to take along, with a button that copies it.
import { useState } from 'react';
import './Tools.css';

export function Copy({ text, label }) {
  const [done, setDone] = useState(false);
  const copy = async () => {
    try { await navigator.clipboard.writeText(text); setDone(true); setTimeout(() => setDone(false), 1500); } catch { /* not allowed on http: the text can be selected */ }
  };
  return (
    <div className="virt-copy">
      <code>{text}</code>
      <button type="button" className="btn btn-sm" onClick={copy} aria-label={`Copy ${label}`}>{done ? 'Copied' : 'Copy'}</button>
    </div>
  );
}
