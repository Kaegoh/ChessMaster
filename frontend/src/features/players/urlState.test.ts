import { describe, expect, it } from 'vitest';
import { cmpv, nextSort, sortRows } from './sorting';
import { chartClass, gamesParams, LB_MAX_PAGE, lbParams, lbSearch, lbSortClick, parseLb, parsePage, parseProfile, profileSearch } from './urlState';

const lb = (text: string) => parseLb(new URLSearchParams(text));

describe('leaderboard URL state', () => {
  it('has the defaults for an empty query', () => {
    expect(lb('')).toEqual({ sort: 'games', order: 'desc', cls: 'all', period: 'all', min: 10, q: '' });
    expect(lbSearch(lb(''))).toBe('');
  });
  it('reads every part', () => {
    expect(lb('sort=rating&class=bullet&period=14&min=20&q=mag')).toEqual({ sort: 'rating', order: 'desc', cls: 'bullet', period: '14', min: 20, q: 'mag' });
  });
  it('falls back on anything it does not know', () => {
    expect(lb('sort=height&order=up&class=hyper&period=30&min=lots')).toEqual(lb(''));
  });
  it('keeps the minimum inside the range the API accepts', () => {
    expect(lb('min=1').min).toBe(5);
    expect(lb('min=9999').min).toBe(500);
    expect(lb('min=2.5').min).toBe(10);
  });
  it('sorts names A to Z unless told otherwise', () => {
    expect(lb('sort=username').order).toBe('asc');
    expect(lb('sort=username&order=desc').order).toBe('desc');
    expect(lbSearch(lb('sort=username&order=asc'))).toBe('?sort=username');
  });
  it('trims the search text to what the API takes', () => {
    expect(lb('q=' + '+mag+').q).toBe('mag');
    expect(lb('q=' + 'x'.repeat(50)).q).toHaveLength(30);
  });
  it('round-trips and leaves defaults out', () => {
    const text = '?sort=change&order=asc&class=rapid&period=7&min=50&q=mag';
    expect(lbSearch(lb(text))).toBe(text);
    expect(lbSearch(lb('sort=games&order=desc&class=all&period=all&min=10'))).toBe('');
  });
  it('builds the API query', () => {
    expect(lbParams(lb('sort=rating&class=bullet&period=14&min=20&q=mag'), 25)).toEqual({
      sort: 'rating', order: 'desc', timeClass: 'bullet', period: '14', minGames: 20, prefix: 'mag', limit: 25, offset: 25,
    });
    const plain = lbParams(lb(''), 0);
    expect(plain.timeClass).toBeUndefined();
    expect(plain.period).toBeUndefined();
    expect(plain.prefix).toBeUndefined();
  });
  it('flips the order on a second click and starts a new column at its natural order', () => {
    const once = lbSortClick(lb(''), 'rating');
    expect([once.sort, once.order]).toEqual(['rating', 'desc']);
    expect(lbSortClick(once, 'rating').order).toBe('asc');
    expect(lbSortClick(once, 'username').order).toBe('asc');
  });
});

describe('profile URL state', () => {
  const profile = (text: string) => parseProfile(new URLSearchParams(text));
  it('has the defaults for an empty query', () => {
    expect(profile('')).toEqual({ tab: 'games', metric: 'rating', cls: '', range: 'all', res: 'all', col: 'all', gcls: 'all' });
    expect(profileSearch(profile(''))).toBe('');
  });
  it('round-trips and ignores unknown values', () => {
    const text = '?tab=opponents&metric=net&cls=all&range=14&res=won&col=black&gcls=bullet';
    expect(profileSearch(profile(text))).toBe(text);
    expect(profile('tab=secrets&metric=elo&range=90&res=maybe')).toEqual(profile(''));
  });
  it('never draws a rating line across time classes', () => {
    expect(chartClass('all', 'rating', ['bullet', 'blitz'])).toBe('bullet');
    expect(chartClass('all', 'score', ['bullet', 'blitz'])).toBe('all');
    expect(chartClass('', 'rating', ['bullet', 'blitz'])).toBe('bullet');
    expect(chartClass('blitz', 'rating', ['bullet', 'blitz'])).toBe('blitz');
    expect(chartClass('rapid', 'net', ['bullet', 'blitz'])).toBe('bullet');
    expect(chartClass('', 'rating', [])).toBe('all');
  });
  it('sends only the chosen game filters', () => {
    expect(gamesParams(profile('res=lost&col=white&gcls=blitz'), 40, 20)).toEqual({ outcome: 'lost', colour: 'white', timeClass: 'blitz', limit: 20, offset: 40 });
    expect(gamesParams(profile(''), 0, 20)).toEqual({ outcome: undefined, colour: undefined, timeClass: undefined, limit: 20, offset: 0 });
  });
});

describe('table sorting', () => {
  it('puts missing values last in both directions', () => {
    expect(sortRows([3, null, 1, 2], (x) => x, -1)).toEqual([3, 2, 1, null]);
    expect(sortRows([3, null, 1, 2], (x) => x, 1)).toEqual([1, 2, 3, null]);
  });
  it('compares text as text', () => {
    expect(sortRows(['b', 'C', 'a'], (x) => x.toLowerCase(), 1)).toEqual(['a', 'b', 'C']);
    expect(cmpv('a', 'b', -1)).toBeGreaterThan(0);
  });
  it('flips the same column, starts numbers high and text at A', () => {
    expect(nextSort({ k: 'games', dir: -1 }, 'games', true)).toEqual({ k: 'games', dir: 1 });
    expect(nextSort({ k: 'games', dir: -1 }, 'score', true)).toEqual({ k: 'score', dir: -1 });
    expect(nextSort({ k: 'games', dir: -1 }, 'name', false)).toEqual({ k: 'name', dir: 1 });
  });
});

describe('leaderboard page', () => {
  const page = (text: string) => parsePage(new URLSearchParams(text));
  it('defaults to 1 and ignores bad values', () => {
    expect(page('')).toBe(1);
    expect(page('page=0')).toBe(1);
    expect(page('page=-3')).toBe(1);
    expect(page('page=2.5')).toBe(1);
    expect(page('page=abc')).toBe(1);
  });
  it('stops at the last page the API serves', () => {
    expect(page('page=7')).toBe(7);
    expect(page('page=99999')).toBe(LB_MAX_PAGE);
  });
  it('is written to the link only past page 1', () => {
    expect(lbSearch(lb('sort=rating'), 1)).toBe('?sort=rating');
    expect(lbSearch(lb('sort=rating'), 3)).toBe('?sort=rating&page=3');
    expect(lbSearch(lb(''), 2)).toBe('?page=2');
  });
});
