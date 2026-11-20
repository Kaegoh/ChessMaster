import { describe, expect, it } from 'vitest';
import { barWidth, endgamesPath, endgamesSearch, FAMILIES, isType, parseEndgames, railTypes, share, shortFamily } from './endgames';

const parse = (s: string) => parseEndgames(new URLSearchParams(s));

describe('endgame browse state', () => {
  it('reads a family, an exact type, the view and the page', () => {
    expect(parse('family=Rook+endgame&type=KRPP+v+KRP&view=boards&page=3'))
      .toEqual({ family: 'Rook endgame', type: 'KRPP v KRP', view: 'boards', page: 3 });
    expect(parse('family=Rook%20endgame')).toEqual({ family: 'Rook endgame', type: null, view: 'table', page: 1 });
  });

  it('falls back to the overview for an unknown family, dropping what depends on it', () => {
    expect(parse('family=Rook&type=KRPP+v+KRP&page=4')).toEqual({ family: null, type: null, view: 'table', page: 1 });
    expect(parse('type=KRPP+v+KRP')).toEqual({ family: null, type: null, view: 'table', page: 1 });
    expect(parse('')).toEqual({ family: null, type: null, view: 'table', page: 1 });
  });

  it('drops a type that is not two material signatures, and a bad page', () => {
    expect(parse('family=Rook+endgame&type=rook').type).toBeNull();
    expect(parse('family=Rook+endgame&type=KPR+v+KR').type).toBeNull();
    expect(parse('family=Rook+endgame&page=0').page).toBe(1);
    expect(parse('family=Rook+endgame&page=1.5').page).toBe(1);
    expect(parse('family=Rook+endgame&view=grid').view).toBe('table');
  });

  it('writes only what differs from the defaults and reads its own links back', () => {
    expect(endgamesSearch({})).toBe('');
    expect(endgamesSearch({ family: null, type: 'KR v K', page: 3 })).toBe('');
    expect(endgamesSearch({ family: 'Rook endgame', view: 'table', page: 1 })).toBe('?family=Rook+endgame');
    const full = { family: 'Opposite-coloured bishops', type: 'KBPP v KBP', view: 'boards' as const, page: 7 };
    expect(parse(endgamesSearch(full).slice(1))).toEqual(full);
    for (const [family] of FAMILIES) expect(parse(endgamesSearch({ family }).slice(1)).family).toBe(family);
  });

  it('builds links for the overview, a family and a type', () => {
    expect(endgamesPath()).toBe('/games/endgames');
    expect(endgamesPath('Queen v rook')).toBe('/games/endgames?family=Queen+v+rook');
    expect(endgamesPath('Queen v rook', 'KQ v KR')).toBe('/games/endgames?family=Queen+v+rook&type=KQ+v+KR');
    expect(endgamesPath(null, 'KQ v KR')).toBe('/games/endgames');
  });
});

describe('endgame labels', () => {
  it('knows fifteen families, each with a distinct short form', () => {
    expect(FAMILIES).toHaveLength(15);
    expect(new Set(FAMILIES.map(([, short]) => short)).size).toBe(15);
    expect(shortFamily('Rook and minor pieces')).toBe('R + minor');
    expect(Math.max(...FAMILIES.map(([, short]) => short.length))).toBeLessThanOrEqual(9);
    expect(shortFamily('Something new')).toBe('Something new');
  });

  it('accepts material signatures in piece order only', () => {
    expect(isType('K v K')).toBe(true);
    expect(isType('KQRBNPP v KRPPP')).toBe(true);
    expect(isType('KRP vs KR')).toBe(false);
    expect(isType('KNB v K')).toBe(false);
    expect(isType('K' + 'P'.repeat(40) + ' v K')).toBe(false);
  });
});

describe('endgame numbers', () => {
  it('gives shares as whole per cents, keeping small ones visible', () => {
    expect(share(40219, 383785)).toBe('10%');
    expect(share(2310, 1000000)).toBe('<1%');
    expect(share(0, 100)).toBe('0%');
    expect(share(5, 0)).toBe('–');
  });

  it('scales bars to the longest one and never hides a count', () => {
    expect(barWidth(121376, 121376)).toBe(100);
    expect(barWidth(40219, 121376)).toBe(33.1);
    expect(barWidth(3, 121376)).toBe(1);
    expect(barWidth(0, 121376)).toBe(0);
    expect(barWidth(5, 0)).toBe(0);
  });

  it('lists a family\'s common types and adds a rarer selected one', () => {
    const f = { family: 'Rook endgame', games: 10, typeCount: 5, types: [{ type: 'KRP v KR', games: 6 }, { type: 'KR v KR', games: 2 }] };
    expect(railTypes(f, null)).toEqual(f.types);
    expect(railTypes(f, 'KR v KR')).toEqual(f.types);
    expect(railTypes(f, 'KRPP v KR')).toEqual([...f.types, { type: 'KRPP v KR', games: null }]);
  });
});
