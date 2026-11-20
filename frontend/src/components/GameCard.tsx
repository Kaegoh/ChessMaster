import type { GameSummary } from '../api/types';
import { useApp } from '../context';
import { GameThumb } from './Board';
import { cap, END_LABEL, mateColor } from './bits';
import { EndgameChip } from './EndgameChip';

export function PlayerLines({ g }: { g: GameSummary }) {
  return (
    <>
      <div className={`pl ${g.result === '1-0' ? 'won' : ''}`}>
        <span className="who"><i className="sw" style={{ background: '#fff' }} /><span>{g.white}</span></span>
        <span className="elo tnum">{g.whiteRating ?? '–'}</span>
      </div>
      <div className={`pl ${g.result === '0-1' ? 'won' : ''}`}>
        <span className="who"><i className="sw" style={{ background: '#2a2d33' }} /><span>{g.black}</span></span>
        <span className="elo tnum">{g.blackRating ?? '–'}</span>
      </div>
    </>
  );
}

export function OpeningLine({ g, auto = false }: { g: GameSummary; auto?: boolean }) {
  return (
    <div className="gop" style={auto ? { height: 'auto' } : undefined}>
      {g.eco && <b>{g.eco}</b>}{g.eco && ' · '}{g.opening ?? 'Unknown opening'}
    </div>
  );
}

export function GamePills({ g, short = false }: { g: GameSummary; short?: boolean }) {
  return (
    <div className="pills">
      <span className="pill res">{g.result}</span>
      <span className="pill">{END_LABEL[g.endedBy]}</span>
      {g.moveCount != null && <span className="pill">{g.moveCount} moves</span>}
      <EndgameChip endgame={g.endgame} />
      {!short && (g.timeClass || g.timeControl) && (
        <span className="pill">{[g.timeClass && cap(g.timeClass), g.timeControl].filter(Boolean).join(' ')}</span>
      )}
      {!short && g.uploadedBy && <span className="pill" style={{ background: 'var(--accent-soft)', color: '#1d4fc4' }}>Uploaded</span>}
    </div>
  );
}

export function GameCard({ g, i = 0 }: { g: GameSummary; i?: number }) {
  const { openGame } = useApp();
  return (
    <button className="card click gcard" onClick={() => openGame(g.id)}
      style={{ animation: 'rowin .45s var(--ease) both', animationDelay: `${(i % 8) * 45}ms` }}>
      <div className="thumb"><GameThumb fen={g.finalFen} lastMove={g.lastMove} mateColor={mateColor(g)} /></div>
      <div className="body">
        <PlayerLines g={g} />
        <OpeningLine g={g} />
        <GamePills g={g} />
      </div>
    </button>
  );
}
