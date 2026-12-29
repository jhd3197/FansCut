// "Give it a star?", once, when the popcorn crowd has gone down after a cut was got. It never
// takes the focus or covers the page.
import { useEffect } from 'react';
import cheer from '../brand/crowd-cheer.webp';
import { REPO, starDone } from '../lib/star.js';
import './StarAsk.css';

export function StarAsk({ onClose }) {
  useEffect(() => {
    starDone();
    const key = (e) => { if (e.key === 'Escape' && !e.defaultPrevented) onClose(); };
    document.addEventListener('keydown', key);
    return () => document.removeEventListener('keydown', key);
  }, [onClose]);
  return (
    <section className="star-ask" aria-labelledby="star-ask">
      <img src={cheer} alt="" width="2160" height="555" />
      <h2 id="star-ask">Do you like FansCut?</h2>
      <p>It’s free. A star on GitHub helps other people find it.</p>
      <div className="star-does">
        <a className="cta s" href={REPO} target="_blank" rel="noreferrer" onClick={onClose}>Give it a star</a>
        <button type="button" className="btn btn-ghost" onClick={onClose}>No thanks</button>
      </div>
    </section>
  );
}
