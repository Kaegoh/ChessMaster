import { describe, expect, it } from 'vitest';
import { batches, splitGames } from './pgn';

const game = (w: string, moves = '1. e4 e5 1/2-1/2') => `[White "${w}"]\n[Black "B"]\n[Result "1/2-1/2"]\n\n${moves}\n`;

describe('splitGames', () => {
  it('splits games with and without blank lines between them', () => {
    expect(splitGames(game('A') + '\n' + game('C')).map((g) => g.headers.White)).toEqual(['A', 'C']);
    expect(splitGames(game('A') + game('C')).map((g) => g.headers.White)).toEqual(['A', 'C']);
  });
  it('ignores a tag-like line inside a comment', () => {
    const text = '[White "A"]\n\n1. e4 { note\n[White "X"]\n} e5 1/2-1/2\n';
    const games = splitGames(text);
    expect(games).toHaveLength(1);
    expect(games[0].headers.White).toBe('A');
  });
  it('reads escaped quotes in headers and drops empty input', () => {
    expect(splitGames('[White "A \\"B\\""]\n\n1. e4 *')[0].headers.White).toBe('A "B"');
    expect(splitGames('  \n')).toEqual([]);
  });
});

describe('batches', () => {
  it('respects the game and byte limits', () => {
    expect(batches(['a', 'b', 'c'], 2, 1000)).toEqual([[0, 1], [2]]);
    // Each game counts its text plus a 2 byte separator
    expect(batches(['aaaa', 'bbbb', 'c'], 10, 9)).toEqual([[0], [1, 2]]);
    expect(batches([], 2, 10)).toEqual([]);
  });
});

describe('splitGames matches the backend split', () => {
  it('treats a leading ; comment as no game', () => {
    expect(splitGames('; exported\n' + game('A'))).toHaveLength(1);
  });
  it('ends a game at a blank line inside movetext', () => {
    expect(splitGames('[White "A"]\n\n1. e4 e5\n\n2. Nf3 *\n')).toHaveLength(2);
  });
  it('ignores a brace inside a tag value', () => {
    expect(splitGames('[Event "x{y"]\n\n1. e4 *\n\n[Event "z"]\n\n1. d4 *\n')).toHaveLength(2);
  });
});
