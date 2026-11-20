import type { MoveQuality } from '../../api/types';

// Explorer "Cost" column (design 5.2): what a move loses on average in engine-analysed games.
// Average win-chance points from which a move is marked: Lichess's mistake threshold for a single move.
// (From 5, the inaccuracy threshold, most rare replies in a common position would be red.)
export const COSTLY = 10;

const nf = (n: number) => n.toLocaleString('en-US');
const share = (n: number, of: number) => (100 * n / of < 1 ? '<1' : String(Math.round(100 * n / of))) + '%';

// "−12%", "−3.4%", "0%"; nothing when there is no figure. One decimal below ten points, where moves differ by
// fractions; a typographic minus, since the number is a loss
export function costLabel(q: MoveQuality | null | undefined): string {
  if (!q) return '';
  if (q.avgLoss < 0.05) return '0%';
  return '−' + (q.avgLoss < 9.95 ? q.avgLoss.toFixed(1) : String(Math.round(q.avgLoss))) + '%';
}

// Only clearly bad moves are marked; everything else stays quiet
export function costly(q: MoveQuality | null | undefined): boolean {
  return !!q && q.avgLoss >= COSTLY;
}

export function costTitle(q: MoveQuality | null | undefined): string {
  if (!q) return '';
  const games = q.games === 1 ? '1 engine-analysed game' : `${nf(q.games)} engine-analysed games`;
  const judged = ([['inaccuracy', q.inaccuracies], ['mistake', q.mistakes], ['blunder', q.blunders]] as const)
    .filter(([, n]) => n > 0)
    .map(([name, n]) => `${name} in ${share(n, q.games)}`);
  const head = `Average win chance lost by this move, from ${games}: ${q.avgLoss.toFixed(1)} points (${Math.round(q.avgCpLoss)} centipawns).`;
  return judged.length ? `${head} Judged ${judged.join(', ')} of them.` : `${head} Not judged an inaccuracy, mistake or blunder in any of them.`;
}

// The line under the move table. The figure never follows the filters, and the caption says so whether or not
// one is on
export function costCaption(anyFigure: boolean): string {
  return anyFigure
    ? 'Cost = win chance the move loses on average, in all engine-analysed games. The filters do not apply to it.'
    : 'Cost: no figure for these moves. It needs enough engine-analysed games.';
}
