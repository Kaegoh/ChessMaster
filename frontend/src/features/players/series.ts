import type { HistoryPoint, Outcome } from '../../api/types';

// Chart series and markers for the player profile, computed in the browser from ratingHistory

export type Metric = 'rating' | 'score' | 'net';
export type Range = 'all' | '14' | '7';

const DAY_MS = 86400000;

// The range toggle counts back from the player's last game, not from today
export function rangeStart(lastPlayed: string | null, range: Range): number {
  if (range === 'all' || !lastPlayed) return -Infinity;
  return Date.parse(lastPlayed) - Number(range) * DAY_MS;
}

export function inView(history: HistoryPoint[], cls: string, range: Range, lastPlayed: string | null): HistoryPoint[] {
  const from = rangeStart(lastPlayed ?? history[history.length - 1]?.playedAt ?? null, range);
  return history.filter((p) => (cls === 'all' || p.timeClass === cls) && Date.parse(p.playedAt) >= from);
}

export function record(outcomes: Outcome[]): { won: number; drew: number; lost: number } {
  const r = { won: 0, drew: 0, lost: 0 };
  for (const o of outcomes) r[o]++;
  return r;
}

// Percent score (wins plus half of draws) of a record; null with no game
export function scoreOf(r: { won: number; drew: number; lost: number }): number | null {
  const n = r.won + r.drew + r.lost;
  return n ? (100 * (r.won + r.drew / 2)) / n : null;
}

// Score over the last `window` games at each game. The first `skip` games have too little behind them
// to mean anything, so the line starts after them.
export function rollingScore(outcomes: Outcome[], window = 20, skip = 4): Array<{ i: number; y: number }> {
  const out: Array<{ i: number; y: number }> = [];
  for (let i = skip; i < outcomes.length; i++) {
    const y = scoreOf(record(outcomes.slice(Math.max(0, i - window + 1), i + 1)));
    if (y != null) out.push({ i, y });
  }
  return out;
}

// Wins minus losses so far, after each game
export function netWins(outcomes: Outcome[]): number[] {
  let n = 0;
  return outcomes.map((o) => (n += o === 'won' ? 1 : o === 'lost' ? -1 : 0));
}

// Longest run of consecutive wins; the earliest one when several tie. n = 0 (from = to = -1) with no win.
export function longestRun(outcomes: Outcome[]): { n: number; from: number; to: number } {
  let best = 0, end = -1, cur = 0;
  outcomes.forEach((o, i) => {
    if (o === 'won') {
      cur++;
      if (cur > best) {
        best = cur;
        end = i;
      }
    } else cur = 0;
  });
  return best ? { n: best, from: end - best + 1, to: end } : { n: 0, from: -1, to: -1 };
}

// Index of the win against the highest rated opponent, -1 with none
export function bestWinIndex(points: Array<Pick<HistoryPoint, 'outcome' | 'opponentRating'>>): number {
  let best = -1;
  points.forEach((p, i) => {
    if (p.outcome === 'won' && p.opponentRating != null && (best < 0 || p.opponentRating > (points[best].opponentRating as number))) best = i;
  });
  return best;
}

// Index of the first highest value, -1 for an empty list
export function peakIndex(ys: number[]): number {
  let best = -1;
  ys.forEach((y, i) => {
    if (best < 0 || y > ys[best]) best = i;
  });
  return best;
}

export interface SeriesPoint {
  p: HistoryPoint;
  y: number;
}

// The line a metric draws over the points in view (oldest first)
export function chartSeries(view: HistoryPoint[], metric: Metric): SeriesPoint[] {
  if (metric === 'rating') return view.map((p) => ({ p, y: p.rating }));
  const outcomes = view.map((p) => p.outcome);
  if (metric === 'score') return rollingScore(outcomes).map(({ i, y }) => ({ p: view[i], y }));
  return netWins(outcomes).map((y, i) => ({ p: view[i], y }));
}

// Round axis values (1, 2 or 5 times a power of ten apart) inside lo..hi, about n of them
export function niceTicks(lo: number, hi: number, n: number): number[] {
  const raw = (hi - lo || 1) / n, mag = Math.pow(10, Math.floor(Math.log10(raw))), f = raw / mag;
  const step = (f < 1.5 ? 1 : f < 3 ? 2 : f < 7 ? 5 : 10) * mag;
  const ticks: number[] = [];
  for (let v = Math.ceil(lo / step) * step; v <= hi + 1e-9; v += step) ticks.push(Math.round(v * 1e6) / 1e6);
  return ticks;
}
