import { useState } from 'react';
import { fmtTime, parseTime } from '../lib/time.js';

// A time as "1:05:09.5" or plain seconds; it counts when you leave the field or press Enter.
export function TimeInput({ value, onCommit, label, width }) {
  const [text, setText] = useState(null);
  const shown = text ?? fmtTime(value, 1);
  const commit = () => {
    if (text == null) return;
    const v = parseTime(text);
    setText(null);
    if (v != null) onCommit(v);
  };
  return (
    <input className="sel mono" value={shown} aria-label={label} style={width ? { width } : undefined}
      onChange={(e) => setText(e.target.value)} onBlur={commit}
      onKeyDown={(e) => e.key === 'Enter' && e.currentTarget.blur()} />
  );
}
