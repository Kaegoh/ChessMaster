import { describe, expect, it } from 'vitest';
import { cursorFor, emptyTrail, pageCount, readTrail, rowRange, trailAfter } from './paging';

describe('cursor trail', () => {
  const key = '?timeClass=bullet 25';
  it('needs no cursor for page 1 and cannot open a later page from nothing', () => {
    const t = emptyTrail(key);
    expect(cursorFor(1, t)).toBeNull();
    expect(cursorFor(2, t)).toBeUndefined();
  });
  it('Next adds the cursor the page returned, with the total from page 1', () => {
    let t = trailAfter(emptyTrail(key), 1, 'c2', 6078);
    expect(t).toEqual({ key, cursors: ['c2'], total: 6078 });
    // Later pages report no total; the one from page 1 is carried along
    t = trailAfter(t, 2, 'c3', null);
    expect(t).toEqual({ key, cursors: ['c2', 'c3'], total: 6078 });
    expect(cursorFor(2, t)).toBe('c2');
    expect(cursorFor(3, t)).toBe('c3');
    expect(cursorFor(4, t)).toBeUndefined();
  });
  it('Previous keeps the trail, and Next from an earlier page replaces what followed', () => {
    const t = { key, cursors: ['c2', 'c3', 'c4'], total: 100 };
    expect(cursorFor(2, t)).toBe('c2');
    expect(trailAfter(t, 2, 'c3b', null).cursors).toEqual(['c2', 'c3b']);
  });
  it('reads a trail back from a history entry only when it belongs to the same filters and page size', () => {
    const t = { key, cursors: ['c2'], total: 40 };
    expect(readTrail({ trail: t }, key)).toEqual(t);
    expect(readTrail({ trail: t }, '?timeClass=blitz 25')).toEqual(emptyTrail('?timeClass=blitz 25'));
    expect(readTrail({ trail: t }, '?timeClass=bullet 20').cursors).toEqual([]);
    expect(readTrail(null, key)).toEqual(emptyTrail(key));
    expect(readTrail({ trail: { key, cursors: [1, ''] } }, key)).toEqual(emptyTrail(key));
    expect(readTrail({ trail: { key, cursors: ['c2'], total: 'many' } }, key).total).toBeNull();
  });
});

describe('page figures', () => {
  it('counts pages', () => {
    expect(pageCount(1_000_000, 25)).toBe(40_000);
    expect(pageCount(6078, 25)).toBe(244);
    expect(pageCount(6078, 20)).toBe(304);
    expect(pageCount(25, 25)).toBe(1);
    expect(pageCount(0, 25)).toBe(1);
  });
  it('numbers the rows on a page', () => {
    expect(rowRange(1, 25, 25)).toEqual([1, 25]);
    expect(rowRange(3, 25, 25)).toEqual([51, 75]);
    expect(rowRange(4, 25, 12)).toEqual([76, 87]);
    expect(rowRange(3, 20, 20)).toEqual([41, 60]);
  });
});
