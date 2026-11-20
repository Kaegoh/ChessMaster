import { describe, expect, it } from 'vitest';
import { apiQuery, chips, cleanQuery, explorerQuery, gamesPath, gamesSearch, legacySearchPath, PAGE_SIZE, parseGames, patchQuery } from './filters';

const parse = (s: string) => parseGames(new URLSearchParams(s));
const labels = (q: Record<string, string>) => chips(cleanQuery(q)).map((c) => c.label);

describe('Games URL state', () => {
  it('starts with no filters, newest first, as a table, on page 1', () => {
    expect(parse('')).toEqual({ query: {}, sort: 'newest', view: 'table', page: 1 });
    expect(gamesSearch(parse(''))).toBe('');
  });
  it('round-trips every filter', () => {
    const url = '?text=maia&player=Ediz_Gurel&side=black&opponent=chess-art-us&exact=true&opening=Sicilian&ecoFrom=B90&ecoTo=B99&line=e4+c5+Nf3&turn=9&turnColor=black&turnMove=O-O'
      + '&ratingMin=2400&ratingMax=2600&ratingOf=white&dateFrom=2025-01-05&dateTo=2025-01-09&timeClass=bullet%2Cblitz&timeControl=180%2B0&result=1-0%2C1%2F2-1%2F2'
      + '&endedBy=checkmate%2Ctime&movesMin=10&movesMax=40&analysed=true&uploaded=false&sort=rating&view=boards&page=3';
    const st = parse(url);
    expect(st.query.timeControl).toBe('180+0');
    expect(st).toMatchObject({ sort: 'rating', view: 'boards', page: 3 });
    expect(gamesSearch(st)).toBe(url);
    expect(parse(gamesSearch(st))).toEqual(st);
  });
  it('drops what the API would refuse', () => {
    const st = parse('?ecoFrom=Z9&ratingMin=abc&dateFrom=2025-13-40&timeClass=bullet,hyper&result=2-0&endedBy=boredom&sort=oldest&view=list&page=-2&junk=1&analysed=maybe&movesMax=99999');
    expect(st).toEqual({ query: { timeClass: 'bullet' }, sort: 'newest', view: 'table', page: 1 });
  });
  it('drops filters that need another one', () => {
    expect(cleanQuery({ side: 'white' })).toEqual({});
    expect(cleanQuery({ exact: 'true' })).toEqual({});
    expect(cleanQuery({ opponent: 'bob', exact: 'true' })).toEqual({ opponent: 'bob', exact: 'true' });
    expect(cleanQuery({ ecoTo: 'B99' })).toEqual({});
    expect(cleanQuery({ ratingOf: 'white' })).toEqual({});
    expect(cleanQuery({ turn: '9', turnColor: 'black' })).toEqual({});
    expect(cleanQuery({ turn: '9', turnMove: 'O-O' })).toEqual({ turn: '9', turnColor: 'white', turnMove: 'O-O' });
  });
  it('writes one spelling of each value', () => {
    expect(cleanQuery({ ecoFrom: 'b9', timeClass: 'rapid,bullet', ratingMin: '0900', line: '1. e4 e5 2. Nf3 Zz9' }))
      .toEqual({ ecoFrom: 'B9', timeClass: 'bullet,rapid', ratingMin: '900', line: 'e4 e5 Nf3' });
  });
  it('builds links for the rest of the app', () => {
    expect(gamesPath()).toBe('/games');
    expect(gamesPath({ endedBy: 'checkmate' }, 'rating')).toBe('/games?endedBy=checkmate&sort=rating');
    expect(gamesPath({ player: 'maia1', exact: 'true', uploaded: 'false' })).toBe('/games?player=maia1&exact=true&uploaded=false');
    // An old /?s= link carried the filters in one encoded parameter
    expect(legacySearchPath('player=maia1&side=white')).toBe('/games?player=maia1&side=white');
    expect(legacySearchPath('')).toBe('/games');
  });
  it('pages the two views differently, 20 boards filling rows of 4, 2 or 1', () => {
    expect(PAGE_SIZE).toEqual({ table: 25, boards: 20 });
    for (const cols of [4, 2, 1]) expect(PAGE_SIZE.boards % cols).toBe(0);
  });
});

describe('patchQuery', () => {
  it('sets, replaces and removes', () => {
    const q = patchQuery({ player: 'a', side: 'white' }, { opponent: 'b' });
    expect(q).toEqual({ player: 'a', side: 'white', opponent: 'b' });
    expect(patchQuery(q, { player: '' })).toEqual({ opponent: 'b' });
    expect(patchQuery({ ecoFrom: 'B90', ecoTo: 'B99' }, { ecoFrom: '' })).toEqual({});
  });
});

describe('apiQuery', () => {
  it('sends a position line as the position it reaches', () => {
    const q = apiQuery({ pos: 'e4 c5', timeClass: 'blitz' });
    expect(q).toEqual({ fen: 'rnbqkbnr/pp1ppppp/8/2p5/4P3/8/PPPP1PPP/RNBQKBNR w KQkq -', timeClass: 'blitz' });
  });
  it('names whose rating a bound applies to', () => {
    expect(apiQuery({ ratingMin: '2400' })).toEqual({ ratingMin: '2400', ratingOf: 'avg' });
    expect(apiQuery({ ratingMax: '2400', ratingOf: 'black' })).toEqual({ ratingMax: '2400', ratingOf: 'black' });
    expect(apiQuery({})).toEqual({});
  });
});

describe('chips (active filters)', () => {
  it('names the filters of a search', () => {
    expect(labels({ player: 'maia1', side: 'white', opening: 'Sicilian', ratingMin: '1400', timeClass: 'blitz,rapid' }))
      .toEqual(['Player: maia1 as white', 'Opening: Sicilian', 'Avg rating 1400+', 'Blitz', 'Rapid']);
    expect(labels({ opponent: 'bob', ecoFrom: 'B90', ecoTo: 'B99', line: 'e4 c5', pos: 'd4 d5', turn: '9', turnColor: 'black', turnMove: 'O-O' }))
      .toEqual(['vs bob', 'ECO B90–B99', 'Starts 1. e4 c5', 'Position after 1. d4 d5', '9… O-O']);
    expect(labels({ ratingMin: '2000', ratingMax: '2200', ratingOf: 'black', dateFrom: '2025-01-05', dateTo: '2025-01-09', movesMax: '12', result: '1/2-1/2', endedBy: 'time,checkmate', text: 'maia' }))
      .toEqual(['“maia”', 'Black rating 2000–2200', '5 Jan to 9 Jan 2025', 'Draw', 'Ended by checkmate', 'Lost on time', 'up to 12 moves']);
    expect(labels({ dateFrom: '2025-01-05' })).toEqual(['From 5 Jan 2025']);
    expect(labels({ movesMin: '150', timeControl: '180+0', uploaded: 'true' })).toEqual(['180+0', '150+ moves', 'Uploaded']);
  });
  it('says which way the analysis filter goes', () => {
    expect(labels({ analysed: 'true' })).toEqual(['Analysed']);
    // analysed=false returns the games without analysis, so the chip must not read "Analysed"
    expect(labels({ analysed: 'false' })).toEqual(['Not analysed']);
  });
  it('shows no chip for the player page scope (exact, not uploaded) or an empty search', () => {
    expect(labels({ player: 'maia1', exact: 'true', uploaded: 'false' })).toEqual(['Player: maia1']);
    expect(labels({})).toEqual([]);
  });
  it('removes one filter per chip, and what hangs on it', () => {
    const q = cleanQuery({ player: 'a', side: 'white', exact: 'true', timeClass: 'bullet,blitz', ratingMin: '2000', ratingOf: 'white' });
    const by = Object.fromEntries(chips(q).map((c) => [c.k, c.without]));
    expect(by.player).toEqual({ timeClass: 'bullet,blitz', ratingMin: '2000', ratingOf: 'white' });
    expect(by['timeClass:bullet']).toMatchObject({ player: 'a', timeClass: 'blitz' });
    expect(by.rating).toEqual({ player: 'a', side: 'white', exact: 'true', timeClass: 'bullet,blitz' });
  });
});

describe('explorerQuery', () => {
  it('carries the explorer line and filters', () => {
    expect(explorerQuery(['Nf3', 'e6'], { cls: ['blitz'], rmin: '2000', rmax: '', ev: true }))
      .toEqual({ pos: 'Nf3 e6', ratingMin: '2000', timeClass: 'blitz', analysed: 'true' });
    expect(explorerQuery([], { cls: [], rmin: '', rmax: '', ev: false })).toEqual({});
  });
});
