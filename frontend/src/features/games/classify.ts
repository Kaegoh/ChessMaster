import { parseLine } from '../../chess/line';
import { ecoCode } from './filters';

// Works out what was typed into a search box: a move line, an ECO code, or a name (player or opening).
// The home search box and the Games quick-find share this.

export type Found =
  | { kind: 'empty' }
  | { kind: 'line'; path: string[]; bad: string | null }
  | { kind: 'eco'; eco: string }
  | { kind: 'text'; text: string };

export function classify(input: string): Found {
  const t = input.trim();
  if (!t) return { kind: 'empty' };
  // A whole ECO code: a letter and two digits. "c4" and "e4" stay moves.
  if (/^[A-Ea-e]\d\d$/.test(t)) return { kind: 'eco', eco: ecoCode(t) };
  const parsed = parseLine(t);
  if (parsed.path.length) return { kind: 'line', path: parsed.path, bad: parsed.bad };
  return [...t].length >= 2 ? { kind: 'text', text: t.slice(0, 100) } : { kind: 'empty' };
}

// The filter change a find stands for when nothing more specific is picked from the suggestions
export function foundPatch(f: Found): Record<string, string> | null {
  if (f.kind === 'line') return { line: f.path.join(' ') };
  if (f.kind === 'eco') return { ecoFrom: f.eco, ecoTo: '' };
  if (f.kind === 'text') return { text: f.text };
  return null;
}
