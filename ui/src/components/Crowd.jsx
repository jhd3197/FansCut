// The popcorn crowd at the bottom of the screen. Mounted once; it comes up when something calls
// rise().
import { useCallback, useEffect, useRef, useState } from 'react';
import { Link, useLocation } from 'react-router';
import { onRise } from '../lib/crowd.js';
import { starAsked } from '../lib/star.js';
import { Crowd } from './CrowdRow.jsx';
import { StarAsk } from './StarAsk.jsx';

const STAY = { sit: 2600, cheer: 3600, line: 9000 };
const READ = 7000; // with a line to read
const GONE = 300; // how long it takes to sink, as in Crowd.css

export function CrowdMoment() {
  const [now, setNow] = useState(null); // {mood, line, to}
  const [up, setUp] = useState(false);
  const [star, setStar] = useState(false);
  const noStar = useCallback(() => setStar(false), []);
  const timer = useRef(0);
  const { pathname } = useLocation();
  const sinkIn = useCallback((ms, ask) => {
    clearTimeout(timer.current);
    timer.current = setTimeout(() => {
      setUp(false);
      timer.current = setTimeout(() => { setNow(null); if (ask && !starAsked()) setStar(true); }, GONE);
    }, ms);
  }, []);
  useEffect(() => {
    const off = onRise((m) => {
      setNow(m);
      setUp(false);
      requestAnimationFrame(() => requestAnimationFrame(() => setUp(true)));
      sinkIn(m.line ? Math.max(READ, STAY[m.mood]) : STAY[m.mood], m.mood !== 'line');
    });
    return () => { off(); clearTimeout(timer.current); };
  }, [sinkIn]);
  // a click anywhere or Escape sends them away, and the click still does what it was for
  const open = Boolean(now);
  useEffect(() => {
    if (!open) return undefined;
    const away = (e) => { if (e.type === 'keydown' ? e.key === 'Escape' : !e.target.closest?.('.crowd-line')) sinkIn(0, false); };
    // not the click that brought them up
    const t = setTimeout(() => { document.addEventListener('pointerdown', away); document.addEventListener('keydown', away); }, 0);
    return () => { clearTimeout(t); document.removeEventListener('pointerdown', away); document.removeEventListener('keydown', away); };
  }, [open, sinkIn]);
  // someone reading the line, or on its link, keeps it up
  const hold = () => { clearTimeout(timer.current); };
  const letGo = () => sinkIn(2500, now?.mood !== 'line');
  const line = now?.line && now.to !== pathname ? now.line : ''; // the movie's own page says it already
  return (
    <>
      <div className="crowd-stage" role="status">
        {now && (
          <div className={`crowd-moment is-${now.mood}${up ? ' is-up' : ''}`}>
            {now.mood !== 'line' && <Crowd mood={now.mood} />}
            {line && (
              <p className="crowd-line" onMouseEnter={hold} onMouseLeave={letGo} onFocus={hold} onBlur={letGo}>
                <span>{line}</span>
                {now.to && <Link className="cta s" to={now.to} onClick={() => sinkIn(0, false)}>{now.to === '/' ? 'See them' : 'Go to it'}</Link>}
                <button type="button" className="crowd-x" aria-label="Close" onClick={() => sinkIn(0, false)}>
                  <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" aria-hidden="true"><path d="M3 3l10 10M13 3 3 13" /></svg>
                </button>
              </p>
            )}
          </div>
        )}
      </div>
      {star && !now && <StarAsk onClose={noStar} />}
    </>
  );
}
