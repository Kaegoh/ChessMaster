// API contract (docs/design.md section 6), with the nullable fields the backend actually returns

export type Result = '1-0' | '0-1' | '1/2-1/2' | '*';
export type TimeClass = 'bullet' | 'blitz' | 'rapid' | 'classical';
export type EndedBy = 'checkmate' | 'resignation' | 'time' | 'draw' | 'other';

export interface GameSummary {
  id: string;
  white: string;
  black: string;
  whiteRating: number | null;
  blackRating: number | null;
  result: Result;
  eco: string | null;
  opening: string | null;
  timeControl: string | null;
  timeClass: TimeClass | null;
  playedAt: string | null;
  termination: string | null;
  endedBy: EndedBy;
  moveCount: number | null;
  finalFen: string | null;
  lastMove: string | null;
  // The material left in the final position; null when the game did not end in an endgame or is not labelled yet
  endgame: EndgameLabel | null;
  hasAnalysis: boolean;
  uploadedBy: string | null;
  isMine: boolean;
}

export interface EndgameLabel {
  // One of fifteen names, such as "Rook endgame"
  family: string;
  // Both sides' material, stronger side first: "KRPP v KRP"
  type: string;
}

export interface EndgameFamily {
  family: string;
  games: number;
  // How many exact types the family has; `types` holds the most common ones
  typeCount: number;
  types: Array<{ type: string; games: number }>;
}

// GET /api/endgames
export interface EndgameFamilies {
  // Games that ended in an endgame
  total: number;
  // Games whose stored moves have not been labelled yet (0 once the database backfill has run)
  unlabelled: number;
  families: EndgameFamily[];
}

// Engine score after a move, from White's side: centipawns, or moves to a forced mate (negative: Black mates)
export type Evaluation = { cp: number } | { mate: number };

export interface GameDetail extends GameSummary {
  moves: string[];
  initialFen: string | null;
  // One entry per move, null where the source had no score; null for a game without analysis
  evaluations: Array<Evaluation | null> | null;
}

export interface Tally {
  games: number;
  white: number;
  draws: number;
  black: number;
}

export interface Page<T> {
  items: T[];
  total: number | null;
  nextCursor: string | null;
}

export interface User {
  id: number;
  username: string;
  role: 'user' | 'superuser';
}

// What a move costs on average in the engine-analysed games that played it (all of them, whatever the filters)
export interface MoveQuality {
  games: number;
  avgLoss: number; // win-chance points, 0 to 100
  avgCpLoss: number;
  inaccuracies: number;
  mistakes: number;
  blunders: number;
}

export interface ExplorerResponse {
  scopeGames: number;
  position: Tally;
  opening: { eco: string; name: string } | null;
  moves: Array<Tally & { san: string; uci: string; quality: MoveQuality | null }>;
  topGames: GameSummary[];
}

export interface PlayerRow {
  username: string;
  games: number;
  won: number;
  drew: number;
  lost: number;
  avgRating: number | null;
}

export interface Rec {
  games: number;
  won: number;
  drew: number;
  lost: number;
}

export interface PlayerStats extends Rec {
  username: string;
  firstPlayed: string | null;
  lastPlayed: string | null;
  peakRating: number | null;
  latestRating: number | null;
  byTimeClass: Array<{ timeClass: string; games: number }>;
  byColour: { white: Rec; black: Rec };
  ratingHistory: HistoryPoint[];
  openings: Array<Rec & { opening: string; colour: 'white' | 'black' }>;
  recentGames: GameSummary[];
  // Lichess title at their latest game ('GM', 'BOT', ...)
  title: string | null;
  // Position by number of games among all players, 1 = most active
  rank: number;
  summary: PlayerSummary;
}

export type Outcome = 'won' | 'drew' | 'lost';

// One rated, finished game: the player's rating going into it
export interface HistoryPoint {
  timeClass: string;
  playedAt: string;
  rating: number;
  opponent: string;
  gameId: string;
  outcome: Outcome;
  opponentRating: number | null;
  ratingDiff: number | null;
}

export interface Endings {
  checkmate: number;
  resignation: number;
  time: number;
  other: number;
}

export interface PlayerSummary {
  avgOpponent: number | null;
  vsHigher: { games: number; won: number };
  longestWinStreak: { games: number; from: string; to: string } | null;
  avgMoves: { all: number | null; won: number | null; lost: number | null };
  bestWin: { opponent: string; rating: number; timeClass: string | null; gameId: string; playedAt: string | null } | null;
  busiestDay: { day: string; games: number } | null;
  activeDays: number;
  endings: { won: Endings; lost: Endings };
}

// GET /leaderboard
export type LeaderboardSort = 'games' | 'rating' | 'score' | 'change' | 'peak' | 'avgRating' | 'lastPlayed' | 'username';

export interface LeaderboardParams {
  sort?: LeaderboardSort;
  order?: 'asc' | 'desc';
  timeClass?: string;
  period?: 'all' | '14' | '7';
  minGames?: number;
  prefix?: string;
  limit?: number;
  offset?: number;
}

export interface LeaderboardRow {
  rank: number;
  username: string;
  title: string | null;
  games: number;
  won: number;
  drew: number;
  lost: number;
  // Percent with one decimal
  score: number | null;
  avgRating: number | null;
  // The time class the three rating columns refer to
  ratingClass: string | null;
  rating: number | null;
  peak: number | null;
  change: number | null;
  mix: Array<{ timeClass: string; games: number }>;
  favouriteOpening: string | null;
  lastPlayed: string | null;
  trend: number[];
}

export interface Leaderboard {
  total: number;
  // Both null when no games fall in the period
  period: { from: string | null; to: string | null };
  items: LeaderboardRow[];
}

// GET /players/{username}/games
export interface PlayerGamesParams {
  outcome?: Outcome;
  colour?: 'white' | 'black';
  timeClass?: string;
  limit?: number;
  offset?: number;
}

export interface PlayerGameRow {
  id: string;
  playedAt: string | null;
  colour: 'white' | 'black';
  opponent: string;
  opponentRating: number | null;
  rating: number | null;
  ratingDiff: number | null;
  outcome: Outcome | null;
  result: Result;
  eco: string | null;
  opening: string | null;
  timeControl: string | null;
  timeClass: string | null;
  moves: number | null;
  endedBy: EndedBy;
  hasAnalysis: boolean;
}

export interface PlayerGames {
  total: number;
  // Over every row matching the filters, not just this page
  summary: Rec & {
    score: number | null;
    avgOpponent: number | null;
    avgMoves: number | null;
    checkmatesGiven: number;
    checkmatesTaken: number;
    upsets: number;
  };
  items: PlayerGameRow[];
}

// GET /players/{username}/breakdown?by=
export type BreakdownBy = 'opening' | 'opponent' | 'timeControl' | 'day';

export interface BreakdownRow extends Rec {
  key: string;
  score: number | null;
  avgOpponent: number | null;
  avgMoves: number | null;
  ratingChange: number | null;
  lastPlayed: string | null;
  asWhite: number | null;
  asBlack: number | null;
  opponentRating: number | null;
  timeClass: string | null;
  latestRating: number | null;
  peak: number | null;
  lossesOnTime: number | null;
  timeClasses: string[] | null;
}

export interface Breakdown {
  by: string;
  items: BreakdownRow[];
}

// What creating or editing a playlist returns: the playlist itself, without its counts and preview
export type PlaylistSaved = Pick<Playlist, 'id' | 'name' | 'description' | 'createdAt' | 'updatedAt'>;

export interface Playlist {
  id: string;
  name: string;
  // Empty string when none
  description: string;
  createdAt: string;
  // Moves on a rename, a new description, and when a game is added, removed or its note changed
  updatedAt: string;
  gameCount: number;
  noteCount: number;
  results: { white: number; draws: number; black: number };
  // The three most saved opening families
  openings: Array<{ name: string; games: number }>;
  preview: GameSummary[];
}

export interface PlaylistItem {
  game: GameSummary;
  note: string;
  addedAt: string;
}

export interface PlaylistDetail {
  id: string;
  name: string;
  description: string;
  createdAt: string;
  updatedAt: string;
  items: PlaylistItem[];
}

// GET /playlists/containing: for each game id asked about, the user's playlists that hold it
export type Containing = Record<string, string[]>;

export type UploadStatus = 'added' | 'ok' | 'duplicate' | 'invalid';
export interface UploadResult {
  index: number;
  status: UploadStatus;
  message?: string;
  game?: GameSummary;
}

// Search filters as sent to GET /games (section 6.4)
export type GameQuery = Record<string, string>;

// GET /games/{id}/analysis: computed by a MongoDB aggregation from the engine scores and the clocks
export type Judgement = 'inaccuracy' | 'mistake' | 'blunder';

export interface PlyAnalysis {
  ply: number;
  colour: 'white' | 'black';
  // The mover's win chance fell by 5, 10 or 15 points or more; null when smaller or not judged
  judgement: Judgement | null;
  // Win-chance points the move cost its mover, never negative; null when this ply or the one before has no score
  winLoss: number | null;
  // Seconds spent on the move; null without clocks
  seconds: number | null;
}

export interface SideQuality {
  // Mean accuracy of the judged moves, 0 to 100
  accuracy: number;
  // Average centipawn loss
  acpl: number;
  inaccuracies: number;
  mistakes: number;
  blunders: number;
  judgedMoves: number;
}

export interface SideClock {
  avgMoveSeconds: number;
  longestThink: { ply: number; san: string; seconds: number };
  // Moves made with under 10% of the base time on the clock
  timeTroubleMoves: number;
  timedMoves: number;
}

export interface SideAnalysis {
  // Null without engine scores
  quality: SideQuality | null;
  // Null without clocks or a base+increment time control
  clock: SideClock | null;
}

// One of the game's biggest win-chance swings
export interface CriticalMoment {
  ply: number;
  san: string;
  colour: 'white' | 'black';
  judgement: Judgement;
  // Win-chance points the mover lost, at least 5
  winLoss: number;
  // Engine score before and after the move, from White's side
  before: Evaluation;
  after: Evaluation;
}

export interface GameAnalysis {
  gameId: string;
  hasEvaluations: boolean;
  hasClocks: boolean;
  timeControl: { baseSeconds: number; incrementSeconds: number } | null;
  white: SideAnalysis;
  black: SideAnalysis;
  // Up to 3, largest loss first, the earlier move first on a tie; empty without engine scores
  criticalMoments: CriticalMoment[];
  // One entry per move, index ply - 1
  plies: PlyAnalysis[];
}

// GET /players/{username}/analysis
export interface QualityGroup {
  games: number;
  // Judged moves of the player
  moves: number;
  // Means over games, each game counting once; null without games
  accuracy: number | null;
  acpl: number | null;
  // Per game
  inaccuracies: number | null;
  mistakes: number | null;
  blunders: number | null;
}

export interface AnalysedGame {
  gameId: string;
  playedAt: string | null;
  colour: 'white' | 'black';
  timeClass: string | null;
  result: Result;
  outcome: Outcome | null;
  opponent: string;
  opponentRating: number | null;
  accuracy: number;
  acpl: number;
  moves: number;
  inaccuracies: number;
  mistakes: number;
  blunders: number;
}

export interface PlayerAnalysis {
  username: string;
  totalGames: number;
  // Games with engine analysis; the figures cover the newest gamesLimit of them
  analysedGames: number;
  gamesLimit: number;
  limited: boolean;
  overall: QualityGroup;
  byColour: { white: QualityGroup; black: QualityGroup };
  byTimeClass: Array<QualityGroup & { timeClass: string | null }>;
  // Moves by win chance lost: best [0,2), good [2,5), inaccuracy [5,10), mistake [10,15), blunder 15+
  quality: Array<{ label: 'best' | 'good' | Judgement; from: number; moves: number }>;
  // opening: plies 1 to 20, middlegame: 21 to 60, endgame: 61 onward
  byPhase: Array<{ phase: 'opening' | 'middlegame' | 'endgame'; moves: number; accuracy: number | null; acpl: number | null; blunders: number }>;
  // By accuracy, among games with at least 10 judged moves
  best: AnalysedGame | null;
  worst: AnalysedGame | null;
  // Oldest first
  series: AnalysedGame[];
}
