import type { Judgement, PlyAnalysis } from '../api/types';

// Text and geometry for the move analysis the API computes (GET /games/{id}/analysis). Nothing is judged here.

// The conventional annotation after a move
export const MARK: Record<Judgement, string> = { inaccuracy: '?!', mistake: '?', blunder: '??' };
const WORD: Record<Judgement, string> = { inaccuracy: 'Inaccuracy', mistake: 'Mistake', blunder: 'Blunder' };

// "Blunder: win chance down 28.1 points"
export function judgementTitle(p: Pick<PlyAnalysis, 'judgement' | 'winLoss'>): string {
  if (!p.judgement) return '';
  return p.winLoss == null ? WORD[p.judgement] : `${WORD[p.judgement]}: win chance down ${p.winLoss.toFixed(1)} points`;
}

// "−38%": the win chance a move cost, as the critical moments list shows it
export function lossLabel(winLoss: number): string {
  return `−${Math.round(winLoss)}%`;
}

// "0.5 s", "38 s", "1 m 56 s"
export function secondsLabel(s: number | null | undefined): string {
  if (s == null) return '–';
  if (s < 10 && !Number.isInteger(s)) return `${s.toFixed(1)} s`;
  const whole = Math.round(s);
  return whole < 60 ? `${whole} s` : `${Math.floor(whole / 60)} m ${whole % 60} s`;
}

// The longest time spent on one move, 0 without clocks
export function maxSeconds(plies: PlyAnalysis[]): number {
  return plies.reduce((m, p) => Math.max(m, p.seconds ?? 0), 0);
}

// One player's time per move as a step outline: [x, height] pairs across a chart `w` wide whose tallest step is
// `half` high. Ply p ends at x = p / n * w, as on the evaluation graph; a step runs from the player's move to
// their next one, so each side reads as one silhouette. A move without a time is a step of height 0.
export function timeSteps(plies: PlyAnalysis[], colour: 'white' | 'black', w: number, half: number, max: number): Array<[number, number]> {
  const n = plies.length;
  const out: Array<[number, number]> = [];
  if (!n || max <= 0) return out;
  const x = (p: number) => (Math.max(0, Math.min(n, p)) / n) * w;
  for (const p of plies) {
    if (p.colour !== colour) continue;
    const h = ((p.seconds ?? 0) / max) * half;
    out.push([x(p.ply - 1), h], [x(p.ply + 1), h]);
  }
  return out;
}

// The ply under a horizontal position, 0 (the start) to n, as the evaluation graph picks it
export function plyAt(fraction: number, n: number): number {
  return Math.round(Math.max(0, Math.min(1, fraction)) * n);
}
