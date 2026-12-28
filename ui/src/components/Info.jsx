// The (i) next to a title: help text you ask for instead of a line under every heading.
// Shows under the mouse; a click or tap keeps it open until Escape or a click elsewhere.
// Not for warnings or anything a person must read before pressing a button.
import { useEffect, useId, useLayoutEffect, useRef, useState } from 'react';
import './Info.css';

export function Info({ about, children }) {
  const [kept, setKept] = useState(false);
  const [over, setOver] = useState(false);
  const box = useRef(null);
  const pop = useRef(null);
  const id = useId();
  const open = kept || over;
  useEffect(() => {
    if (!open) return undefined;
    const away = (e) => { if (!box.current?.contains(e.target)) setKept(false); };
    const esc = (e) => {
      if (e.key !== 'Escape') return;
      e.stopPropagation(); // a dialog around it stays open
      setKept(false);
      setOver(false);
    };
    document.addEventListener('mousedown', away);
    document.addEventListener('keydown', esc, true);
    return () => { document.removeEventListener('mousedown', away); document.removeEventListener('keydown', esc, true); };
  }, [open]);
  // near the right edge it moves left, so it never leaves the window
  useLayoutEffect(() => {
    const el = pop.current;
    if (!open || !el) return;
    el.style.setProperty('--shift', '0px');
    const past = el.getBoundingClientRect().right - (document.documentElement.clientWidth - 12);
    if (past > 0) el.style.setProperty('--shift', `${-past}px`);
  }, [open]);
  const mouse = (on) => (e) => { if (e.pointerType === 'mouse') setOver(on); };
  return (
    <span className="info" ref={box} onPointerEnter={mouse(true)} onPointerLeave={mouse(false)}>
      <button type="button" className="info-btn" aria-label={about ? `About ${about}` : 'More about this'}
        aria-expanded={open} aria-controls={open ? id : undefined} onClick={() => setKept((k) => !k)}>
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true">
          <circle cx="12" cy="12" r="10" /><path d="M12 16v-4M12 8h.01" />
        </svg>
      </button>
      {open && <span id={id} ref={pop} className="info-pop" role="note">{children}</span>}
    </span>
  );
}

/** A page title with its (i). */
export function PageTitle({ children, info }) {
  return (
    <div className="title-row">
      <h1>{children}</h1>
      {info && <Info about={typeof children === 'string' ? children : undefined}>{info}</Info>}
    </div>
  );
}
