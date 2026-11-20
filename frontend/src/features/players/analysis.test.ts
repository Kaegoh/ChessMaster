import { describe, expect, it } from 'vitest';
import { axisFloor, nearestIndex, rolling, shares } from './analysis';
import { parseProfile, profileSearch } from './urlState';

describe('rolling', () => {
  it('averages each value with the ones before it, up to the window', () => {
    expect(rolling([80, 90, 100], 2)).toEqual([80, 85, 95]);
    expect(rolling([60, 80], 10)).toEqual([60, 70]);
    expect(rolling([], 10)).toEqual([]);
  });
  it('drops values that left the window', () => {
    expect(rolling([0, 0, 90, 90, 90], 3)).toEqual([0, 0, 30, 60, 90]);
  });
});

describe('axisFloor', () => {
  it('rounds the lowest value down to a ten and leaves room at the top', () => {
    expect(axisFloor([84.6, 71.2, 93])).toBe(70);
    expect(axisFloor([99, 98])).toBe(90);
    expect(axisFloor([3])).toBe(0);
    expect(axisFloor([])).toBe(0);
  });
});

describe('shares', () => {
  it('gives percentages of the whole', () => {
    expect(shares([3, 0, 1])).toEqual([75, 0, 25]);
    expect(shares([0, 0])).toEqual([0, 0]);
  });
});

describe('nearestIndex', () => {
  it('picks the nearest point and stays in range', () => {
    expect(nearestIndex(0, 300, 4)).toBe(0);
    expect(nearestIndex(140, 300, 4)).toBe(1);
    expect(nearestIndex(999, 300, 4)).toBe(3);
    expect(nearestIndex(-5, 300, 4)).toBe(0);
    expect(nearestIndex(10, 300, 1)).toBe(0);
  });
});

describe('analysis tab in the URL', () => {
  it('round-trips like the other tabs', () => {
    const st = parseProfile(new URLSearchParams('tab=analysis'));
    expect(st.tab).toBe('analysis');
    expect(profileSearch(st)).toBe('?tab=analysis');
  });
});
