import { describe, expect, it } from 'vitest';
import { BAYER, DMAX, DPX, ditherBands, patternCells, pointsAttr, sample, sparkPoints } from './dither';

describe('patternCells', () => {
  it('lights one more dot per level, each a square on the 4x4 grid', () => {
    expect(new Set(BAYER).size).toBe(16);
    for (let level = 1; level <= DMAX; level++) {
      const cells = patternCells(level);
      expect(cells).toHaveLength(level);
      for (const c of cells) {
        expect(c.x % DPX).toBe(0);
        expect(c.y % DPX).toBe(0);
        expect(c.x).toBeLessThan(4 * DPX);
        expect(c.y).toBeLessThan(4 * DPX);
      }
    }
  });
  it('keeps the dots of a sparser level in every denser one', () => {
    const key = (c: { x: number; y: number }) => `${c.x},${c.y}`;
    const dense = new Set(patternCells(8).map(key));
    expect(patternCells(3).every((c) => dense.has(key(c)))).toBe(true);
    expect(patternCells(1)).toEqual([{ x: 0, y: 0 }]);
  });
});

describe('ditherBands', () => {
  it('covers the whole height without gaps', () => {
    const bands = ditherBands(30, 280, 280);
    expect(bands).toHaveLength(DMAX);
    expect(bands[0].y).toBe(30);
    bands.slice(1).forEach((b, i) => expect(b.y).toBeLessThanOrEqual(bands[i].y + bands[i].h));
    const last = bands[bands.length - 1];
    expect(last.y + last.h).toBeGreaterThanOrEqual(280);
  });
  it('is densest far from the baseline and thins toward it', () => {
    const levels = ditherBands(30, 280, 280).map((b) => b.level);
    expect(levels[0]).toBe(DMAX);
    expect(levels[levels.length - 1]).toBe(1);
    levels.slice(1).forEach((l, i) => expect(l).toBeLessThanOrEqual(levels[i]));
  });
  it('thins toward a baseline in the middle from both sides', () => {
    const levels = ditherBands(0, 200, 100).map((b) => b.level);
    expect(levels[0]).toBe(levels[levels.length - 1]);
    expect(Math.min(...levels)).toBe(1);
    expect(levels[0]).toBeGreaterThan(levels[Math.floor(levels.length / 2)]);
  });
  it('uses fewer, never fewer than two, bands for a short fill and keeps levels in range', () => {
    expect(ditherBands(2, 22, 22)).toHaveLength(5);
    expect(ditherBands(10, 12, 12)).toHaveLength(2);
    for (const b of ditherBands(10, 10, 10)) {
      expect(b.level).toBeGreaterThanOrEqual(1);
      expect(b.level).toBeLessThanOrEqual(DMAX);
    }
  });
});

describe('sample', () => {
  it('leaves a short list alone', () => {
    expect(sample([1, 2, 3], 40)).toEqual([1, 2, 3]);
  });
  it('keeps the first and last value and the requested size', () => {
    const vals = Array.from({ length: 500 }, (_, i) => i);
    const out = sample(vals, 40);
    expect(out).toHaveLength(40);
    expect(out[0]).toBe(0);
    expect(out[39]).toBe(499);
    out.slice(1).forEach((v, i) => expect(v).toBeGreaterThan(out[i]));
  });
});

describe('sparkPoints', () => {
  it('draws nothing from fewer than two values', () => {
    expect(sparkPoints([], 80, 20)).toEqual([]);
    expect(sparkPoints([1500], 80, 20)).toEqual([]);
  });
  it('spans the width, with the highest value at the top padding and the lowest at the bottom', () => {
    const pts = sparkPoints([1500, 1600, 1550], 80, 22);
    expect(pts.map((p) => p[0])).toEqual([0, 40, 80]);
    expect(pts[1][1]).toBe(2);
    expect(pts[0][1]).toBe(20);
    expect(pts[2][1]).toBe(11);
  });
  it('draws a flat line for equal values instead of dividing by zero', () => {
    const pts = sparkPoints([1500, 1500], 80, 22);
    expect(pts.every((p) => Number.isFinite(p[1]))).toBe(true);
    expect(pointsAttr(pts)).toBe('0.0,20.0 80.0,20.0');
  });
});
