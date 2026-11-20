// Splitting PGN text into games and request batches (no React; unit tested)

export const MAX_GAMES = 100; // backend limit per request
export const MAX_BYTES = 1_900_000; // under the backend's 2 MB, leaving room for the JSON wrapper

export interface PgnGame {
  text: string;
  headers: Record<string, string>;
}

// A tag line after movetext starts the next game, as the backend splits (blank lines are optional)
export function splitGames(text: string): PgnGame[] {
  const lines = text.replace(/^﻿/, '').replace(/\r\n?/g, '\n').split('\n');
  const games: string[][] = [];
  let cur: string[] = [];
  let moves = false; // movetext seen in the current game
  let ended = false; // a blank line after movetext ends the game, as python-chess reads it
  let comment = false;
  for (const line of lines) {
    const t = line.trim();
    const tag = !comment && TAG.test(t);
    if (!comment && t && (ended || (tag && moves))) {
      games.push(cur);
      cur = [];
      moves = false;
      ended = false;
    }
    cur.push(line);
    if (!t) {
      if (moves && !comment) ended = true;
      continue;
    }
    if (tag) continue;
    // Braces may span lines; a tag-like line inside a comment is not a new game
    let content = comment;
    for (const c of t) {
      if (comment) {
        if (c === '}') comment = false;
      } else if (c === '{') {
        comment = true;
      } else if (c === ';') {
        break;
      } else if (!/\s/.test(c)) {
        content = true;
      }
    }
    if (content && !t.startsWith('%')) moves = true;
  }
  games.push(cur);
  return games
    .map((g) => g.join('\n').trim())
    // A record of only comments holds no game
    .filter((g) => g && g.split('\n').some((l) => { const t = l.trim(); return t && !t.startsWith(';') && !t.startsWith('%'); }))
    .map((g) => {
      // Headers come from the tag block before the movetext only
      const headers: Record<string, string> = {};
      for (const line of g.split('\n')) {
        const t = line.trim();
        if (!t) continue;
        const m = /^\[(\w+)\s+"((?:[^"\\]|\\.)*)"\]$/.exec(t);
        if (!m) break;
        headers[m[1]] = m[2].replace(/\\(.)/g, '$1');
      }
      return { text: g, headers };
    });
}

// python-chess TAG_REGEX
const TAG = /^\[([A-Za-z0-9][A-Za-z0-9_+#=:-]*)\s+"([^\r]*)"\]\s*$/;

const bytes = (s: string) => new TextEncoder().encode(s).length;

// Consecutive batches of at most MAX_GAMES games and MAX_BYTES of text; indexes refer to the input
export function batches(texts: string[], maxGames = MAX_GAMES, maxBytes = MAX_BYTES): number[][] {
  const out: number[][] = [];
  let cur: number[] = [];
  let size = 0;
  texts.forEach((t, i) => {
    const b = bytes(t) + 2;
    if (cur.length && (cur.length >= maxGames || size + b > maxBytes)) {
      out.push(cur);
      cur = [];
      size = 0;
    }
    cur.push(i);
    size += b;
  });
  if (cur.length) out.push(cur);
  return out;
}

export function moveText(game: string): string {
  return game.replace(/^\s*\[[^\]]*\]\s*$/gm, ' ').replace(/\{[^}]*\}/g, ' ').replace(/;[^\n]*/g, ' ').replace(/\$\d+/g, ' ').replace(/[!?]+/g, '');
}
