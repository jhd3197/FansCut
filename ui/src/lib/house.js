// Rows of seats along the bottom of a canvas, with the popcorn crowd in them. They look where the
// pointer is, and cheer() makes them jump and throw their popcorn.
import { Crowd } from './fans.js';

const WIDEST = 2560; // pixels drawn across; a 4K screen stretches them a little, and stays quick
export const headSize = (w) => Math.max(24, Math.min(84, w / 36));

// `rows`: of seats; `first`: who sits first; `size`: of a head, from the width.
export function house(canvas, { rows = 3, first = 0, size = headSize } = {}) {
  const c = canvas.getContext('2d');
  const still = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const crowd = new Crowd(still);
  let W = 0; let H = 0; let t = 0; let last = 0; let raf = 0;
  let cost = 0; // of one picture, in ms

  const draw = () => { if (W) { c.clearRect(0, 0, W, H); crowd.draw(c, t, H); } };
  const layout = () => {
    W = canvas.clientWidth; H = canvas.clientHeight;
    if (!W || !H) return;
    const dpr = Math.min(2, devicePixelRatio || 1, WIDEST / W);
    canvas.width = Math.round(W * dpr); canvas.height = Math.round(H * dpr);
    c.setTransform(dpr, 0, 0, dpr, 0, 0);
    const s = size(W);
    crowd.seat(W, H - s * 1.95, s, rows, first);
    crowd.gaze = { x: W / 2, y: -200 };
    draw();
  };
  const frame = (now) => {
    raf = requestAnimationFrame(frame);
    // sixty pictures a second while they jump, thirty when they sit or on a slow computer
    const lively = crowd.kernels.length || crowd.fans.some((f) => f.joy > 0.02);
    if (now - last < (lively && cost < 9 ? 15 : 30)) return;
    const dt = Math.min(0.05, (now - last) / 1000 || 0.016);
    last = now; t += dt;
    crowd.update(dt, t);
    draw();
    cost += (performance.now() - now - cost) * 0.1;
  };
  const look = (e) => { const r = canvas.getBoundingClientRect(); crowd.gaze = { x: e.clientX - r.left, y: e.clientY - r.top }; };
  const seen = new ResizeObserver(() => { if (canvas.clientWidth !== W || Math.abs(canvas.clientHeight - H) > 1) layout(); });
  seen.observe(canvas);
  layout();
  if (!still) { addEventListener('pointermove', look, { passive: true }); raf = requestAnimationFrame(frame); }

  return {
    // `at`: 0 (left) to 1 (right)
    cheer(at, power = 1) {
      crowd.cheer(at * W, power, t);
      if (still) { for (const f of crowd.fans) if (f.joy) f.arms = [1, 1]; draw(); }
    },
    stop() { cancelAnimationFrame(raf); seen.disconnect(); removeEventListener('pointermove', look); },
  };
}
