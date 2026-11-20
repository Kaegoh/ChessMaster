import { describe, expect, it } from 'vitest';
import { classify, foundPatch } from './classify';

describe('classify (what was typed into a search box)', () => {
  it('reads a move line, in any of the accepted spellings', () => {
    expect(classify('e4 c5 Nf3')).toEqual({ kind: 'line', path: ['e4', 'c5', 'Nf3'], bad: null });
    expect(classify('1. d4 d5 2. c4')).toMatchObject({ kind: 'line', path: ['d4', 'd5', 'c4'] });
    expect(classify('e4 e5 Zz9')).toEqual({ kind: 'line', path: ['e4', 'e5'], bad: 'Zz9' });
  });
  it('reads a whole ECO code, but keeps pawn moves as moves', () => {
    expect(classify('B90')).toEqual({ kind: 'eco', eco: 'B90' });
    expect(classify('c50')).toEqual({ kind: 'eco', eco: 'C50' });
    expect(classify('c4')).toMatchObject({ kind: 'line', path: ['c4'] });
    expect(classify('e4')).toMatchObject({ kind: 'line', path: ['e4'] });
    expect(classify('F12')).toEqual({ kind: 'text', text: 'F12' });
  });
  it('treats anything else of two characters or more as a name', () => {
    expect(classify('  Ediz_Gurel ')).toEqual({ kind: 'text', text: 'Ediz_Gurel' });
    expect(classify('Sicilian Defense')).toEqual({ kind: 'text', text: 'Sicilian Defense' });
    expect(classify('z')).toEqual({ kind: 'empty' });
    expect(classify('   ')).toEqual({ kind: 'empty' });
  });
});

describe('foundPatch', () => {
  it('turns a find into filters', () => {
    expect(foundPatch(classify('e4 c5 Nf3'))).toEqual({ line: 'e4 c5 Nf3' });
    expect(foundPatch(classify('b90'))).toEqual({ ecoFrom: 'B90', ecoTo: '' });
    expect(foundPatch(classify('Najdorf'))).toEqual({ text: 'Najdorf' });
    expect(foundPatch(classify(''))).toBeNull();
  });
});
