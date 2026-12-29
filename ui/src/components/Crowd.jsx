// The popcorn crowd at the bottom of the screen. <CrowdMoment> is mounted once and comes up when
// something calls rise(); <Crowd> is the row by itself, for the first page.
import { useCallback, useEffect, useRef, useState } from 'react';
import { Link, useLocation } from 'react-router';
import cheer from '../brand/crowd-cheer.webp';
import sit from '../brand/crowd-wait.webp';
import { onRise } from '../lib/crowd.js';
import { starAsked } from '../lib/star.js';
import { StarAsk } from './StarAsk.jsx';
import './Crowd.css';

const ART = { sit: [sit, 450], cheer: [cheer, 555] };
const STAY = { sit: 4500, cheer: 9000 };
const GONE = 700; // how long it takes to sink, as in Crowd.css

export function Crowd({ mood }) {
  const [src, h] = ART[mood];
  return <img className="crowd-row" src={src} alt="" width="2160" height={h} />;
}

export function CrowdMoment() {
  const [now, setNow] = useState(null); // {mood, line, to}
  const [up, setUp] = useState(false);
  const [star, setStar] = useState(false);
  const noStar = useCallback(() => setStar(false), []);
  const timer = useRef(0);
  const { pathname } = useLocation();
  const sinkIn = (ms) => {
    clearTimeout(timer.current);
    timer.current = setTimeout(() => {
      setUp(false);
      timer.current = setTimeout(() => { setNow(null); if (!starAsked()) setStar(true); }, GONE);
    }, ms);
  };
  useEffect(() => {
    const off = onRise((m) => {
      setNow(m);
      setUp(false);
      requestAnimationFrame(() => requestAnimationFrame(() => setUp(true)));
      sinkIn(m.line || m.mood === 'sit' ? STAY[m.mood] : 5500); // with nothing to press it needn't stay
    });
    return () => { off(); clearTimeout(timer.current); };
  }, []);
  // someone reading the line, or on its link, keeps the crowd up
  const hold = () => { clearTimeout(timer.current); };
  const letGo = () => sinkIn(2500);
  const line = now?.line && now.to !== pathname ? now.line : ''; // the movie's own page says it already
  return (
    <>
      <div className="crowd-stage" role="status">
        {now && (
          <div className={`crowd-moment is-${now.mood}${up ? ' is-up' : ''}`}>
            {line && (
              <p className="crowd-line" onMouseEnter={hold} onMouseLeave={letGo} onFocus={hold} onBlur={letGo}>
                <span>{line}</span>
                {now.to && <Link className="cta s" to={now.to} onClick={() => sinkIn(0)}>{now.to === '/' ? 'See them' : 'Go to it'}</Link>}
              </p>
            )}
            <Crowd mood={now.mood} />
          </div>
        )}
      </div>
      {star && !now && <StarAsk onClose={noStar} />}
    </>
  );
}
