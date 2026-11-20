import { Chess, type Move, type Square } from 'chess.js';

// Move text parsing, formatting and position keys (no React; unit tested)

export const START_FEN = 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1';

export function tryMove(ch: Chess, text: string): Move | null {
  const t = text.replace(/^0-0-0/, 'O-O-O').replace(/^0-0/, 'O-O').replace(/^o-o-o/i, 'O-O-O').replace(/^o-o/i, 'O-O');
  const attempt = (s: string) => {
    try {
      return ch.move(s, { strict: false });
    } catch {
      return null;
    }
  };
  let m = attempt(t);
  if (!m && /=?[nbrq][+#]?$/.test(t)) m = attempt(t.replace(/(=?)([nbrq])([+#]?)$/, (_, e, p, c) => e + p.toUpperCase() + c));
  // Lowercase piece letters such as nf3
  if (!m && /^[nbrqk][a-h1-8x]/.test(t)) m = attempt(t[0].toUpperCase() + t.slice(1));
  return m;
}

const PIECE: Record<string, string> = { pawn: '', knight: 'N', bishop: 'B', rook: 'R', queen: 'Q', king: 'K' };
const SKIP = new Set(['1-0', '0-1', '1/2-1/2', '*', 'then', 'to', 'and', 'takes', 'x']);

export interface ParsedLine {
  path: string[]; // SAN of the legal prefix
  bad: string | null; // the first token that is not a legal move
  ch: Chess; // position after the legal prefix
}

// Accepts "e4 e5 Nf3", "1. e4 e5 2. Nf3", "e2e4", "nf3", "0-0" and "pawn e4, knight f3"
export function parseLine(text: string, initialFen?: string): ParsedLine {
  const raw = text
    .replace(/\{[^}]*\}/g, ' ')
    .replace(/(^|\s)\d+\s*\.+/g, ' ')
    .replace(/[,;]/g, ' ')
    .trim()
    .split(/\s+/)
    .filter(Boolean);
  const toks: Array<string | { p: string; sq: string }> = [];
  for (let i = 0; i < raw.length; i++) {
    const t = raw[i];
    const lw = t.toLowerCase();
    if (SKIP.has(lw)) continue;
    if (lw === 'castle' || lw === 'castles') {
      toks.push('O-O');
      continue;
    }
    if (lw in PIECE) {
      let j = i + 1;
      while (raw[j] && ['to', 'takes', 'x'].includes(raw[j].toLowerCase())) j++;
      if (raw[j]) {
        toks.push({ p: PIECE[lw], sq: raw[j] });
        i = j;
        continue;
      }
    }
    toks.push(t);
  }
  const ch = new Chess(initialFen ?? START_FEN);
  const path: string[] = [];
  let bad: string | null = null;
  for (const t of toks) {
    let m: Move | null;
    if (typeof t === 'string') m = tryMove(ch, t);
    else {
      m = tryMove(ch, t.p + t.sq) || tryMove(ch, t.p + 'x' + t.sq);
      if (!m) {
        const piece = (t.p || 'p').toLowerCase();
        const v = ch.moves({ verbose: true }).find((x) => x.to === t.sq.toLowerCase() && x.piece === piece);
        m = v ? ch.move(v.san) : null;
      }
    }
    if (!m) {
      bad = typeof t === 'string' ? t : `${Object.keys(PIECE).find((k) => PIECE[k] === t.p)} ${t.sq}`;
      break;
    }
    path.push(m.san);
  }
  return { path, bad, ch };
}

export function boardAfter(path: string[], initialFen?: string): Chess {
  const ch = new Chess(initialFen ?? START_FEN);
  // Stops at the first illegal move instead of throwing
  for (const san of path) if (!tryMove(ch, san)) break;
  return ch;
}

export function fmtLine(path: string[]): string {
  return path.map((s, i) => (i % 2 ? s : `${i / 2 + 1}. ${s}`)).join(' ');
}

// "1. e4" for white plies, "1… e5" for black
export function plyLabel(ply: number, san: string, forceNumber = true): string {
  if (ply % 2 === 0) return `${ply / 2 + 1}. ${san}`;
  return forceNumber ? `${(ply - 1) / 2 + 1}… ${san}` : san;
}

// Position key as stored by the importer (python-chess en_passant='legal'): placement, side, castling,
// and the en passant square only when an en passant capture is actually legal
export function positionKey(ch: Chess): string {
  const [placement, side, castling, ep] = ch.fen().split(' ');
  let square = '-';
  if (ep !== '-' && ch.moves({ verbose: true }).some((m) => m.flags.includes('e'))) square = ep;
  return `${placement} ${side} ${castling} ${square}`;
}

export function placementMap(placement: string): Record<string, string> {
  const map: Record<string, string> = {};
  placement.split('/').forEach((row, r) => {
    let f = 0;
    for (const c of row) {
      if (c >= '1' && c <= '8') f += Number(c);
      else {
        map['abcdefgh'[f] + (8 - r)] = c;
        f++;
      }
    }
  });
  return map;
}

export function matedKing(ch: Chess): Square | null {
  if (!ch.isCheckmate()) return null;
  const b = ch.board();
  for (const row of b) for (const p of row) if (p && p.type === 'k' && p.color === ch.turn()) return p.square;
  return null;
}
