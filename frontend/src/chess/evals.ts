import type { Evaluation } from '../api/types';

// What the bar and the headline show: an engine score, or a checkmate already on the board
export type Shown = Evaluation | { won: 'white' | 'black' } | null;

// White's share of the bar and graph, 0 to 100. A logistic curve keeps small edges visible
// and stops a lost position from flattening the rest of the graph; a forced mate fills it.
export function whiteShare(e: Shown): number {
  if (!e) return 50;
  if ('won' in e) return e.won === 'white' ? 100 : 0;
  if ('mate' in e) return e.mate > 0 ? 100 : e.mate < 0 ? 0 : 50;
  return 100 / (1 + Math.exp(-0.004 * e.cp));
}

// "+1.7", "−0.3", "0.0", "#3" (White mates in 3), "#−2" (Black mates in 2)
export function evalLabel(e: Shown): string {
  if (!e) return '';
  if ('won' in e) return '#';
  if ('mate' in e) return e.mate < 0 ? `#−${-e.mate}` : `#${e.mate}`;
  const pawns = (Math.abs(e.cp) / 100).toFixed(1);
  if (pawns === '0.0') return '0.0';
  return (e.cp > 0 ? '+' : '−') + pawns;
}

export function evalWords(e: Shown): string {
  if (!e) return 'No engine score for this move';
  if ('won' in e) return `Checkmate, ${e.won === 'white' ? 'White' : 'Black'} won`;
  if ('mate' in e) {
    if (e.mate === 0) return 'Checkmate';
    return `${e.mate > 0 ? 'White' : 'Black'} mates in ${Math.abs(e.mate)}`;
  }
  const side = e.cp > 0 ? 'White' : 'Black';
  const size = Math.abs(e.cp);
  if (size < 30) return 'Equal';
  if (size < 100) return `${side} is slightly better`;
  if (size < 300) return `${side} is better`;
  return `${side} is winning`;
}

// The score that applies after `ply` moves: its own, or the most recent earlier one
// (the source skips a few moves, such as the mating move). Null before the first score.
export function evalAt(evals: Array<Evaluation | null>, ply: number): Evaluation | null {
  for (let i = Math.min(ply, evals.length) - 1; i >= 0; i--) {
    if (evals[i]) return evals[i];
  }
  return null;
}

// The score shown after `ply` moves. `mated` is the side checkmated in that position, if any: the source
// has no score for the mating move, and "mates in 1" would be wrong once the mate is on the board.
export function shownEval(evals: Array<Evaluation | null>, ply: number, mated: 'w' | 'b' | null): Shown {
  if (mated) return { won: mated === 'w' ? 'black' : 'white' };
  return evalAt(evals, ply);
}
