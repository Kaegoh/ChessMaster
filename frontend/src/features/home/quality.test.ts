import { describe, expect, it } from 'vitest';
import type { MoveQuality } from '../../api/types';
import { costCaption, costLabel, costly, costTitle } from './quality';

const q = (avgLoss: number, extra: Partial<MoveQuality> = {}): MoveQuality => ({
  games: 1200, avgLoss, avgCpLoss: 130, inaccuracies: 0, mistakes: 0, blunders: 0, ...extra,
});

describe('costLabel', () => {
  it('shows nothing without a figure', () => {
    expect(costLabel(null)).toBe('');
    expect(costLabel(undefined)).toBe('');
  });
  it('shows a move that loses nothing as 0%, without a sign', () => {
    expect(costLabel(q(0))).toBe('0%');
    expect(costLabel(q(0.04))).toBe('0%');
  });
  it('keeps one decimal below ten points and none from ten', () => {
    expect(costLabel(q(0.1))).toBe('−0.1%');
    expect(costLabel(q(1.4))).toBe('−1.4%');
    expect(costLabel(q(8.7))).toBe('−8.7%');
    expect(costLabel(q(9.9))).toBe('−9.9%');
    expect(costLabel(q(9.96))).toBe('−10%');
    expect(costLabel(q(12.3))).toBe('−12%');
    expect(costLabel(q(14.5))).toBe('−15%');
    expect(costLabel(q(100))).toBe('−100%');
  });
});

describe('costly', () => {
  it('marks only moves losing ten points or more on average', () => {
    expect(costly(null)).toBe(false);
    expect(costly(q(0))).toBe(false);
    expect(costly(q(8.7))).toBe(false);
    expect(costly(q(9.9))).toBe(false);
    expect(costly(q(10))).toBe(true);
    expect(costly(q(14.1))).toBe(true);
  });
});

describe('costTitle', () => {
  it('names the games and the judgement shares', () => {
    expect(costTitle(q(12.3, { inaccuracies: 120, mistakes: 300, blunders: 6 }))).toBe(
      'Average win chance lost by this move, from 1,200 engine-analysed games: 12.3 points (130 centipawns).'
      + ' Judged inaccuracy in 10%, mistake in 25%, blunder in <1% of them.');
  });
  it('leaves out judgements that never happened', () => {
    expect(costTitle(q(10.1, { games: 273, mistakes: 273, avgCpLoss: 111 }))).toBe(
      'Average win chance lost by this move, from 273 engine-analysed games: 10.1 points (111 centipawns).'
      + ' Judged mistake in 100% of them.');
  });
  it('says so when the move was never judged', () => {
    expect(costTitle(q(0, { games: 1, avgCpLoss: 0 }))).toBe(
      'Average win chance lost by this move, from 1 engine-analysed game: 0.0 points (0 centipawns).'
      + ' Not judged an inaccuracy, mistake or blunder in any of them.');
  });
  it('is empty without a figure', () => {
    expect(costTitle(null)).toBe('');
  });
});

describe('costCaption', () => {
  it('says where the figure comes from and that the filters do not apply, so it holds with any filter on', () => {
    expect(costCaption(true)).toContain('all engine-analysed games');
    expect(costCaption(true)).toContain('The filters do not apply to it');
  });
  it('explains an empty column', () => {
    expect(costCaption(false)).toBe('Cost: no figure for these moves. It needs enough engine-analysed games.');
  });
});
