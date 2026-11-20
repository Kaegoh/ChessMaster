import type { LeaderboardParams, LeaderboardSort, Outcome, PlayerGamesParams } from '../../api/types';
import type { Metric, Range } from './series';

// The Players pages keep their state in the query string, so links and the back button work.
// Defaults are left out of the URL.

export const TIME_CLASSES = ['ultrabullet', 'bullet', 'blitz', 'rapid', 'classical'];
export const LB_SORTS: LeaderboardSort[] = ['games', 'rating', 'score', 'change', 'peak', 'avgRating', 'lastPlayed', 'username'];
export const MIN_GAMES = { lo: 5, hi: 500, def: 10 };
export const LB_PAGE = 25;
// The API pages up to offset 10,000
export const LB_MAX_PAGE = 10000 / LB_PAGE + 1;

export interface LbState {
  sort: LeaderboardSort;
  order: 'asc' | 'desc';
  cls: string;
  period: Range;
  min: number;
  q: string;
}

export const defaultOrder = (sort: LeaderboardSort): 'asc' | 'desc' => (sort === 'username' ? 'asc' : 'desc');

const oneOf = <T extends string>(v: string | null, allowed: readonly T[], fallback: T): T =>
  allowed.includes(v as T) ? (v as T) : fallback;

const RANGES: Range[] = ['all', '14', '7'];

// /players?sort=rating&order=asc&class=bullet&period=14&min=20&q=mag
export function parseLb(p: URLSearchParams): LbState {
  const sort = oneOf(p.get('sort'), LB_SORTS, 'games');
  const min = Number(p.get('min'));
  return {
    sort,
    order: oneOf(p.get('order'), ['asc', 'desc'] as const, defaultOrder(sort)),
    cls: oneOf(p.get('class'), TIME_CLASSES, 'all'),
    period: oneOf(p.get('period'), RANGES, 'all'),
    min: p.get('min') && Number.isInteger(min) ? Math.max(MIN_GAMES.lo, Math.min(MIN_GAMES.hi, min)) : MIN_GAMES.def,
    q: (p.get('q') ?? '').trim().slice(0, 30),
  };
}

// The page is kept beside the state: any change to the state goes back to page 1
export function parsePage(p: URLSearchParams, max = LB_MAX_PAGE): number {
  const n = Number(p.get('page'));
  return Number.isInteger(n) && n > 1 ? Math.min(n, max) : 1;
}

export function lbSearch(s: LbState, page = 1): string {
  const p = new URLSearchParams();
  if (s.sort !== 'games') p.set('sort', s.sort);
  if (s.order !== defaultOrder(s.sort)) p.set('order', s.order);
  if (s.cls !== 'all') p.set('class', s.cls);
  if (s.period !== 'all') p.set('period', s.period);
  if (s.min !== MIN_GAMES.def) p.set('min', String(s.min));
  if (s.q) p.set('q', s.q);
  if (page > 1) p.set('page', String(page));
  const text = p.toString();
  return text ? '?' + text : '';
}

export function lbParams(s: LbState, offset: number, limit = LB_PAGE): LeaderboardParams {
  return {
    sort: s.sort,
    order: s.order,
    timeClass: s.cls === 'all' ? undefined : s.cls,
    period: s.period === 'all' ? undefined : s.period,
    minGames: s.min,
    prefix: s.q || undefined,
    limit,
    offset,
  };
}

// A click on a column header: the same column flips, a new one starts at its natural order
export function lbSortClick(s: LbState, sort: LeaderboardSort): LbState {
  return { ...s, sort, order: s.sort === sort ? (s.order === 'asc' ? 'desc' : 'asc') : defaultOrder(sort) };
}

export type ProfileTab = 'games' | 'openings' | 'opponents' | 'timeControls' | 'days' | 'analysis';
export const PROFILE_TABS: ProfileTab[] = ['games', 'openings', 'opponents', 'timeControls', 'days', 'analysis'];

export interface ProfileState {
  tab: ProfileTab;
  metric: Metric;
  // Chart time class: 'all' or one class. Empty until the player's classes are known.
  cls: string;
  range: Range;
  // Games tab filters
  res: 'all' | Outcome;
  col: 'all' | 'white' | 'black';
  gcls: string;
}

// /players/laroofa?tab=openings&metric=score&cls=blitz&range=14&res=won&col=black&gcls=bullet
export function parseProfile(p: URLSearchParams): ProfileState {
  return {
    tab: oneOf(p.get('tab'), PROFILE_TABS, 'games'),
    metric: oneOf(p.get('metric'), ['rating', 'score', 'net'] as const, 'rating'),
    cls: oneOf(p.get('cls'), ['all', ...TIME_CLASSES], ''),
    range: oneOf(p.get('range'), RANGES, 'all'),
    res: oneOf(p.get('res'), ['all', 'won', 'drew', 'lost'] as const, 'all'),
    col: oneOf(p.get('col'), ['all', 'white', 'black'] as const, 'all'),
    gcls: oneOf(p.get('gcls'), TIME_CLASSES, 'all'),
  };
}

const PROFILE_DEFAULTS: Record<keyof ProfileState, string> = { tab: 'games', metric: 'rating', cls: '', range: 'all', res: 'all', col: 'all', gcls: 'all' };

export function profileSearch(s: ProfileState): string {
  const p = new URLSearchParams();
  for (const k of Object.keys(PROFILE_DEFAULTS) as Array<keyof ProfileState>) if (s[k] !== PROFILE_DEFAULTS[k]) p.set(k, s[k]);
  const text = p.toString();
  return text ? '?' + text : '';
}

// The class the chart draws. A rating line never mixes classes (Lichess rates each one separately), so
// 'all' falls back to the player's main class there, as does a class the player has no rated game in.
export function chartClass(cls: string, metric: Metric, classes: string[]): string {
  const main = classes[0] ?? 'all';
  if (cls === 'all') return metric === 'rating' ? main : 'all';
  return classes.includes(cls) ? cls : main;
}

export function gamesParams(s: ProfileState, offset: number, limit: number): PlayerGamesParams {
  return {
    outcome: s.res === 'all' ? undefined : s.res,
    colour: s.col === 'all' ? undefined : s.col,
    timeClass: s.gcls === 'all' ? undefined : s.gcls,
    limit,
    offset,
  };
}
