import type { Containing, GameSummary } from '../../api/types';
import { END_LABEL } from '../../components/bits';
import { EndgameChip } from '../../components/EndgameChip';
import { GameCard } from '../../components/GameCard';
import { PlayerName } from '../../components/PlayerName';
import { useApp } from '../../context';
import { ftime } from '../players/format';
import { BookmarkButton } from '../playlists/BookmarkButton';
import type { Sort } from './filters';

export const RESULT_TEXT: Record<string, string> = { '1-0': '1–0', '0-1': '0–1', '1/2-1/2': '½–½', '*': '*' };
const RESULT_COLOUR: Record<string, string> = { '1-0': '#fff', '0-1': '#2a2d33', '1/2-1/2': '#b3b8c0', '*': 'transparent' };

export function ResultMark({ result }: { result: string }) {
  return <span className="res3"><i style={{ background: RESULT_COLOUR[result] }} />{RESULT_TEXT[result] ?? result}</span>;
}

// A player's name beside the colour they had; the winner is bold
export function NameCell({ g, side, link = true }: { g: GameSummary; side: 'white' | 'black'; link?: boolean }) {
  const won = (side === 'white' && g.result === '1-0') || (side === 'black' && g.result === '0-1');
  return (
    <span className={`nmw${won ? ' won' : ''}`}>
      <i className="sw" style={{ background: side === 'white' ? '#fff' : '#2a2d33' }} />
      {link ? <PlayerName className="pn" name={g[side]} uploaded={!!g.uploadedBy} /> : <span>{g[side]}</span>}
    </span>
  );
}

export function OpeningCell({ g }: { g: GameSummary }) {
  return <>{g.eco && <span className="ecochip">{g.eco}</span>}{g.opening ?? 'Unknown opening'}</>;
}

export function TimeCell({ g }: { g: GameSummary }) {
  return <>{g.timeControl ?? '–'} <span className="dim">{g.timeClass ?? ''}</span></>;
}

interface Props {
  items: GameSummary[];
  // Without a sort the headings are plain: the endgame lists have one fixed order
  sort?: Sort;
  onSort?: (s: Sort) => void;
  // Which of the signed-in user's playlists hold each game; undefined while unknown
  saved: Containing | undefined;
}

// One page of games as rows. The three sortable headings are the sorts the API has.
export function GamesTable({ items, sort, onSort, saved }: Props) {
  const { openGame } = useApp();
  const arrow = (on: boolean, up = false) => (on ? <span className="ar">{up ? '▲' : '▼'}</span> : null);
  const byMoves = sort === 'longest' || sort === 'shortest';
  const th = (label: string, on: boolean, next: Sort, title: string, cls = '', width?: number, up = false) => (onSort ? (
    <th className={`${cls} sort${on ? ' on' : ''}`} style={{ width }} title={title} aria-sort={on ? (up ? 'ascending' : 'descending') : undefined} onClick={() => onSort(next)}>
      {label}{arrow(on, up)}
    </th>
  ) : <th className={cls} style={{ width }}>{label}</th>);
  return (
    <div className="gscroll">
      <table className="tbl dense gt">
        <thead>
          <tr>
            {th('Played (UTC)', sort === 'newest', 'newest', 'Newest first', 'playc')}
            <th style={{ width: 134 }}>White</th>
            {th('Rtg', sort === 'rating', 'rating', 'Highest rated first: the higher of the two ratings', 'num', 46)}
            <th style={{ width: 134 }}>Black</th>
            {th('Rtg', sort === 'rating', 'rating', 'Highest rated first: the higher of the two ratings', 'num', 46)}
            <th style={{ width: 64 }}>Result</th>
            <th>Opening</th>
            <th className="s-hide" style={{ width: 96 }}>Time</th>
            {th('Moves', byMoves, sort === 'longest' ? 'shortest' : 'longest', sort === 'longest' ? 'Shortest first' : 'Longest first', 'num', 64, sort === 'shortest')}
            <th className="s-hide endc">Ended by</th>
            <th className="s-hide" style={{ width: 58 }} title="Has engine analysis">Engine</th>
            <th style={{ width: 42 }} aria-label="Save to a playlist" />
          </tr>
        </thead>
        <tbody>
          {items.map((g) => (
            <tr key={g.id} className="click" onClick={() => openGame(g.id)}>
              <td className="dim">{ftime(g.playedAt)}</td>
              <td><NameCell g={g} side="white" /></td>
              <td className="num">{g.whiteRating ?? '–'}</td>
              <td><NameCell g={g} side="black" /></td>
              <td className="num">{g.blackRating ?? '–'}</td>
              <td><ResultMark result={g.result} /></td>
              <td title={g.opening ?? undefined}><OpeningCell g={g} /></td>
              <td className="s-hide"><TimeCell g={g} /></td>
              <td className="num">{g.moveCount ?? '–'}</td>
              <td className="s-hide dim">{END_LABEL[g.endedBy] ?? '–'}<EndgameChip endgame={g.endgame} as="row" /></td>
              <td className="s-hide">{g.hasAnalysis && <i className="andot" title="Engine analysis available" />}</td>
              <td className="sv" onClick={(e) => e.stopPropagation()}><BookmarkButton game={g} saved={saved?.[g.id]?.length ?? 0} /></td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

// The same page as board cards
export function GamesBoards({ items, saved }: { items: GameSummary[]; saved: Containing | undefined }) {
  return (
    <div className="games g4">
      {items.map((g, i) => (
        <div key={g.id} className="gcardw">
          <GameCard g={g} i={i} />
          <BookmarkButton game={g} saved={saved?.[g.id]?.length ?? 0} className="cs" />
        </div>
      ))}
    </div>
  );
}
