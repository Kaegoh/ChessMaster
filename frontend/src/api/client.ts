import { mask, parseServerTiming, record } from './log';
import type {
  Breakdown, BreakdownBy, Containing, EndgameFamilies, ExplorerResponse, GameAnalysis, GameDetail, GameQuery, GameSummary, Leaderboard, LeaderboardParams, Page,
  PlayerAnalysis, PlayerGames, PlayerGamesParams, PlayerRow, PlayerStats, Playlist, PlaylistDetail, PlaylistItem, PlaylistSaved, UploadResult, User,
} from './types';

// One typed client over the REST API. Pages use these through TanStack Query, never fetch directly.

export class ApiError extends Error {
  constructor(public status: number, public code: string, message: string) {
    super(message);
  }
}

// Large bodies (PGN text, long lists) are shortened in the log
function forLog(value: unknown): unknown {
  const text = JSON.stringify(value);
  if (text === undefined || text.length <= 20000) return value;
  return `${text.slice(0, 20000)}… (${text.length.toLocaleString('en-US')} characters)`;
}

// raw: a successful answer is plain text (a PGN file), not JSON; errors are JSON either way
async function request<T>(method: string, path: string, body?: unknown, raw = false): Promise<T> {
  const url = '/api' + path;
  const t0 = performance.now();
  let res: Response;
  try {
    res = await fetch(url, {
      method,
      credentials: 'include',
      headers: body === undefined ? {} : { 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    record({ method, path: url, status: 0, ms: performance.now() - t0, timing: {}, req: forLog(mask(body)), res: 'Network error' });
    throw new ApiError(0, 'network', 'The server could not be reached. Is the backend running?');
  }
  const text = await res.text();
  let data: unknown = null;
  if (raw && res.ok) data = text;
  else {
    try {
      data = text ? JSON.parse(text) : null;
    } catch {
      data = text;
    }
  }
  record({
    method, path: url, status: res.status, ms: performance.now() - t0,
    timing: parseServerTiming(res.headers.get('server-timing')), req: forLog(mask(body)), res: forLog(data),
  });
  if (!res.ok) {
    // An ended session on a signed-in call; the app shows the user as signed out
    if (res.status === 401 && !path.startsWith('/auth/')) window.dispatchEvent(new Event('cm:unauthorized'));
    const err = (data as { error?: { code?: string; message?: string } } | null)?.error;
    throw new ApiError(res.status, err?.code ?? 'error', err?.message ?? `Request failed (${res.status})`);
  }
  return data as T;
}

export function qs(params: Record<string, string | number | boolean | null | undefined>): string {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== '' && v !== null && v !== undefined && v !== false) p.set(k, String(v));
  const s = p.toString();
  return s ? '?' + s : '';
}

const enc = encodeURIComponent;

export const api = {
  me: () => request<{ user: User }>('GET', '/auth/me'),
  login: (username: string, password: string) => request<{ user: User }>('POST', '/auth/login', { username, password }),
  register: (username: string, password: string) => request<{ user: User }>('POST', '/auth/register', { username, password }),
  logout: () => request<null>('POST', '/auth/logout'),

  explorer: (params: Record<string, string>) => request<ExplorerResponse>('GET', '/explorer' + qs(params)),

  games: (query: GameQuery, sort: string, limit: number, cursor?: string | null) =>
    request<Page<GameSummary>>('GET', '/games' + qs({ ...query, sort, limit, cursor })),
  gameCount: (query: GameQuery) => request<{ total: number; capped: boolean }>('GET', '/games/count' + qs(query)),
  game: (id: string) => request<GameDetail>('GET', `/games/${enc(id)}`),
  // Move judgements, accuracy and time per move, computed in MongoDB
  gameAnalysis: (id: string) => request<GameAnalysis>('GET', `/games/${enc(id)}/analysis`),
  // The PGN as imported or submitted, as text
  gamePgn: (id: string) => request<string>('GET', `/games/${enc(id)}/pgn`, undefined, true),
  gamePlaylists: (id: string) => request<string[]>('GET', `/games/${enc(id)}/playlists`),
  editGame: (id: string, body: Record<string, string>) => request<GameSummary>('PATCH', `/games/${enc(id)}`, body),
  deleteGame: (id: string) => request<null>('DELETE', `/games/${enc(id)}`),

  // Endgame types, served from MongoDB: the families with counts, and one page of a family or exact type
  endgames: () => request<EndgameFamilies>('GET', '/endgames'),
  endgameGames: (family: string, type: string | null, limit: number, cursor?: string | null) =>
    request<Page<GameSummary>>('GET', '/endgames/games' + qs({ family, type, limit, cursor })),

  suggest: (q: string) => request<{ players: Array<{ username: string; games: number }> }>('GET', '/search/suggest' + qs({ q })),
  players: (prefix: string, limit = 25) => request<PlayerRow[]>('GET', '/players' + qs({ prefix, limit })),
  player: (username: string) => request<PlayerStats>('GET', `/players/${enc(username)}`),
  leaderboard: (params: LeaderboardParams) => request<Leaderboard>('GET', '/leaderboard' + qs({ ...params })),
  playerGames: (username: string, params: PlayerGamesParams) =>
    request<PlayerGames>('GET', `/players/${enc(username)}/games` + qs({ ...params })),
  playerBreakdown: (username: string, by: BreakdownBy) =>
    request<Breakdown>('GET', `/players/${enc(username)}/breakdown` + qs({ by })),

  playerAnalysis: (username: string) => request<PlayerAnalysis>('GET', `/players/${enc(username)}/analysis`),

  playlists: () => request<Playlist[]>('GET', '/playlists'),
  // 1 to 100 game ids
  playlistsContaining: (gameIds: string[]) => request<Containing>('GET', '/playlists/containing' + qs({ gameIds: gameIds.join(',') })),
  createPlaylist: (name: string, extra: { description?: string; gameId?: string } = {}) =>
    request<PlaylistSaved>('POST', '/playlists', { name, ...(extra.description ? { description: extra.description } : {}), ...(extra.gameId ? { gameId: extra.gameId } : {}) }),
  playlist: (id: string) => request<PlaylistDetail>('GET', `/playlists/${enc(id)}`),
  // A blank description clears it
  updatePlaylist: (id: string, body: { name?: string; description?: string }) => request<PlaylistSaved>('PATCH', `/playlists/${enc(id)}`, body),
  deletePlaylist: (id: string) => request<null>('DELETE', `/playlists/${enc(id)}`),
  saveToPlaylist: (id: string, gameId: string, note?: string) =>
    request<PlaylistItem>('PUT', `/playlists/${enc(id)}/games/${enc(gameId)}`, note === undefined ? {} : { note }),
  removeFromPlaylist: (id: string, gameId: string) => request<null>('DELETE', `/playlists/${enc(id)}/games/${enc(gameId)}`),

  upload: (pgn: string, dryRun: boolean) => request<{ results: UploadResult[] }>('POST', '/uploads', { pgn, dryRun }),
  myUploads: () => request<GameSummary[]>('GET', '/uploads'),
};
