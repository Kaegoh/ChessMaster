import { describe, expect, it } from 'vitest';
import type { PlyAnalysis } from '../api/types';
import { judgementTitle, lossLabel, MARK, maxSeconds, plyAt, secondsLabel, timeSteps } from './judgements';

const ply = (n: number, seconds: number | null): PlyAnalysis => ({ ply: n, colour: n % 2 ? 'white' : 'black', judgement: null, winLoss: null, seconds });

describe('judgement text', () => {
  it('uses the conventional marks', () => {
    expect(MARK).toEqual({ inaccuracy: '?!', mistake: '?', blunder: '??' });
  });
  it('names the judgement and the win chance lost', () => {
    expect(judgementTitle({ judgement: 'blunder', winLoss: 28.05 })).toBe('Blunder: win chance down 28.1 points');
    expect(judgementTitle({ judgement: 'inaccuracy', winLoss: 5 })).toBe('Inaccuracy: win chance down 5.0 points');
    expect(judgementTitle({ judgement: 'mistake', winLoss: null })).toBe('Mistake');
    expect(judgementTitle({ judgement: null, winLoss: 1 })).toBe('');
  });
  it('writes a critical moment\'s loss as a whole percent with a real minus', () => {
    expect(lossLabel(38.4)).toBe('−38%');
    expect(lossLabel(5)).toBe('−5%');
    expect(lossLabel(99.6)).toBe('−100%');
  });
});

describe('secondsLabel', () => {
  it('writes seconds and minutes', () => {
    expect(secondsLabel(0)).toBe('0 s');
    expect(secondsLabel(0.5)).toBe('0.5 s');
    expect(secondsLabel(38)).toBe('38 s');
    expect(secondsLabel(14.6)).toBe('15 s');
    expect(secondsLabel(116)).toBe('1 m 56 s');
    expect(secondsLabel(59.6)).toBe('1 m 0 s');
    expect(secondsLabel(null)).toBe('–');
  });
});

describe('timeSteps', () => {
  const plies = [ply(1, 0), ply(2, 10), ply(3, 20), ply(4, null)];
  it('scales the tallest move to the full height', () => {
    expect(maxSeconds(plies)).toBe(20);
    expect(timeSteps(plies, 'white', 400, 40, 20)).toEqual([[0, 0], [200, 0], [200, 40], [400, 40]]);
  });
  it('gives each side its own steps, a missing time as height 0, clipped to the chart', () => {
    expect(timeSteps(plies, 'black', 400, 40, 20)).toEqual([[100, 20], [300, 20], [300, 0], [400, 0]]);
  });
  it('is empty without clocks or moves', () => {
    expect(timeSteps([ply(1, null)], 'white', 400, 40, maxSeconds([ply(1, null)]))).toEqual([]);
    expect(timeSteps([], 'white', 400, 40, 10)).toEqual([]);
  });
});

describe('plyAt', () => {
  it('maps a position across the chart to a ply, the start included', () => {
    expect(plyAt(0, 40)).toBe(0);
    expect(plyAt(0.5, 40)).toBe(20);
    expect(plyAt(1, 40)).toBe(40);
    expect(plyAt(1.4, 40)).toBe(40);
    expect(plyAt(-0.2, 40)).toBe(0);
  });
});
