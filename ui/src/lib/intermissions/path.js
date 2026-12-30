// @ts-check
// A stand-in for an SVG <path> where there is no page: its length and the points along it.
// It reads what the scenes use: M, C and Q with absolute numbers.
const STEPS = 200; // straight pieces per curve

export function measuredPath() {
  /** @type {{x: number, y: number, at: number}[]} */
  let points = [];
  const add = (x, y) => {
    const last = points[points.length - 1];
    points.push({ x, y, at: last ? last.at + Math.hypot(x - last.x, y - last.y) : 0 });
  };
  return {
    setAttribute(name, d) {
      if (name !== 'd') return;
      points = [];
      for (const [, kind, rest] of d.matchAll(/([A-Za-z])([^A-Za-z]*)/g)) {
        const n = rest.match(/-?[\d.]+/g).map(Number);
        const from = points[points.length - 1];
        if (kind === 'M') add(n[0], n[1]);
        else if (kind === 'C' || kind === 'Q') {
          const [x3, y3] = n.slice(-2);
          // a curve with one handle, as one with two
          const [x1, y1, x2, y2] = kind === 'C' ? n
            : [from.x + (n[0] - from.x) * 2 / 3, from.y + (n[1] - from.y) * 2 / 3, x3 + (n[0] - x3) * 2 / 3, y3 + (n[1] - y3) * 2 / 3];
          for (let i = 1; i <= STEPS; i += 1) {
            const t = i / STEPS;
            const u = 1 - t;
            const mix = (a, b, c, e) => u ** 3 * a + 3 * u * u * t * b + 3 * u * t * t * c + t ** 3 * e;
            add(mix(from.x, x1, x2, x3), mix(from.y, y1, y2, y3));
          }
        } else throw new Error(`path command ${kind} is not known here`);
      }
    },
    getTotalLength: () => points[points.length - 1].at,
    getPointAtLength(length) {
      const end = points[points.length - 1];
      if (length <= 0) return { x: points[0].x, y: points[0].y };
      if (length >= end.at) return { x: end.x, y: end.y };
      const i = points.findIndex((p) => p.at >= length);
      const [a, b] = [points[i - 1], points[i]];
      const k = (length - a.at) / (b.at - a.at || 1);
      return { x: a.x + (b.x - a.x) * k, y: a.y + (b.y - a.y) * k };
    },
  };
}
