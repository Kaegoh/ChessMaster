import { describe, expect, it } from 'vitest';
import type { HistoryPoint, Outcome } from '../../api/types';
import { bestWinIndex, chartSeries, inView, longestRun, netWins, niceTicks, peakIndex, rangeStart, rollingScore, scoreOf } from './series';

const o = (text: string): Outcome[] => [...text].map((c) => (c === 'w' ? 'won' : c === 'd' ? 'drew' : 'lost'));
const pt = (day: number, outcome: Outcome, rating = 1500, timeClass = 'blitz', opponentRating: number | null = 1500): HistoryPoint => ({
  timeClass, playedAt: `2025-01-${String(day).padStart(2, '0')}T12:00:00Z`, rating, opponent: 'opp' + day, gameId: 'g' + day, outcome, opponentRating, ratingDiff: null,
});

describe('rollingScore', () => {
  it('starts after the first four games', () => {
    expect(rollingScore(o('wwww'))).toEqual([]);
    expect(rollingScore(o('wwwwl'))).toEqual([{ i: 4, y: 80 }]);
  });
  it('counts a draw as half a win', () => {
    expect(rollingScore(o('wdldw')).pop()).toEqual({ i: 4, y: 60 });
  });
  it('looks back over the window only', () => {
    const out = rollingScore(o('l'.repeat(20) + 'w'.repeat(20)));
    expect(out[0]).toEqual({ i: 4, y: 0 });
    expect(out.find((p) => p.i === 29)?.y).toBe(50);
    expect(out[out.length - 1]).toEqual({ i: 39, y: 100 });
  });
});

describe('netWins', () => {
  it('adds wins, subtracts losses and holds on draws', () => {
    expect(netWins(o('wwdlll'))).toEqual([1, 2, 2, 1, 0, -1]);
    expect(netWins([])).toEqual([]);
  });
});

describe('longestRun', () => {
  it('finds the longest run of wins and where it sits', () => {
    expect(longestRun(o('wlwwwdww'))).toEqual({ n: 3, from: 2, to: 4 });
  });
  it('is broken by a draw as well as a loss', () => {
    expect(longestRun(o('wwdww'))).toEqual({ n: 2, from: 0, to: 1 });
  });
  it('reaches the last game', () => {
    expect(longestRun(o('lww'))).toEqual({ n: 2, from: 1, to: 2 });
  });
  it('is empty with no win', () => {
    expect(longestRun(o('ldl'))).toEqual({ n: 0, from: -1, to: -1 });
    expect(longestRun([])).toEqual({ n: 0, from: -1, to: -1 });
  });
});

describe('markers', () => {
  it('picks the win against the highest rated opponent', () => {
    const pts = [pt(1, 'won', 1500, 'blitz', 1600), pt(2, 'lost', 1500, 'blitz', 2400), pt(3, 'won', 1500, 'blitz', 1900), pt(4, 'won', 1500, 'blitz', null)];
    expect(bestWinIndex(pts)).toBe(2);
    expect(bestWinIndex([pt(1, 'lost'), pt(2, 'drew')])).toBe(-1);
  });
  it('picks the first highest point', () => {
    expect(peakIndex([1500, 1620, 1580, 1620])).toBe(1);
    expect(peakIndex([])).toBe(-1);
  });
});

describe('inView', () => {
  const history = [pt(1, 'won', 1500, 'blitz'), pt(10, 'lost', 1510, 'bullet'), pt(20, 'won', 1490, 'blitz'), pt(30, 'drew', 1505, 'blitz')];
  const last = '2025-01-30T12:00:00Z';
  it('keeps one time class, or all of them', () => {
    expect(inView(history, 'blitz', 'all', last).map((p) => p.gameId)).toEqual(['g1', 'g20', 'g30']);
    expect(inView(history, 'all', 'all', last)).toHaveLength(4);
  });
  it('counts the range back from the last game, not from today', () => {
    expect(rangeStart(null, '7')).toBe(-Infinity);
    expect(inView(history, 'all', '14', last).map((p) => p.gameId)).toEqual(['g20', 'g30']);
    expect(inView(history, 'all', '7', last).map((p) => p.gameId)).toEqual(['g30']);
    expect(inView(history, 'all', '7', null).map((p) => p.gameId)).toEqual(['g30']);
  });
});

describe('chartSeries', () => {
  const view = [pt(1, 'won', 1500), pt(2, 'won', 1508), pt(3, 'lost', 1516), pt(4, 'drew', 1509), pt(5, 'won', 1509)];
  it('draws the rating going into each game', () => {
    expect(chartSeries(view, 'rating').map((q) => q.y)).toEqual([1500, 1508, 1516, 1509, 1509]);
  });
  it('draws net wins for every game and the rolling score once there is enough behind it', () => {
    expect(chartSeries(view, 'net').map((q) => q.y)).toEqual([1, 2, 1, 1, 2]);
    const score = chartSeries(view, 'score');
    expect(score).toHaveLength(1);
    expect(score[0].y).toBe(70);
    expect(score[0].p.gameId).toBe('g5');
  });
});

describe('scoreOf and niceTicks', () => {
  it('has no score without a game', () => {
    expect(scoreOf({ won: 0, drew: 0, lost: 0 })).toBeNull();
    expect(scoreOf({ won: 1, drew: 2, lost: 1 })).toBe(50);
  });
  it('steps by round amounts inside the range', () => {
    expect(niceTicks(2262, 2598, 5)).toEqual([2300, 2350, 2400, 2450, 2500, 2550]);
    expect(niceTicks(-3, 9, 5)).toEqual([-2, 0, 2, 4, 6, 8]);
  });
});
