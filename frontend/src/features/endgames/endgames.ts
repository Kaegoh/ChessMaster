import type { EndgameFamily } from '../../api/types';
import type { View } from '../games/filters';

// Endgame types (design 5.3a). The label is the material left in a game's final position, stored with the
// game's moves in MongoDB. The browse page keeps its selection, view and page in the query string:
// /games/endgames?family=Rook+endgame&type=KRPP+v+KRP&view=boards&page=2

// The families the API knows, in its order (database/importer/endgames.py), with the short form table rows use
export const FAMILIES: Array<[string, string]> = [
  ['Pawn endgame', 'Pawn'],
  ['Pieces v lone king', 'v king'],
  ['Pieces v pawns', 'v pawns'],
  ['Queen endgame', 'Queen'],
  ['Queen v rook', 'Q v R'],
  ['Queen v minor piece', 'Q v minor'],
  ['Queen and pieces', 'Q + piece'],
  ['Rook endgame', 'Rook'],
  ['Rook v minor piece', 'R v minor'],
  ['Rook and minor pieces', 'R + minor'],
  ['Opposite-coloured bishops', 'Bishops ≠'],
  ['Same-coloured bishops', 'Bishops ='],
  ['Knight endgame', 'Knight'],
  ['Bishop v knight', 'B v N'],
  ['Minor piece endgame', 'Minor'],
];
const SHORT = new Map(FAMILIES);
export const shortFamily = (family: string): string => SHORT.get(family) ?? family;

// Two material signatures, stronger side first: K, then Q R B N, then pawns
const TYPE_RE = /^KQ*R*B*N*P* v KQ*R*B*N*P*$/;
export const isType = (v: string): boolean => v.length <= 40 && TYPE_RE.test(v);

// One line under the page title; the limit is Speelman's definition of an endgame
export const DEFINITION = 'Games whose final position was an endgame: each side had at most 13 points of pieces left (queen 9, rook 5, bishop or knight 3), not counting the king or pawns.';

export interface EndgameState {
  // null: the overview of all families
  family: string | null;
  // An exact type inside the family, or null for the whole family
  type: string | null;
  view: View;
  page: number;
}

export function parseEndgames(p: URLSearchParams): EndgameState {
  const family = p.get('family');
  const known = family !== null && SHORT.has(family) ? family : null;
  const type = p.get('type');
  const page = Number(p.get('page'));
  return {
    family: known,
    type: known && type !== null && isType(type) ? type : null,
    view: p.get('view') === 'boards' ? 'boards' : 'table',
    page: known && Number.isInteger(page) && page > 1 && page <= 40000 ? page : 1,
  };
}

export function endgamesSearch(s: Partial<EndgameState>): string {
  const p = new URLSearchParams();
  if (s.family) {
    p.set('family', s.family);
    if (s.type) p.set('type', s.type);
    if (s.view && s.view !== 'table') p.set('view', s.view);
    if (s.page && s.page > 1) p.set('page', String(s.page));
  }
  const text = p.toString();
  return text ? '?' + text : '';
}

// A link to the browse page from anywhere: the overview, a family, or one exact type
export const endgamesPath = (family?: string | null, type?: string | null): string =>
  '/games/endgames' + endgamesSearch({ family: family ?? null, type: family ? type ?? null : null });

// Share of `part` in `whole` as a whole per cent; a small share that is not zero shows as "<1%"
export function share(part: number, whole: number): string {
  if (!whole) return '–';
  const p = (100 * part) / whole;
  return p > 0 && p < 1 ? '<1%' : `${Math.round(p)}%`;
}

// Bar length for a count, in per cent of the longest bar; a count that is not zero always shows
export function barWidth(n: number, max: number): number {
  if (!max || n <= 0) return 0;
  return Math.max(1, Math.round((1000 * n) / max) / 10);
}

// The exact types the rail lists for a family: its most common ones, plus the selected one when it is rarer
export function railTypes(f: EndgameFamily, selected: string | null): Array<{ type: string; games: number | null }> {
  const rows: Array<{ type: string; games: number | null }> = f.types.map((t) => ({ type: t.type, games: t.games }));
  if (selected && !rows.some((r) => r.type === selected)) rows.push({ type: selected, games: null });
  return rows;
}
