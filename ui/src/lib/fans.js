// The popcorn crowd, drawn live: people in cinema seats, seen from behind. The same as on
// fanscut.com (src/cinema/fans.ts there), without what only the website does with them.
// One head is one unit, so every measure below is in heads.



const SKIN = ['#6e4636', '#4b2d23', '#8c6350', '#7d5542', '#38211a', '#94705c'];
const HAIR = ['#0b161c', '#21130d', '#442612', '#6a4417', '#331338', '#6b2520', '#53606a'];
const TOPS = ['#0d4159', '#43203b', '#532823', '#19483d', '#2f2c60', '#0a3042', '#55390f', '#3b4a52'];
const TINT = ['#d18a17', '#c4573c', '#0c8bc0', '#7f6cc4', '#d8e3e8', '#1a9277'];
const INK = '#04202c';

// Left to right, front row first. Neighbors shouldn't match.
const CAST = [
  { hair: 'long', tone: 2, color: 2, top: 1, snack: 'corn' },
  { hair: 'short', tone: 1, color: 0, top: 0, extra: 'headphones', tint: 1 },
  { hair: 'afro', tone: 4, color: 0, top: 6, finger: true },
  { hair: 'buns', tone: 0, color: 4, top: 4, snack: 'corn' },
  { hair: 'short', tone: 3, color: 3, top: 2, extra: 'cap', tint: 2 },
  { hair: 'pony', tone: 5, color: 5, top: 3, snack: 'soda' },
  { hair: 'short', tone: 0, color: 1, top: 7, extra: 'beanie', tint: 0 },
  { hair: 'bob', tone: 1, color: 0, top: 5, extra: 'cat', tint: 3, snack: 'corn' },
  { hair: 'curls', tone: 2, color: 2, top: 0 },
  { hair: 'bald', tone: 3, color: 0, top: 1, snack: 'corn' },
  { hair: 'long', tone: 5, color: 3, top: 3, extra: 'crown', tint: 0 },
  { hair: 'short', tone: 1, color: 0, top: 4, extra: 'wizard', tint: 3 },
  { hair: 'bun', tone: 2, color: 1, top: 2 },
  { hair: 'mohawk', tone: 0, color: 5, top: 5, snack: 'soda' },
  { hair: 'short', tone: 4, color: 0, top: 7, extra: 'propeller', tint: 1, kid: true },
  { hair: 'long', tone: 3, color: 0, top: 6 },
  { hair: 'short', tone: 5, color: 2, top: 0, extra: 'cowboy', tint: 0 },
  { hair: 'pony', tone: 1, color: 2, top: 1, finger: true },
  { hair: 'afro', tone: 1, color: 1, top: 3 },
  { hair: 'short', tone: 2, color: 1, top: 4, extra: 'antennae', tint: 5 },
  { hair: 'bob', tone: 0, color: 5, top: 7, snack: 'corn' },
  { hair: 'short', tone: 3, color: 0, top: 2, extra: 'horns', tint: 4 },
  { hair: 'buns', tone: 4, color: 0, top: 0 },
  { hair: 'short', tone: 5, color: 2, top: 5, extra: 'hood' },
  { hair: 'curls', tone: 1, color: 0, top: 6, extra: 'party', tint: 1 },
  { hair: 'bald', tone: 0, color: 0, top: 3, extra: 'headphones', tint: 4 },
  { hair: 'bun', tone: 3, color: 3, top: 1, snack: 'corn' },
];


const mixed = new Map ();
const mix = (a, b, k) => {
  const key = a + b + k.toFixed(3), known = mixed.get(key);
  if (known) return known;
  const n = (s, i) => parseInt(s.slice(1 + i * 2, 3 + i * 2), 16);
  const made = `rgb(${[0, 1, 2].map((i) => Math.round(n(a, i) + (n(b, i) - n(a, i)) * k)).join(' ')})`;
  mixed.set(key, made);
  return made;
};

// The screen lights people from the front and above: warm or cool on the crown of the head, and
// gone by the shoulders. One gradient is kept for each color, row and light.
const shades = new Map ();
const alpha = (hex, a) => `rgb(${[1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16)).join(' ')} / ${a})`;
function shade(c, hex, light, far, body) {
  const key = hex + light + far + body;
  let made = shades.get(key);
  if (!made) {
    if (shades.size > 1500) shades.clear();
    made = body ? c.createLinearGradient(0, 0.05, 0, 1.7) : c.createLinearGradient(0, -2.75, 0, -0.5);
    made.addColorStop(0, mix(hex, light, far + (body ? 0.2 : 0.34)));
    made.addColorStop(0.5, mix(hex, light, far + (body ? 0.06 : 0.1)));
    made.addColorStop(1, mix(hex, light, far));
    shades.set(key, made);
  }
  return made;
}
// The bright edge is the same shape again, moved a little toward the screen and drawn underneath.
const EDGE = 0.085;

// Reading a path from text is slow, so each one is read once. Numbers that move are rounded
// to a fiftieth of a head, which nobody can see and which keeps the list short.
const paths = new Map ();
const path = (parts, ...moving) => {
  let d = parts[0];
  for (let i = 0; i < moving.length; i++) d += Math.round(moving[i] * 50) / 50 + parts[i + 1];
  let made = paths.get(d);
  if (!made) { if (paths.size > 6000) paths.clear(); made = new Path2D(d); paths.set(d, made); }
  return made;
};
const oval = (x, y, rx, ry) => { const p = new Path2D(); p.ellipse(x, y, rx, ry, 0, 0, Math.PI * 2); return p; };
const round = (x, y, r) => oval(x, y, r, r);
const TORSO = path`M-2.3 5C-2.36 1.6-2.08.8-1.32.5-.96.36-.72.26-.54.1Q0 .46.54.1C.72.26.96.36 1.32.5 2.08.8 2.36 1.6 2.3 5Z`;
const NECK = path`M-.43-.9V.05Q-.5.3-.8.4L0 .9.8.4Q.5.3.43.05V-.9Z`;
// Hair that covers the ears.
const COVERED = ['long', 'bob', 'afro', 'curls'];
const SEAT = path`M-1.92 7V1.85Q-1.92 1.2-1.27 1.2H1.27Q1.92 1.2 1.92 1.85V7Z`;
const SHORT = path`M-.87-1.02C-.97-2-.56-2.33 0-2.33.56-2.33.97-2 .87-1.02.85-.74.72-.56.56-.5.3-.42-.3-.42-.56-.5-.72-.56-.85-.74-.87-1.02Z`;
const DOME = path`M-.93-1.42C-1-2.16-.56-2.5 0-2.5.56-2.5 1-2.16.93-1.42.5-1.2-.5-1.2-.93-1.42Z`;

const scallop = (cx, cy, rx, ry, n, bump, turn = 0) => {
  const p = new Path2D();
  for (let i = 0; i <= n; i++) {
    const a = turn + (i / n) * Math.PI * 2, m = a - Math.PI / n;
    const x = cx + Math.cos(a) * rx, y = cy + Math.sin(a) * ry;
    if (!i) p.moveTo(x, y); else p.quadraticCurveTo(cx + Math.cos(m) * rx * bump, cy + Math.sin(m) * ry * bump, x, y);
  }
  p.closePath();
  return p;
};
const AFRO = scallop(0, -1.5, 1.24, 1.18, 15, 1.2);
const CURLS = scallop(0, -1.42, 0.98, 1.0, 13, 1.26);
const POMPOM = scallop(0, -2.68, 0.3, 0.3, 8, 1.25);
const TUFT = scallop(0, -3.52, 0.17, 0.17, 7, 1.3);


export class Crowd {
  fans = [];
  kernels = [];
  gaze = { x: 0, y: 0 };
  width = 0;
  light = '#8fe0ff';
  /** Where the seats turn into solid floor. */
  floor = 0;
  still;

  constructor(still = false) { this.still = still; }

  /** Rows from the back (small) to the front. `base` is the neck line of the front row. */
  seat(width, base, size, rows = 3, first = 0) {
    this.width = width;
    this.fans = [];
    let who = first;
    let y = base, s = size;
    for (let row = 0; row < rows; row++) {
      const gap = s * 4.25, n = Math.ceil(width / gap) + 1, from = width / 2 - ((n - 1) / 2) * gap + (row % 2 ? gap * 0.5 : 0) - (width / n) * 0.06;
      for (let i = 0; i < n; i++) {
        const person = CAST[who++ % CAST.length], r = (k) => { const v = Math.sin((who + 1) * 91.7 * k) * 43758.5; return v - Math.floor(v); };
        this.fans.push({
          who: person, x: from + i * gap + (r(1) - 0.5) * s * 0.35, y: y + (person.kid ? s * 0.55 : (r(2) - 0.5) * s * 0.3), s: s * (person.kid ? 0.84 : 0.96 + r(3) * 0.1), row,
          yaw: 0, pitch: 0, tilt: 0, sway: 0, hop: 0, hopV: 0, arms: [0, 0], joy: 0, joyAt: 0, claps: r(8) > 0.6,
          quick: 4 + r(4) * 7, keen: 0.75 + r(5) * 0.4, phase: r(6) * 6.28, glance: 0, glanceTo: 0,
        });
      }
      if (row === 0) this.floor = y + s * 1.95;
      y -= s * 1.66; s *= 0.77;
    }
    this.fans.sort((a, b) => b.row - a.row);
  }

  /** People near x jump, throw their arms up and lose their popcorn. */
  cheer(x, power, t) {
    for (const f of this.fans) {
      const p = power * (1.15 - Math.abs(f.x - x) / Math.max(420, this.width * 0.62)) * (0.55 + Math.random() * 0.6);
      if (p < 0.34) continue;
      f.joy = Math.min(1, Math.max(f.joy, p));
      f.joyAt = t + Math.random() * 0.16;
      if (this.still) continue;
      const wild = f.who.snack === 'corn' ? 9 : Math.random() < 0.3 ? 4 : 0;
      if (this.kernels.length < 190) for (let i = 0; i < wild; i++) this.kernels.push({
        x: f.x + (Math.random() - 0.5) * f.s * 1.6, y: f.y - f.s * 0.4, vx: (Math.random() - 0.5) * f.s * 9 + (x - f.x) * 0.25, vy: -f.s * (11 + Math.random() * 9), a: Math.random() * 6, w: (Math.random() - 0.5) * 12,
        r: f.s * (0.15 + Math.random() * 0.05), row: f.row,
      });
    }
  }

  update(dt, t) {
    const ease = (rate) => 1 - Math.exp(-dt * rate);
    for (const f of this.fans) {
      if (t > f.glance) { f.glance = t + 3 + Math.random() * 9; f.glanceTo = Math.random() < 0.3 ? (Math.random() < 0.5 ? -0.9 : 0.9) : 0; }
      const looking = f.glanceTo && t > f.glance - 1.1 && f.joy < 0.1;
      const yaw = looking ? f.glanceTo : Math.max(-1.15, Math.min(1.15, ((this.gaze.x - f.x) / Math.max(320, this.width * 0.36)) * f.keen));
      const lift = Math.max(-1, Math.min(1, (this.gaze.y - (f.y - f.s * 5)) / 340));
      const before = f.yaw;
      f.yaw += (yaw - f.yaw) * ease(f.quick);
      f.pitch += (lift * 0.5 - f.pitch) * ease(5);
      f.tilt += ((yaw * 0.13 + Math.sin(t * 0.4 * f.keen + f.phase * 3) ** 3 * 0.15 + (looking ? f.glanceTo * 0.1 : 0)) - f.tilt) * ease(4);
      f.sway += ((f.yaw - before) * -7 - f.sway) * ease(6);
      const up = f.joy > 0.02 && t > f.joyAt;
      const goal = up && f.joy > 0.16 ? 1 : 0;
      f.arms[0] += ((f.joy > 0.42 || f.phase > 3.6 ? goal : 0) - f.arms[0]) * ease(up ? 13 : 5);
      f.arms[1] += ((f.joy > 0.42 || f.phase <= 3.6 ? goal : 0) - f.arms[1]) * ease(up ? 15 : 5);
      if (up) { f.joy -= dt * 0.62; if (f.hop <= 0.001 && f.joy > 0.3) f.hopV = 2.6 + f.joy * 2.6; }
      f.hopV -= dt * 17; f.hop = Math.max(0, f.hop + f.hopV * dt); if (f.hop === 0) f.hopV = 0;
    }
    for (const k of this.kernels) { k.vy += 1500 * dt; k.vx *= 1 - dt * 0.7; k.x += k.vx * dt; k.y += k.vy * dt; k.a += k.w * dt; }
    this.kernels = this.kernels.filter((k) => k.y < this.floor + 30);
  }

  draw(c, t, floorTo = 0) {
    const rim = c.createLinearGradient(0, -2.8, 0, 1.9);
    rim.addColorStop(0, this.light); rim.addColorStop(0.45, alpha(this.light, 0.9)); rim.addColorStop(0.68, alpha(this.light, 0.6)); rim.addColorStop(1, alpha(this.light, 0));
    const rows = Math.max(...this.fans.map((f) => f.row));
    for (let row = rows; row >= 0; row--) {
      const people = this.fans.filter((f) => f.row === row);
      for (const f of people) this.person(c, f, t, rim);
      for (const k of this.kernels) if (k.row === row) kernel(c, k);
      const low = Math.max(...people.map((f) => f.y + f.s * 1.95));
      c.fillStyle = row ? mix('#05293a', this.light, row * 0.05) : INK; c.fillRect(0, low, this.width, Math.max(floorTo, this.floor) - low);
      for (const f of people) this.chair(c, f, rim);
    }
    if (floorTo > this.floor) { c.fillStyle = INK; c.fillRect(0, this.floor, this.width, floorTo - this.floor); }
  }

  chair(c, f, rim) {
    const far = f.row * 0.1;
    c.save(); c.translate(f.x, f.y); c.scale(f.s, f.s);
    c.fillStyle = f.row ? mix('#05293a', this.light, far * 0.5) : INK;
    const back = c.fillStyle;
    c.globalAlpha = 0.55; c.fillStyle = rim; c.translate(0, -EDGE); c.fill(SEAT); c.translate(0, EDGE); c.globalAlpha = 1;
    c.fillStyle = back; c.fill(SEAT);
    if (f.who.snack) snack(c, f.who.snack, this.light);
    c.restore();
  }

  flat(f, hex) { return f.row ? mix(hex, this.light, f.row * 0.1) : hex; }

  person(c, f, t, rim) {
    const { who } = f, far = f.row * 0.1, light = this.light;
    const tone = (hex) => this.flat(f, hex);
    const skin = SKIN[who.tone], hair = HAIR[who.color], top = TOPS[who.top], tint = TINT[who.tint ?? 0];
    const lx = Math.max(-1, Math.min(1, (this.width / 2 - f.x) / (this.width * 0.42))) * EDGE * 0.8;
    const paint = (hex, body = false) => shade(c, hex, light, far, body);
    const shape = (p, fill, edge = 1, body = false) => {
      if (edge) { c.translate(lx * edge, -EDGE * edge); c.fillStyle = rim; c.fill(p); c.translate(-lx * edge, EDGE * edge); }
      c.fillStyle = paint(fill, body); c.fill(p);
    };
    const turn = Math.sin(f.yaw), face = Math.cos(f.yaw);
    c.save();
    c.translate(f.x, f.y + Math.sin(t * 1.3 + f.phase) * f.s * 0.03);
    c.scale(f.s, f.s);
    c.translate(0, -f.hop);
    c.lineCap = c.lineJoin = 'round';

    // arms, from the shoulder up past the head
    ([-1, 1]).forEach((side, i) => {
      const r = f.arms[i];
      if (r < 0.02) return;
      const wave = Math.sin(t * 11 + f.phase + i * 2) * 0.2 * r, both = f.claps && who.finger !== true;
      const hx = side * (both ? 0.55 + 0.42 * Math.abs(Math.sin(t * 9 + f.phase)) : 1.62) + wave, hy = 2.3 - r * (both ? 5.35 : 5.05), sx = side * 1.55, sy = 0.95;
      const ex = (hx + sx) / 2 + side * (1.05 - r * 0.45), ey = (hy + sy) / 2 + 0.25;
      const arm = (color, w) => { c.strokeStyle = color; c.lineWidth = w; c.beginPath(); c.moveTo(sx, sy); c.quadraticCurveTo(ex, ey, hx, hy); c.stroke(); };
      c.save(); c.translate(lx, -EDGE); arm(light, 0.53); c.restore(); arm(tone(top), 0.53);
      c.save(); c.translate(hx, hy); c.rotate(side * 0.16 + wave);
      if (who.finger && side === 1) {
        const glove = path`M-.62.7C-.8 0-.72-.62-.5-.72L-.42-1.9C-.4-2.3.12-2.3.14-1.9L.18-.86C.62-.84.76-.5.7 0L.56.7Z`;
        shape(glove, '#e39a1c');
      } else {
        c.strokeStyle = tone(skin); c.lineWidth = 0.2; c.beginPath();
        for (const [fx, fy] of [[-0.28, -0.58], [-0.1, -0.72], [0.1, -0.72], [0.28, -0.56]]) { c.moveTo(fx * 0.6, -0.1); c.lineTo(fx, fy); }
        c.moveTo(-side * 0.1, 0.05); c.lineTo(-side * 0.44, -0.2); c.stroke();
        c.fillStyle = tone(skin); c.beginPath(); c.ellipse(0, 0, 0.27, 0.32, 0, 0, 6.3); c.fill();
      }
      c.restore();
    });

    // shoulders
    c.fillStyle = tone(skin); c.fill(NECK);
    c.save(); c.globalAlpha = 0.28; c.fillStyle = '#000'; c.fillRect(-0.43, -0.75, 0.86, 0.55); c.restore();
    shape(TORSO, top, 1, true);

    // head
    c.translate(0, -0.2); c.rotate(f.tilt); c.translate(0, f.pitch * 0.3);
    c.translate(0, 0.2);
    // Seen from behind, a head that turns right shows its right ear, and the left one goes out of sight.
    const near = turn < 0 ? -1 : 1, turned = Math.abs(turn) > 0.34;
    const ear = (side) => { if (who.extra !== 'hood' && !COVERED.includes(who.hair)) shape(oval(side * 0.87 * face, -1.1, 0.16, 0.25), skin, 0.6); };
    ear(-near);
    if (!turned) ear(near);
    if (Math.abs(turn) > 0.2) {
      const k = turn * 1.04, p = new Path2D();
      p.moveTo(turn * 0.3, -2.06);
      p.quadraticCurveTo(k * 0.86, -2.0, k * 0.88, -1.58); p.quadraticCurveTo(k * 0.86, -1.46, k * 0.92, -1.36);
      p.quadraticCurveTo(k * 1.0, -1.2, k * 1.09, -1.08); p.quadraticCurveTo(k * 1.09, -0.97, k * 0.94, -0.96);
      p.quadraticCurveTo(k * 1.02, -0.86, k * 0.94, -0.8); p.quadraticCurveTo(k * 0.98, -0.7, k * 0.91, -0.66);
      p.quadraticCurveTo(k * 0.95, -0.42, k * 0.72, -0.35); p.quadraticCurveTo(turn * 0.4, -0.24, 0, -0.3); p.closePath();
      shape(p, skin, 0.7);
    }
    shape(oval(turn * 0.06, -1.2, 0.8, 0.96), skin, who.hair === 'bald' || who.hair === 'mohawk' ? 1 : 0);
    c.save(); c.translate(-turn * 0.34, 0);
    this.hair(c, f, hair, shape, turn);
    c.restore();
    if (turned) ear(near);
    if (who.extra) this.extra(c, f, who.extra, tint, top, shape, turn, face, t);
    c.restore();
  }

  hair(c, f, color, shape, turn) {
    const s = Math.round((f.sway * 0.9 + turn * -0.1) * 16) / 16;
    const long = (end, wide) => path`M-.93-1.1C-1.02-2.1-.54-2.38 0-2.38.54-2.38 1.02-2.1.93-1.1 1-.5 ${wide + s * 0.6} -.1 ${wide + s} ${end}Q${s} ${end + 0.22} ${-wide + s} ${end}C${-wide + s * 0.6} -.1-1-.5-.93-1.1Z`;
    const strands = (end) => {
      if (f.s < 26) return;
      c.save(); c.globalAlpha = 0.13; c.strokeStyle = this.light; c.lineWidth = 0.05; c.beginPath();
      for (const x of [-0.5, -0.18, 0.18, 0.5]) { c.moveTo(x * 0.35, -2.15); c.quadraticCurveTo(x * 1.35, -1.6, x * 1.1 + s * (end > 0 ? 0.8 : 0), end); }
      c.stroke(); c.restore();
    };
    switch (f.who.hair) {
      case 'short': shape(SHORT, color); strands(-0.7); break;
      case 'bob': shape(long(-0.28, 1.02), color); strands(-0.4); break;
      case 'long': shape(long(1.0, 0.98), color); strands(0.8); break;
      case 'afro': shape(AFRO, color); break;
      case 'curls': shape(CURLS, color); break;
      case 'bald': {
        c.save(); c.globalAlpha = 0.3; c.fillStyle = this.light; c.beginPath(); c.ellipse(turn * 0.3 - 0.2, -1.86, 0.27, 0.12, -0.4, 0, 7); c.fill();
        c.globalAlpha = 0.35; c.strokeStyle = '#000'; c.lineWidth = 0.06; c.beginPath(); c.moveTo(-0.3, -0.42); c.quadraticCurveTo(0, -0.34, 0.3, -0.42); c.stroke(); c.restore();
        break;
      }
      case 'mohawk': shape(path`M-.2-.5-.26-2.2-.42-2.72-.12-2.6-.1-3.1.1-2.66.34-3.02.28-2.2.2-.5Z`, color); break;
      case 'bun': { shape(SHORT, color); shape(round(-turn * 0.35, -2.5, 0.46), color); break; }
      case 'buns': { for (const k of [-1, 1]) shape(round(k * 0.7 - turn * 0.1, -2.18, 0.4), color); shape(SHORT, color); strands(-0.7); break; }
      case 'pony': {
        shape(SHORT, color);
        const x = -turn * 0.5, e = s * 2.4;
        shape(path`M${x - 0.2} -1.98C${x - 0.72} -1.5 ${x - 0.52 + e * 0.5} -.6 ${x + e} .25 ${x + 0.52 + e * 0.5} -.6 ${x + 0.72} -1.5 ${x + 0.2} -1.98Z`, color);
        c.fillStyle = TINT[1]; c.fillRect(x - 0.24, -2.06, 0.48, 0.17);
      }
    }
  }

  extra(c, f, extra, tint, top, shape, turn, face, t) {
    const line = (w, color, draw) => { c.strokeStyle = color; c.lineWidth = w; c.beginPath(); draw(); c.stroke(); };
    const x = -turn * 0.12;
    switch (extra) {
      case 'headphones': {
        const band = () => { c.moveTo(-0.92 * face, -1.3); c.bezierCurveTo(-1.02 * Math.max(0.5, face), -2.74, 1.02 * Math.max(0.5, face), -2.74, 0.92 * face, -1.3); };
        c.save(); c.translate(0, -EDGE); line(0.2, this.light, band); c.restore();
        line(0.2, this.flat(f, tint), band);
        const cup = (k) => shape(path`M${k * 0.95 * face} -1.52q.2 0 .2 .2v.4q0 .2 -.2 .2q-.2 0 -.2 -.2v-.4q0 -.2 .2 -.2Z`, tint, 0.7);
        if (face > 0.86) cup(turn < 0 ? 1 : -1);
        cup(turn < 0 ? -1 : 1);
        break;
      }
      case 'cat':
        for (const k of [-1, 1]) shape(path`M${x + k * 0.24} -2.2L${x + k * 0.72} -2.98 ${x + k * 0.92} -1.88Z`, tint);
        break;
      case 'beanie': {
        shape(DOME, tint); shape(path`M-.78 -1.68h1.56q.2 0 .2 .2v.1q0 .2 -.2 .2h-1.56q-.2 0 -.2 -.2v-.1q0 -.2 .2 -.2Z`, tint, 0.7);
        c.save(); c.globalAlpha = 0.3; line(0.05, INK, () => { for (let i = -4; i < 5; i++) { c.moveTo(i * 0.2, -1.62); c.lineTo(i * 0.2, -1.24); } }); c.restore();
        c.save(); c.translate(x, 0); shape(POMPOM, tint, 0.7); c.restore();
        break;
      }
      case 'cap': {
        const brim = turn * 1.02;
        if (Math.abs(turn) > 0.25) { c.fillStyle = this.flat(f, tint); c.beginPath(); c.moveTo(brim * 0.6, -1.72); c.lineTo(brim * 1.5, -1.42); c.lineTo(brim * 1.44, -1.28); c.lineTo(brim * 0.6, -1.36); c.fill(); }
        shape(DOME, tint);
        c.fillStyle = this.flat(f, HAIR[f.who.color]); c.beginPath(); c.ellipse(-turn * 0.55, -1.36, 0.34 * face, 0.2, 0, Math.PI, 0); c.fill();
        break;
      }
      case 'wizard': {
        const bend = Math.sin(t * 1.6 + f.phase) * 0.08 + f.sway;
        shape(path`M-.86-1.86C-.5-2.8-.3-3.6 ${0.12 + bend} -4.15 ${0.3 + bend} -4.5 ${0.72 + bend} -4.42 ${0.86 + bend} -4.1 ${0.5 + bend} -4.05.5-3.3.88-1.86Z`, tint);
        shape(oval(0, -1.82, 1.62, 0.3), tint);
        c.fillStyle = '#e8b04a'; c.beginPath(); for (let i = 0; i < 10; i++) { const a = (i / 10) * 6.283 - 1.57, r = i % 2 ? 0.11 : 0.27; c.lineTo(x + 0.02 + Math.cos(a) * r, -2.72 + Math.sin(a) * r); } c.fill();
        break;
      }
      case 'cowboy': {
        shape(path`M-.84-1.76C-.86-2.5-.74-2.9-.42-2.92-.2-2.92-.12-2.74 0-2.74.12-2.74.2-2.92.42-2.92.74-2.9.86-2.5.84-1.76Z`, tint);
        c.fillStyle = INK; c.fillRect(-0.85, -2.02, 1.7, 0.2);
        shape(path`M-1.95-2.12C-1.5-1.5 1.5-1.5 1.95-2.12 1.8-1.3.9-1.42 0-1.42-.9-1.42-1.8-1.3-1.95-2.12Z`, tint);
        break;
      }
      case 'crown': shape(path`M-.72-1.98-.86-2.86-.4-2.4 0-3 .4-2.4.86-2.86.72-1.98Q0-1.8-.72-1.98Z`, tint); break;
      case 'horns': {
        for (const k of [-1, 1]) shape(path`M${k * 0.72} -1.75C${k * 1.35} -1.8 ${k * 1.52} -2.3 ${k * 1.42} -2.85 ${k * 1.2} -2.4 ${k * 1.0} -2.32 ${k * 0.66} -2.22Z`, '#cdbf9f', 0.7);
        shape(DOME, '#4c5b63'); c.fillStyle = '#323f46'; c.fillRect(-0.94, -1.62, 1.88, 0.24); c.fillRect(-0.1, -2.48, 0.2, 0.9);
        break;
      }
      case 'antennae':
        for (const k of [-1, 1]) {
          const bx = k * 0.72 + f.sway * 1.4 + Math.sin(t * 5 + k + f.phase) * 0.05 + x, by = -3.05 - f.hop * 0.2;
          line(0.08, this.flat(f, tint), () => { c.moveTo(k * 0.3 + x, -2.3); c.quadraticCurveTo(k * 0.3 + x, -2.8, bx, by); });
          shape(round(bx, by, 0.2), tint, 0.7);
        }
        break;
      case 'party': {
        shape(path`M${x - 0.52} -2.12L${x + 0.05} -3.5 ${x + 0.58} -2.12Q${x} -1.92 ${x - 0.52} -2.12Z`, tint);
        c.save(); c.translate(x + 0.05, 0); shape(TUFT, '#e8b04a', 0.7); c.restore();
        break;
      }
      case 'propeller': {
        shape(DOME, tint); c.fillStyle = '#d8a02c'; c.save(); c.clip(DOME); c.fillRect(-0.32, -3, 0.64, 2); c.restore();
        line(0.09, INK, () => { c.moveTo(0, -2.46); c.lineTo(0, -2.72); });
        const w = Math.cos(t * (2 + f.joy * 40) + f.phase) * 0.78; c.fillStyle = '#0c8bc0'; c.beginPath(); c.ellipse(0, -2.76, Math.abs(w) + 0.05, 0.1, 0, 0, 7); c.fill();
        break;
      }
      case 'hood': shape(path`M-1.06-.2C-1.2-1.4-1.05-2.3-.3-2.62-.1-2.7.1-2.7.3-2.62 1.05-2.3 1.2-1.4 1.06-.2.7.35-.7.35-1.06-.2Z`, top); break;
    }
  }
}

function snack(c, kind, light) {
  c.save(); c.translate(2.12, 1.55);
  if (kind === 'corn') {
    c.fillStyle = '#f3dca6'; for (const [x, y, r] of [[-0.34, -0.86, 0.2], [-0.05, -0.98, 0.24], [0.28, -0.88, 0.21], [-0.18, -0.74, 0.2], [0.14, -0.74, 0.2]]) { c.beginPath(); c.arc(x, y, r, 0, 7); c.fill(); }
    c.beginPath(); c.moveTo(-0.56, -0.74); c.lineTo(0.56, -0.74); c.lineTo(0.42, 0.55); c.lineTo(-0.42, 0.55); c.closePath(); c.fillStyle = '#e8eef0'; c.fill();
    c.fillStyle = '#c4573c'; for (const x of [-0.42, 0, 0.42]) { c.beginPath(); c.moveTo(x - 0.11, -0.74); c.lineTo(x + 0.11, -0.74); c.lineTo(x * 0.75 + 0.08, 0.55); c.lineTo(x * 0.75 - 0.08, 0.55); c.fill(); }
  } else {
    c.strokeStyle = '#c4573c'; c.lineWidth = 0.1; c.beginPath(); c.moveTo(0.05, -0.7); c.lineTo(0.12, -1.35); c.lineTo(0.42, -1.5); c.stroke();
    c.beginPath(); c.moveTo(-0.38, -0.66); c.lineTo(0.38, -0.66); c.lineTo(0.28, 0.6); c.lineTo(-0.28, 0.6); c.closePath(); c.fillStyle = '#0c8bc0'; c.fill();
    c.fillStyle = light; c.fillRect(-0.44, -0.78, 0.88, 0.14);
  }
  c.restore();
}

function kernel(c, k) {
  c.save(); c.translate(k.x, k.y); c.rotate(k.a); c.fillStyle = '#fff1cf';
  for (const [x, y, r] of [[-0.62, 0.1, 0.72], [0.5, -0.35, 0.86], [-0.2, -0.62, 0.62], [0.35, 0.5, 0.6]]) { c.beginPath(); c.arc(x * k.r, y * k.r, r * k.r, 0, 7); c.fill(); }
  c.fillStyle = '#e3c07a'; c.beginPath(); c.ellipse(-0.1 * k.r, 0.18 * k.r, 0.42 * k.r, 0.2 * k.r, 0.7, 0, 7); c.fill();
  c.restore();
}
