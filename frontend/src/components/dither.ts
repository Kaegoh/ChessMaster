// Ordered (Bayer 4x4) dither for chart fills: square dots whose density grows with the distance from the
// baseline, so a fill is densest under the line and thins out toward the axis. Pure maths; Charts.tsx draws it.

export const BAYER = [0, 8, 2, 10, 12, 4, 14, 6, 3, 11, 1, 9, 15, 7, 13, 5];
// Dot size in pixels, and the number of density levels (pattern 1 is the sparsest)
export const DPX = 2;
export const DMAX = 10;
export const TILE = 4 * DPX;

export type DitherSet = 'b' | 's';
// b: accent blue (this player), s: slate (table trend lines)
export const DITHER_COLORS: Record<DitherSet, string> = { b: 'rgba(47,107,240,.62)', s: 'rgba(91,101,119,.5)' };

export const patternId = (set: DitherSet, level: number) => `dz${set}${level}`;

// The dots lit in the 4x4 tile at a density level: `level` of the 16 cells, in Bayer order
export function patternCells(level: number): Array<{ x: number; y: number }> {
  const cells: Array<{ x: number; y: number }> = [];
  BAYER.forEach((v, i) => {
    if (v < level) cells.push({ x: (i % 4) * DPX, y: Math.floor(i / 4) * DPX });
  });
  return cells;
}

export interface Band {
  y: number;
  h: number;
  level: number;
}

// Horizontal bands covering yMin..yMax (pixels, y grows downward), each with the pattern level for its
// distance from the baseline
export function ditherBands(yMin: number, yMax: number, base: number): Band[] {
  const span = Math.max(base - yMin, yMax - base, 1);
  const count = Math.max(2, Math.min(DMAX, Math.floor((yMax - yMin) / (2 * DPX))));
  const bh = (yMax - yMin) / count;
  const bands: Band[] = [];
  for (let k = 0; k < count; k++) {
    const y = yMin + k * bh;
    const level = Math.max(1, Math.min(DMAX, Math.round((DMAX * Math.abs(y + bh / 2 - base)) / span)));
    // A little overlap so no hairline shows between bands
    bands.push({ y, h: bh + 0.6, level });
  }
  return bands;
}

// At most `max` values, evenly spaced, always keeping the first and the last
export function sample(vals: number[], max: number): number[] {
  if (max < 2 || vals.length <= max) return vals;
  const out: number[] = [];
  for (let i = 0; i < max; i++) out.push(vals[Math.round((i * (vals.length - 1)) / (max - 1))]);
  return out;
}

// Sparkline points across the full width, highest value `pad` pixels from the top
export function sparkPoints(vals: number[], w: number, h: number, pad = 2): Array<[number, number]> {
  if (vals.length < 2) return [];
  const lo = Math.min(...vals), hi = Math.max(...vals), r = hi - lo || 1, n = vals.length;
  return vals.map((v, i) => [(i * w) / (n - 1), pad + (h - 2 * pad) * (1 - (v - lo) / r)]);
}

export const pointsAttr = (pts: Array<[number, number]>) => pts.map(([x, y]) => `${x.toFixed(1)},${y.toFixed(1)}`).join(' ');
