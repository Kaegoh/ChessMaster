import { describe, expect, it } from 'vitest';
import type { GameSummary, Playlist, PlaylistItem } from '../../api/types';
import { family, filterItems, filterPlaylists, localDate, sortItems, sortPlaylists, summarise, updatedLabel } from './summary';
import { place } from './place';

const game = (id: string, over: Partial<GameSummary> = {}): GameSummary => ({
  id, white: 'w' + id, black: 'b' + id, whiteRating: 2000, blackRating: 2100, result: '1-0', eco: 'B90', opening: 'Sicilian Defense: Najdorf Variation',
  timeControl: '60+0', timeClass: 'bullet', playedAt: '2025-01-10T12:00:00Z', termination: 'Normal', endedBy: 'checkmate', moveCount: 30,
  finalFen: null, lastMove: null, endgame: null, hasAnalysis: false, uploadedBy: null, isMine: false, ...over,
});
const item = (id: string, note = '', addedAt = '2026-11-19T10:00:00Z', over: Partial<GameSummary> = {}): PlaylistItem => ({ game: game(id, over), note, addedAt });

const ITEMS = [
  item('a', 'Pause at move 15', '2026-11-19T10:03:00Z'),
  item('b', '', '2026-11-19T10:02:00Z', { result: '0-1', opening: 'French Defense: Advance Variation', eco: 'C02', whiteRating: 3000, blackRating: 3200, moveCount: 12, playedAt: '2025-01-22T09:00:00Z', hasAnalysis: true }),
  item('c', '  ', '2026-11-19T10:01:00Z', { result: '1/2-1/2', opening: 'Sicilian Defense', eco: 'B20', timeClass: 'blitz', endedBy: 'draw', whiteRating: null, blackRating: 1500, moveCount: null, playedAt: null }),
];

describe('summarise', () => {
  const s = summarise(ITEMS);
  it('counts games, notes and results', () => {
    expect(s).toMatchObject({ games: 3, notes: 1, white: 1, draws: 1, black: 1, analysed: 1 });
  });
  it('groups openings by family, most saved first', () => {
    expect(s.families).toEqual([['Sicilian Defense', 2], ['French Defense', 1]]);
    expect(s.classes).toEqual([['bullet', 2], ['blitz', 1]]);
    expect(s.endings).toEqual([['checkmate', 2], ['draw', 1]]);
    expect(family('Sicilian Defense: Najdorf Variation')).toBe('Sicilian Defense');
    expect(family(null)).toBeNull();
  });
  it('averages only what is there', () => {
    expect(s.avgRating).toBe(Math.round((2000 + 2100 + 3000 + 3200 + 1500) / 5));
    expect([s.lowRating, s.highRating]).toEqual([1500, 3200]);
    expect(s.spread).toEqual([1500, 2050, 3100]);
    expect(s.avgMoves).toBe(21);
    expect([s.from, s.to]).toEqual(['2025-01-10T12:00:00Z', '2025-01-22T09:00:00Z']);
  });
  it('handles an empty playlist', () => {
    expect(summarise([])).toMatchObject({ games: 0, notes: 0, avgRating: null, lowRating: null, spread: [], from: null, avgMoves: null, families: [] });
  });
});

describe('filterItems and sortItems', () => {
  const ids = (xs: PlaylistItem[]) => xs.map((x) => x.game.id).join('');
  it('searches players, opening, ECO and note', () => {
    const all = { result: 'all', notes: 'all' } as const;
    expect(ids(filterItems(ITEMS, { ...all, q: 'french' }))).toBe('b');
    expect(ids(filterItems(ITEMS, { ...all, q: 'B20' }))).toBe('c');
    expect(ids(filterItems(ITEMS, { ...all, q: 'move 15' }))).toBe('a');
    expect(ids(filterItems(ITEMS, { ...all, q: 'wb' }))).toBe('b');
    expect(ids(filterItems(ITEMS, { ...all, q: '' }))).toBe('abc');
  });
  it('filters by result and by having a note (blank notes do not count)', () => {
    expect(ids(filterItems(ITEMS, { q: '', result: '0-1', notes: 'all' }))).toBe('b');
    expect(ids(filterItems(ITEMS, { q: '', result: 'all', notes: 'with' }))).toBe('a');
    expect(ids(filterItems(ITEMS, { q: '', result: 'all', notes: 'without' }))).toBe('bc');
  });
  it('sorts, with missing values last', () => {
    expect(ids(sortItems(ITEMS, 'added'))).toBe('abc');
    expect(ids(sortItems(ITEMS, 'rating'))).toBe('bac');
    expect(ids(sortItems(ITEMS, 'played'))).toBe('bac');
    expect(ids(sortItems(ITEMS, 'shortest'))).toBe('bac');
    expect(ids(sortItems(ITEMS, 'longest'))).toBe('abc');
    // The list passed in is left alone
    expect(ids(ITEMS)).toBe('abc');
  });
});

describe('playlists list', () => {
  const pl = (name: string, gameCount: number, createdAt: string, updatedAt: string, description = ''): Playlist => ({
    id: name, name, description, createdAt, updatedAt, gameCount, noteCount: 0, results: { white: 0, draws: 0, black: 0 }, openings: [], preview: [],
  });
  const LISTS = [pl('najdorf', 9, '2026-11-09T00:00:00Z', '2026-11-18T00:00:00Z', 'Model games'), pl('Bullet mates', 14, '2026-11-12T00:00:00Z', '2026-11-19T00:00:00Z'), pl('To review', 1, '2026-11-05T00:00:00Z', '2026-11-05T00:00:00Z')];
  const names = (xs: Playlist[]) => xs.map((x) => x.name);
  it('sorts four ways', () => {
    expect(names(sortPlaylists(LISTS, 'updated'))).toEqual(['Bullet mates', 'najdorf', 'To review']);
    expect(names(sortPlaylists(LISTS, 'name'))).toEqual(['Bullet mates', 'najdorf', 'To review']);
    expect(names(sortPlaylists(LISTS, 'games'))).toEqual(['Bullet mates', 'najdorf', 'To review']);
    expect(names(sortPlaylists(LISTS, 'newest'))).toEqual(['Bullet mates', 'najdorf', 'To review']);
    expect(names(sortPlaylists([...LISTS].reverse(), 'games'))).toEqual(['Bullet mates', 'najdorf', 'To review']);
  });
  it('searches name and description', () => {
    expect(names(filterPlaylists(LISTS, 'MATES'))).toEqual(['Bullet mates']);
    expect(names(filterPlaylists(LISTS, 'model'))).toEqual(['najdorf']);
    expect(filterPlaylists(LISTS, ' ')).toHaveLength(3);
  });
});

describe('updatedLabel', () => {
  const now = new Date(2026, 10, 19, 18, 0);
  const at = (y: number, m: number, d: number, h = 9, min = 5) => new Date(y, m, d, h, min).toISOString();
  it('speaks in the viewer\'s own days', () => {
    expect(updatedLabel(at(2026, 10, 19, 16, 40), now)).toBe('Today, 16:40');
    expect(updatedLabel(at(2026, 10, 18, 23, 59), now)).toBe('Yesterday');
    expect(updatedLabel(at(2026, 10, 17), now)).toBe('17 Nov');
    expect(updatedLabel(at(2025, 10, 3), now)).toBe('3 Nov 2025');
    expect(updatedLabel('nonsense', now)).toBe('–');
    expect(localDate(at(2026, 10, 12))).toBe('12 Nov 2026');
  });
});

describe('place (save popover)', () => {
  const view = { w: 1440, h: 900 };
  const pop = { w: 300, h: 200 };
  const box = (left: number, top: number, width: number, height: number) => ({ left, top, width, height, right: left + width, bottom: top + height });
  it('sits beside a bookmark at the end of a row, with the arrow on it', () => {
    expect(place(box(1350, 400, 28, 28), pop, view)).toEqual({ left: 1038, top: 390, side: 'left', arrow: 18 });
  });
  it('stays inside the window near its bottom edge', () => {
    const p = place(box(1350, 860, 28, 28), pop, view);
    expect(p.top).toBe(900 - 200 - 8);
    expect(p.top + pop.h).toBeLessThanOrEqual(view.h);
  });
  it('goes over a wide button low on the screen, and under one near the top', () => {
    expect(place(box(880, 700, 130, 40), pop, view)).toMatchObject({ side: 'above', top: 492 });
    expect(place(box(880, 100, 130, 40), pop, view)).toMatchObject({ side: 'below', top: 148 });
  });
  it('fits a phone', () => {
    const p = place(box(340, 300, 28, 28), pop, { w: 400, h: 800 });
    expect(p.left).toBeGreaterThanOrEqual(8);
    expect(p.left + pop.w).toBeLessThanOrEqual(400 - 8);
  });
});
