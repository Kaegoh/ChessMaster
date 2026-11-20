import type { GameSummary, Result } from './types';

export interface EditForm {
  white: string;
  black: string;
  result: Result;
  date: string; // YYYY-MM-DD or empty
}

export const formOf = (g: GameSummary): EditForm => ({ white: g.white, black: g.black, result: g.result, date: g.playedAt ? g.playedAt.slice(0, 10) : '' });

// PATCH body with only the changed fields
export function editBody(g: GameSummary, f: EditForm): Record<string, string> {
  const body: Record<string, string> = {};
  if (f.white.trim() !== g.white) body.white = f.white.trim();
  if (f.black.trim() !== g.black) body.black = f.black.trim();
  if (f.result !== g.result) body.result = f.result;
  if (f.date && f.date !== (g.playedAt ?? '').slice(0, 10)) {
    // Keep the time of day; a date alone means midnight UTC
    const time = g.playedAt ? new Date(g.playedAt).toISOString().slice(11, 19) : '00:00:00';
    body.playedAt = `${f.date}T${time}Z`;
  }
  return body;
}

// Query keys whose data shows game fields; refreshed after an edit or delete
export const GAME_KEYS = ['uploads', 'games', 'game', 'explorer', 'count', 'allGames', 'playlist', 'playlists', 'player', 'players'];
