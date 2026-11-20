// Arithmetic for the player Analysis tab. The figures themselves come from GET /players/{username}/analysis.

// Mean of each value and up to `window - 1` values before it: the trend line through noisy per-game accuracy
export function rolling(vals: number[], window = 10): number[] {
  const out: number[] = [];
  let sum = 0;
  vals.forEach((v, i) => {
    sum += v;
    if (i >= window) sum -= vals[i - window];
    out.push(sum / Math.min(i + 1, window));
  });
  return out;
}

// The lower end of the accuracy axis: the lowest value drawn, rounded down to a ten, at most 90 and at least 0
export function axisFloor(vals: number[]): number {
  if (!vals.length) return 0;
  return Math.max(0, Math.min(90, Math.floor(Math.min(...vals) / 10) * 10));
}

// Percent of the whole for each part, 0 when the whole is empty
export function shares(parts: number[]): number[] {
  const total = parts.reduce((a, b) => a + b, 0);
  return parts.map((p) => (total ? (100 * p) / total : 0));
}

// The index of the point nearest a horizontal position inside a plot `width` wide holding `n` evenly spaced points
export function nearestIndex(x: number, width: number, n: number): number {
  if (n < 2 || width <= 0) return 0;
  return Math.max(0, Math.min(n - 1, Math.round((x / width) * (n - 1))));
}
