import type { Playlist, PlaylistItem } from '../../api/types';

// Figures and orderings the Playlists pages work out in the browser (a playlist is loaded whole)

export type Count = [name: string, games: number];

export interface Summary {
  games: number;
  notes: number;
  white: number;
  draws: number;
  black: number;
  // Opening families ("Sicilian Defense" for "Sicilian Defense: Najdorf Variation"), most saved first
  families: Count[];
  classes: Count[];
  endings: Count[];
  // Over every rating present: both players of each game
  avgRating: number | null;
  lowRating: number | null;
  highRating: number | null;
  // Each game's average rating, low to high, for the spread chart
  spread: number[];
  from: string | null;
  to: string | null;
  avgMoves: number | null;
  analysed: number;
}

const mean = (a: number[]): number | null => (a.length ? a.reduce((x, y) => x + y, 0) / a.length : null);

function tally<T>(rows: T[], key: (r: T) => string | null | undefined): Count[] {
  const m = new Map<string, number>();
  for (const r of rows) {
    const k = key(r);
    if (k) m.set(k, (m.get(k) ?? 0) + 1);
  }
  // Most first; ties by name so the order does not jump between renders
  return [...m].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
}

export const family = (opening: string | null): string | null => (opening ? opening.split(':')[0].trim() : null);

export function summarise(items: PlaylistItem[]): Summary {
  const gs = items.map((x) => x.game);
  const ratings = gs.flatMap((g) => [g.whiteRating, g.blackRating]).filter((x): x is number => x != null);
  const perGame = gs.map((g) => mean([g.whiteRating, g.blackRating].filter((x): x is number => x != null))).filter((x): x is number => x != null);
  const dates = gs.map((g) => g.playedAt).filter((x): x is string => !!x).sort();
  const avg = mean(ratings);
  return {
    games: gs.length,
    notes: items.filter((x) => x.note.trim()).length,
    white: gs.filter((g) => g.result === '1-0').length,
    draws: gs.filter((g) => g.result === '1/2-1/2').length,
    black: gs.filter((g) => g.result === '0-1').length,
    families: tally(gs, (g) => family(g.opening)),
    classes: tally(gs, (g) => g.timeClass),
    endings: tally(gs, (g) => g.endedBy),
    avgRating: avg == null ? null : Math.round(avg),
    lowRating: ratings.length ? Math.min(...ratings) : null,
    highRating: ratings.length ? Math.max(...ratings) : null,
    spread: perGame.sort((a, b) => a - b),
    from: dates[0] ?? null,
    to: dates[dates.length - 1] ?? null,
    avgMoves: mean(gs.map((g) => g.moveCount).filter((x): x is number => x != null)),
    analysed: gs.filter((g) => g.hasAnalysis).length,
  };
}

export type ResultFilter = 'all' | '1-0' | '1/2-1/2' | '0-1';
export type NoteFilter = 'all' | 'with' | 'without';
export interface ItemFilter {
  q: string;
  result: ResultFilter;
  notes: NoteFilter;
}

// Search covers both players, the opening (name and ECO) and the note
export function filterItems(items: PlaylistItem[], f: ItemFilter): PlaylistItem[] {
  const t = f.q.trim().toLowerCase();
  return items.filter((x) => {
    const g = x.game;
    if (f.result !== 'all' && g.result !== f.result) return false;
    if (f.notes !== 'all' && !!x.note.trim() !== (f.notes === 'with')) return false;
    return !t || [g.white, g.black, g.opening ?? '', g.eco ?? '', x.note].some((s) => s.toLowerCase().includes(t));
  });
}

export type ItemSort = 'added' | 'rating' | 'played' | 'shortest' | 'longest';
export const ITEM_SORTS: Array<[ItemSort, string]> = [['added', 'Recently added'], ['rating', 'Highest rated'], ['played', 'Date played'], ['shortest', 'Shortest'], ['longest', 'Longest']];

const top = (x: PlaylistItem) => Math.max(x.game.whiteRating ?? -1, x.game.blackRating ?? -1);

// Games missing the sorted value go last
export function sortItems(items: PlaylistItem[], sort: ItemSort): PlaylistItem[] {
  const moves = (x: PlaylistItem, missing: number) => x.game.moveCount ?? missing;
  const cmp: Record<ItemSort, (a: PlaylistItem, b: PlaylistItem) => number> = {
    added: (a, b) => b.addedAt.localeCompare(a.addedAt),
    rating: (a, b) => top(b) - top(a),
    played: (a, b) => (b.game.playedAt ?? '').localeCompare(a.game.playedAt ?? ''),
    shortest: (a, b) => moves(a, Infinity) - moves(b, Infinity),
    longest: (a, b) => moves(b, -1) - moves(a, -1),
  };
  // The sort is stable, so equal games keep the order they were added in
  return [...items].sort(cmp[sort]);
}

export type ListSort = 'updated' | 'name' | 'games' | 'newest';
export const LIST_SORTS: Array<[ListSort, string]> = [['updated', 'Recently updated'], ['name', 'Name A to Z'], ['games', 'Most games'], ['newest', 'Newest']];

export function sortPlaylists(lists: Playlist[], sort: ListSort): Playlist[] {
  const cmp: Record<ListSort, (a: Playlist, b: Playlist) => number> = {
    updated: (a, b) => b.updatedAt.localeCompare(a.updatedAt),
    name: (a, b) => a.name.localeCompare(b.name, undefined, { sensitivity: 'base' }),
    games: (a, b) => b.gameCount - a.gameCount || a.name.localeCompare(b.name),
    newest: (a, b) => b.createdAt.localeCompare(a.createdAt),
  };
  return [...lists].sort(cmp[sort]);
}

export function filterPlaylists(lists: Playlist[], q: string): Playlist[] {
  const t = q.trim().toLowerCase();
  return t ? lists.filter((l) => l.name.toLowerCase().includes(t) || l.description.toLowerCase().includes(t)) : lists;
}

const MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const two = (n: number) => String(n).padStart(2, '0');

// When a playlist last changed, in the viewer's own time zone: "Today, 16:40", "Yesterday", "17 Nov", "3 Nov 2025"
export function updatedLabel(iso: string, now: Date = new Date()): string {
  const d = new Date(iso);
  if (isNaN(d.getTime())) return '–';
  const midnight = (x: Date) => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime();
  const days = Math.round((midnight(now) - midnight(d)) / 86_400_000);
  if (days === 0) return `Today, ${two(d.getHours())}:${two(d.getMinutes())}`;
  if (days === 1) return 'Yesterday';
  const text = `${d.getDate()} ${MON[d.getMonth()]}`;
  return d.getFullYear() === now.getFullYear() ? text : `${text} ${d.getFullYear()}`;
}

// A calendar day in the viewer's time zone: "12 Nov 2026"
export function localDate(iso: string): string {
  const d = new Date(iso);
  return isNaN(d.getTime()) ? '–' : `${d.getDate()} ${MON[d.getMonth()]} ${d.getFullYear()}`;
}
