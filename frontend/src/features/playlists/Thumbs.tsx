import type { GameSummary } from '../../api/types';
import { GameThumb } from '../../components/Board';
import { mateColor } from '../../components/bits';
import { useApp } from '../../context';

// A small final position that opens its game in the viewer, without also triggering the row it sits in
export function MiniBoard({ g }: { g: GameSummary }) {
  const { openGame } = useApp();
  return (
    <button className="mini" title={`Open ${g.white} – ${g.black}`} aria-label={`Open the game ${g.white} against ${g.black}`}
      onClick={(e) => { e.stopPropagation(); openGame(g.id); }}>
      <GameThumb fen={g.finalFen} lastMove={g.lastMove} mateColor={mateColor(g)} />
    </button>
  );
}

// Up to three latest games, with empty slots for the rest
export function PreviewThumbs({ games }: { games: GameSummary[] }) {
  return (
    <div className="pl-thumbs">
      {[0, 1, 2].map((i) => (games[i] ? <MiniBoard key={games[i].id} g={games[i]} /> : <div key={i} className="te" />))}
    </div>
  );
}
