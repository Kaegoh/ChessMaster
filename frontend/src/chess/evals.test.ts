import { describe, expect, it } from 'vitest';
import { evalAt, evalLabel, evalWords, shownEval, whiteShare } from './evals';

describe('whiteShare', () => {
  it('is even without a score and at zero', () => {
    expect(whiteShare(null)).toBe(50);
    expect(whiteShare({ cp: 0 })).toBe(50);
  });
  it('grows with the score and stays inside the bar', () => {
    expect(whiteShare({ cp: 100 })).toBeGreaterThan(55);
    expect(whiteShare({ cp: 100 })).toBeLessThan(whiteShare({ cp: 400 }));
    expect(whiteShare({ cp: 5000 })).toBeLessThanOrEqual(100);
    expect(whiteShare({ cp: -100 })).toBeCloseTo(100 - whiteShare({ cp: 100 }));
  });
  it('fills for a forced mate', () => {
    expect(whiteShare({ mate: 3 })).toBe(100);
    expect(whiteShare({ mate: -1 })).toBe(0);
  });
});

describe('evalLabel', () => {
  it('writes pawns with a sign', () => {
    expect(evalLabel({ cp: 168 })).toBe('+1.7');
    expect(evalLabel({ cp: -30 })).toBe('−0.3');
    expect(evalLabel({ cp: 0 })).toBe('0.0');
    expect(evalLabel({ cp: -4 })).toBe('0.0');
  });
  it('writes mates', () => {
    expect(evalLabel({ mate: 3 })).toBe('#3');
    expect(evalLabel({ mate: -2 })).toBe('#−2');
  });
  it('is empty without a score', () => {
    expect(evalLabel(null)).toBe('');
  });
});

describe('evalWords', () => {
  it('names the side and the size of the edge', () => {
    expect(evalWords({ cp: 10 })).toBe('Equal');
    expect(evalWords({ cp: 60 })).toBe('White is slightly better');
    expect(evalWords({ cp: -170 })).toBe('Black is better');
    expect(evalWords({ cp: 450 })).toBe('White is winning');
    expect(evalWords({ mate: -2 })).toBe('Black mates in 2');
  });
});

describe('evalAt', () => {
  const evals = [{ cp: 20 }, null, { mate: -1 }, null];
  it('has nothing before the first move', () => {
    expect(evalAt(evals, 0)).toBeNull();
  });
  it('uses the move own score, else the latest earlier one', () => {
    expect(evalAt(evals, 1)).toEqual({ cp: 20 });
    expect(evalAt(evals, 2)).toEqual({ cp: 20 });
    expect(evalAt(evals, 4)).toEqual({ mate: -1 });
    expect(evalAt(evals, 99)).toEqual({ mate: -1 });
  });
});

describe('shownEval', () => {
  // Analysed games end "..., #-1, null": the source has no score for the mating move itself
  const evals = [{ cp: 20 }, { mate: -1 }, null];
  it('is the engine score while the game goes on', () => {
    expect(shownEval(evals, 1, null)).toEqual({ cp: 20 });
    expect(shownEval(evals, 2, null)).toEqual({ mate: -1 });
    // A last move without a score that is not mate keeps the previous score
    expect(shownEval(evals, 3, null)).toEqual({ mate: -1 });
  });
  it('is a checkmate, not "mates in 1", once the mate is on the board', () => {
    const black = shownEval(evals, 3, 'w');
    expect(black).toEqual({ won: 'black' });
    expect(whiteShare(black)).toBe(0);
    expect(evalLabel(black)).toBe('#');
    expect(evalWords(black)).toBe('Checkmate, Black won');
    const white = shownEval([{ mate: 1 }, null], 2, 'b');
    expect(whiteShare(white)).toBe(100);
    expect(evalWords(white)).toBe('Checkmate, White won');
  });
});
