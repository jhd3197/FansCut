// The rows of people with popcorn, drawn live.
import { useEffect, useRef, useState } from 'react';
import './Crowd.css';

// When they jump, where in the row, and how hard: a small one when they sit down to watch.
const WAVES = { sit: [[450, 0.5, 0.85]], cheer: [[350, 0.5, 1.5], [1300, 0.25, 1.3], [2100, 0.75, 1.3]] };

// `rows`: of seats. A click on them makes them jump too.
export function Crowd({ mood, rows }) {
  const box = useRef(null);
  const [seats, setSeats] = useState(null);
  useEffect(() => {
    if (!window.Path2D) return undefined;
    let mine = null; let gone = false;
    import('../lib/house.js').then(({ house }) => {
      if (gone) return;
      mine = house(box.current, { rows });
      setSeats(mine);
    }, () => {}); // offline halfway through an update: the page works without them
    return () => { gone = true; mine?.stop(); setSeats(null); };
  }, [rows]);
  useEffect(() => {
    if (!seats) return undefined;
    const timers = WAVES[mood].map(([ms, at, power]) => setTimeout(() => seats.cheer(at, power), ms));
    return () => timers.forEach(clearTimeout);
  }, [seats, mood]);
  return <canvas ref={box} className="crowd-row" aria-hidden="true" onPointerDown={(e) => seats?.cheer(e.nativeEvent.offsetX / e.currentTarget.clientWidth, 1.3)} />;
}
