import { expect, test } from 'vitest';
import { measuredPath } from './path.js';

test('gives the length of a path and the points along it', () => {
  const p = measuredPath();
  p.setAttribute('d', 'M0 0 C0 0 30 40 30 40 Q60 80 60 80');
  expect(p.getTotalLength()).toBeCloseTo(100, 3);
  const at = p.getPointAtLength(75);
  expect(at.x).toBeCloseTo(45, 1);
  expect(at.y).toBeCloseTo(60, 1);
  expect(p.getPointAtLength(-1)).toEqual({ x: 0, y: 0 });
  expect(p.getPointAtLength(1000)).toEqual({ x: 60, y: 80 });
});

test('agrees with Chrome about the route of the Landfall map', () => {
  const p = measuredPath();
  p.setAttribute('d', 'M488 310 C555 259 625 380 671 310 C710 246 539 266 575 193 C605 138 637 199 616 215 C591 234 580 166 672 169 Q735 175 779 118');
  expect(Math.abs(p.getTotalLength() - 715.633)).toBeLessThan(0.1);
  const at = p.getPointAtLength(300);
  expect(Math.hypot(at.x - 612.893, at.y - 250.697)).toBeLessThan(0.1);
});

test('says so when it can’t read a path', () => {
  expect(() => measuredPath().setAttribute('d', 'M0 0 A 1 1 0 0 0 5 5')).toThrow('path command A');
});
