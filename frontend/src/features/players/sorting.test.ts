import { describe, expect, it } from 'vitest';
import { cmpv, nextSort, sortRows, timeControlValue } from './sorting';

describe('timeControlValue', () => {
  it('orders time controls by base time, then increment', () => {
    const tcs = ['1200+0', '180+0', '60+0', '10800+180', '180+2', '60+10', '-'];
    const sorted = sortRows(tcs, timeControlValue, 1);
    expect(sorted).toEqual(['60+0', '60+10', '180+0', '180+2', '1200+0', '10800+180', '-']);
  });
  it('keeps a missing time control last in both directions', () => {
    expect(sortRows(['-', '60+0', '300+3'], timeControlValue, -1)).toEqual(['300+3', '60+0', '-']);
    expect(timeControlValue('-')).toBeNull();
    expect(timeControlValue('')).toBeNull();
  });
});

describe('cmpv and nextSort', () => {
  it('puts missing values last in either direction', () => {
    expect(sortRows([3, null, 1, undefined, 2], (x) => x, 1)).toEqual([1, 2, 3, null, undefined]);
    expect(sortRows([3, null, 1, 2], (x) => x, -1)).toEqual([3, 2, 1, null]);
    expect(cmpv('b', 'a', 1)).toBeGreaterThan(0);
  });
  it('flips the same column and starts a new one by its type', () => {
    expect(nextSort({ k: 'games', dir: -1 }, 'games', true)).toEqual({ k: 'games', dir: 1 });
    expect(nextSort({ k: 'games', dir: -1 }, 'name', false)).toEqual({ k: 'name', dir: 1 });
    expect(nextSort({ k: 'name', dir: 1 }, 'score', true)).toEqual({ k: 'score', dir: -1 });
  });
});
