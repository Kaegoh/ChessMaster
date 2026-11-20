import { describe, expect, it } from 'vitest';
import { Chess } from 'chess.js';
import { fmtLine, parseLine, plyLabel, positionKey } from './line';
import { Openings, type OpeningRow } from './openings';

describe('parseLine', () => {
  it('accepts every documented form', () => {
    const want = ['e4', 'e5', 'Nf3'];
    for (const text of ['e4 e5 Nf3', '1. e4 e5 2. Nf3', 'e2e4 e7e5 g1f3', 'e4 e5 nf3', 'pawn e4, pawn e5, knight f3', '1.e4 e5 2.Nf3 1-0']) {
      expect(parseLine(text).path, text).toEqual(want);
    }
  });
  it('accepts zero castling', () => {
    expect(parseLine('e4 e5 Nf3 Nc6 Bc4 Bc5 0-0').path.at(-1)).toBe('O-O');
  });
  it('keeps the legal prefix and names the bad token', () => {
    const r = parseLine('e4 e5 Ke3 Nc6');
    expect(r.path).toEqual(['e4', 'e5']);
    expect(r.bad).toBe('Ke3');
  });
  it('handles empty text', () => {
    expect(parseLine('  ')).toMatchObject({ path: [], bad: null });
  });
});

describe('positionKey', () => {
  it('writes en passant only when a capture is legal', () => {
    expect(positionKey(parseLine('e4').ch)).toBe('rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq -');
    expect(positionKey(parseLine('e4 a6 e5 d5').ch)).toBe('rnbqkbnr/1pp1pppp/p7/3pP3/8/8/PPPP1PPP/RNBQKBNR w KQkq d6');
  });
  it('is the same for transposed move orders', () => {
    expect(positionKey(parseLine('Nf3 Nf6 d4').ch)).toBe(positionKey(parseLine('d4 Nf6 Nf3').ch));
  });
  it('matches the start position key', () => {
    expect(positionKey(new Chess())).toBe('rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq -');
  });
});

describe('labels', () => {
  it('formats lines and plies', () => {
    expect(fmtLine(['e4', 'e5', 'Nf3'])).toBe('1. e4 e5 2. Nf3');
    expect(plyLabel(0, 'e4')).toBe('1. e4');
    expect(plyLabel(3, 'Nc6')).toBe('2… Nc6');
  });
});

describe('Openings', () => {
  const rows: OpeningRow[] = [
    ['C20', "King's Pawn Game", 'e4 e5'],
    ['C40', "King's Knight Opening", 'e4 e5 Nf3'],
    ['B20', 'Sicilian Defense', 'e4 c5'],
  ];
  const o = new Openings(rows);
  it('names a line by its longest named prefix', () => {
    expect(o.forPath(['e4', 'e5', 'Nf3', 'Nc6'])?.name).toBe("King's Knight Opening");
    expect(o.forPath(['d4'])).toBeNull();
  });
  it('searches by name or ECO prefix', () => {
    expect(o.search('sicil').map((r) => r[0])).toEqual(['B20']);
    expect(o.search('C4').map((r) => r[0])).toEqual(['C40']);
  });
});
