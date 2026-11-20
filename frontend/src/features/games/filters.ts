import type { GameQuery } from '../../api/types';
import { boardAfter, fmtLine, parseLine, positionKey } from '../../chess/line';
import { fdayYear, fspan } from '../players/format';

// The Games page keeps its filters, sort, view and page in the query string, so links, reload and the back
// button work. Filter names are the ones GET /api/games takes, plus `pos`: a move line whose final position
// the games must reach (sent to the API as `fen`). Defaults are left out of the URL.

export type View = 'table' | 'boards';
// Rows per page. The board cards come 20 to a page, so the grid of 4, 2 or 1 columns always ends on a full row.
export const PAGE_SIZE: Record<View, number> = { table: 25, boards: 20 };
export type Sort = 'newest' | 'rating' | 'shortest' | 'longest';
export const SORTS: Array<[Sort, string]> = [['newest', 'Newest'], ['rating', 'Highest rated'], ['shortest', 'Shortest'], ['longest', 'Longest']];
export const SORT_WORD: Record<Sort, string> = { newest: 'newest first', rating: 'highest rated first', shortest: 'shortest first', longest: 'longest first' };

export const TIME_CLASSES = ['bullet', 'blitz', 'rapid', 'classical'] as const;
export const RESULTS = ['1-0', '1/2-1/2', '0-1', '*'] as const;
export const ENDINGS = ['checkmate', 'resignation', 'time', 'draw', 'other'] as const;

export const RESULT_LABEL: Record<string, string> = { '1-0': 'White wins', '1/2-1/2': 'Draw', '0-1': 'Black wins', '*': 'Unfinished' };
export const ENDING_LABEL: Record<string, string> = { checkmate: 'Checkmate', resignation: 'Resignation', time: 'Out of time', draw: 'Draw', other: 'Other' };
const ENDING_CHIP: Record<string, string> = {
  checkmate: 'Ended by checkmate', resignation: 'Ended by resignation', time: 'Lost on time', draw: 'Ended in a draw', other: 'Ended another way',
};

export interface GamesState {
  query: GameQuery;
  sort: Sort;
  view: View;
  page: number;
}

// Every filter the page keeps, in the order they are written to the URL
export const FILTER_KEYS = [
  'text', 'player', 'side', 'opponent', 'exact', 'opening', 'ecoFrom', 'ecoTo', 'line', 'pos', 'fen', 'turn', 'turnColor', 'turnMove',
  'ratingMin', 'ratingMax', 'ratingOf', 'dateFrom', 'dateTo', 'timeClass', 'timeControl', 'result', 'endedBy', 'movesMin', 'movesMax',
  'analysed', 'uploaded',
] as const;

const cap = (s: string) => (s ? s[0].toUpperCase() + s.slice(1) : s);
const digits = (v: string, max: number) => (/^\d{1,5}$/.test(v) && Number(v) <= max ? String(Number(v)) : '');
const list = (v: string, allowed: readonly string[]) => allowed.filter((a) => v.split(',').includes(a)).join(',');
export const ecoCode = (v: string) => (/^[A-Ea-e]\d{0,2}$/.test(v.trim()) ? v.trim().toUpperCase() : '');
const dayText = (v: string) => (/^\d{4}-\d{2}-\d{2}$/.test(v) && !isNaN(new Date(v + 'T00:00:00Z').getTime()) ? v : '');
// The legal start of a move line, as space-separated SAN
export const lineText = (v: string) => (v.trim() ? parseLine(v).path.slice(0, 200).join(' ') : '');

// Keeps what the API accepts, in one spelling, and drops filters that depend on a missing one
export function cleanQuery(raw: Record<string, string | undefined>): GameQuery {
  const g = (k: string) => (raw[k] ?? '').trim();
  const q: GameQuery = {};
  const set = (k: string, v: string) => { if (v) q[k] = v; };
  set('text', g('text').slice(0, 100));
  set('player', g('player').slice(0, 50));
  set('opponent', g('opponent').slice(0, 50));
  if (q.player && (g('side') === 'white' || g('side') === 'black')) q.side = g('side');
  if ((q.player || q.opponent) && g('exact') === 'true') q.exact = 'true';
  set('opening', g('opening').slice(0, 100));
  set('ecoFrom', ecoCode(g('ecoFrom')));
  if (q.ecoFrom) set('ecoTo', ecoCode(g('ecoTo')));
  set('line', lineText(g('line')));
  set('pos', lineText(g('pos')));
  if (!q.pos) set('fen', g('fen').slice(0, 100));
  const turn = digits(g('turn'), 512);
  const turnMove = g('turnMove').slice(0, 10);
  if (turn && turn !== '0' && turnMove) {
    q.turn = turn;
    q.turnColor = g('turnColor') === 'black' ? 'black' : 'white';
    q.turnMove = turnMove;
  }
  set('ratingMin', digits(g('ratingMin'), 9999));
  set('ratingMax', digits(g('ratingMax'), 9999));
  if ((q.ratingMin || q.ratingMax) && (g('ratingOf') === 'white' || g('ratingOf') === 'black')) q.ratingOf = g('ratingOf');
  set('dateFrom', dayText(g('dateFrom')));
  set('dateTo', dayText(g('dateTo')));
  set('timeClass', list(g('timeClass'), TIME_CLASSES));
  set('timeControl', g('timeControl').slice(0, 20));
  set('result', list(g('result'), RESULTS));
  set('endedBy', list(g('endedBy'), ENDINGS));
  set('movesMin', digits(g('movesMin'), 10000));
  set('movesMax', digits(g('movesMax'), 10000));
  if (g('analysed') === 'true' || g('analysed') === 'false') q.analysed = g('analysed');
  if (g('uploaded') === 'true' || g('uploaded') === 'false') q.uploaded = g('uploaded');
  return q;
}

const oneOf = <T extends string>(v: string | null, allowed: readonly T[], fallback: T): T => (allowed.includes(v as T) ? (v as T) : fallback);

// /games?player=Ediz_Gurel&opponent=chess-art-us&timeClass=bullet&sort=rating&view=boards&page=3
export function parseGames(p: URLSearchParams): GamesState {
  const raw: Record<string, string> = {};
  for (const k of FILTER_KEYS) { const v = p.get(k); if (v !== null) raw[k] = v; }
  const page = Number(p.get('page'));
  return {
    query: cleanQuery(raw),
    sort: oneOf(p.get('sort'), ['newest', 'rating', 'shortest', 'longest'] as const, 'newest'),
    view: oneOf(p.get('view'), ['table', 'boards'] as const, 'table'),
    page: Number.isInteger(page) && page > 1 && page <= 40000 ? page : 1,
  };
}

export function gamesSearch(s: Partial<GamesState> & { query: GameQuery }): string {
  const p = new URLSearchParams();
  for (const k of FILTER_KEYS) if (s.query[k]) p.set(k, s.query[k]);
  if (s.sort && s.sort !== 'newest') p.set('sort', s.sort);
  if (s.view && s.view !== 'table') p.set('view', s.view);
  if (s.page && s.page > 1) p.set('page', String(s.page));
  const text = p.toString();
  return text ? '?' + text : '';
}

// A link into the Games page from anywhere in the app
export const gamesPath = (query: GameQuery = {}, sort?: Sort): string => '/games' + gamesSearch({ query: cleanQuery(query), sort });

// Old links carried the whole search in one parameter: /?s=player%3Dmaia1%26side%3Dwhite
export const legacySearchPath = (s: string): string => gamesPath(Object.fromEntries(new URLSearchParams(s)));

// One change to the filters: an empty value removes that filter
export function patchQuery(q: GameQuery, patch: Record<string, string>): GameQuery {
  return cleanQuery({ ...q, ...patch });
}

// What GET /api/games is asked: `pos` becomes the position it leads to
export function apiQuery(q: GameQuery): GameQuery {
  const { pos, ...rest } = q;
  const out: GameQuery = { ...rest };
  if (pos) out.fen = positionKey(boardAfter(pos.split(' ')));
  if (out.ratingMin || out.ratingMax) out.ratingOf = out.ratingOf ?? 'avg';
  return out;
}

export interface Chip {
  k: string;
  label: string;
  // The filters without this one
  without: GameQuery;
}

const range = (lo: string | undefined, hi: string | undefined, unit = '') =>
  lo && hi ? (lo === hi ? `${lo}${unit}` : `${lo}–${hi}${unit}`) : lo ? `${lo}+${unit}` : `up to ${hi}${unit}`;

const drop = (q: GameQuery, ...keys: string[]): GameQuery => cleanQuery(Object.fromEntries(Object.entries(q).filter(([k]) => !keys.includes(k))));
const dropFrom = (q: GameQuery, k: string, v: string): GameQuery => cleanQuery({ ...q, [k]: q[k].split(',').filter((x) => x !== v).join(',') });

// The active filters, one removable chip each. `exact` and `uploaded=false` are the scope a player page
// link sets and get no chip of their own.
export function chips(q: GameQuery): Chip[] {
  const c: Chip[] = [];
  const add = (k: string, label: string, without: GameQuery) => c.push({ k, label, without });
  if (q.text) add('text', `“${q.text}”`, drop(q, 'text'));
  if (q.player) add('player', `Player: ${q.player}${q.side ? ' as ' + q.side : ''}`, drop(q, 'player', 'side'));
  if (q.opponent) add('opponent', `vs ${q.opponent}`, drop(q, 'opponent'));
  if (q.opening) add('opening', `Opening: ${q.opening}`, drop(q, 'opening'));
  if (q.ecoFrom) add('eco', q.ecoTo && q.ecoTo !== q.ecoFrom ? `ECO ${q.ecoFrom}–${q.ecoTo}` : `ECO ${q.ecoFrom}`, drop(q, 'ecoFrom', 'ecoTo'));
  if (q.line) add('line', `Starts ${fmtLine(q.line.split(' '))}`, drop(q, 'line'));
  if (q.pos) add('pos', `Position after ${fmtLine(q.pos.split(' '))}`, drop(q, 'pos'));
  if (q.fen) add('fen', `Position ${q.fen.split(' ')[0]}`, drop(q, 'fen'));
  if (q.turnMove) add('turn', `${q.turn}${q.turnColor === 'black' ? '…' : '.'} ${q.turnMove}`, drop(q, 'turn', 'turnColor', 'turnMove'));
  if (q.ratingMin || q.ratingMax) {
    add('rating', `${q.ratingOf ? cap(q.ratingOf) : 'Avg'} rating ${range(q.ratingMin, q.ratingMax)}`, drop(q, 'ratingMin', 'ratingMax', 'ratingOf'));
  }
  if (q.dateFrom || q.dateTo) {
    const label = q.dateFrom && q.dateTo ? fspan(q.dateFrom, q.dateTo) : q.dateFrom ? `From ${fdayYear(q.dateFrom)}` : `Until ${fdayYear(q.dateTo)}`;
    add('date', label, drop(q, 'dateFrom', 'dateTo'));
  }
  for (const v of (q.timeClass ?? '').split(',').filter(Boolean)) add('timeClass:' + v, cap(v), dropFrom(q, 'timeClass', v));
  if (q.timeControl) add('timeControl', q.timeControl, drop(q, 'timeControl'));
  for (const v of (q.result ?? '').split(',').filter(Boolean)) add('result:' + v, RESULT_LABEL[v], dropFrom(q, 'result', v));
  for (const v of (q.endedBy ?? '').split(',').filter(Boolean)) add('endedBy:' + v, ENDING_CHIP[v], dropFrom(q, 'endedBy', v));
  if (q.movesMin || q.movesMax) add('moves', range(q.movesMin, q.movesMax, ' moves'), drop(q, 'movesMin', 'movesMax'));
  if (q.analysed) add('analysed', q.analysed === 'false' ? 'Not analysed' : 'Analysed', drop(q, 'analysed'));
  if (q.uploaded === 'true') add('uploaded', 'Uploaded', drop(q, 'uploaded'));
  return c;
}

// The explorer's filters as a Games search: the same games its counts cover
export function explorerQuery(line: string[], f: { cls: string[]; rmin: string; rmax: string; ev: boolean }): GameQuery {
  return cleanQuery({
    pos: line.join(' '),
    timeClass: f.cls.join(','),
    ratingMin: f.rmin,
    ratingMax: f.rmax,
    analysed: f.ev ? 'true' : '',
  });
}
