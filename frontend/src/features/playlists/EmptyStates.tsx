import { useQuery } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { api } from '../../api/client';
import type { GameQuery, GameSummary } from '../../api/types';
import { GameThumb } from '../../components/Board';
import { mateColor, nf } from '../../components/bits';
import { BookmarkIcon, PlusIcon } from '../../components/icons';
import { useApp } from '../../context';
import { apiQuery, gamesPath, type Sort } from '../games/filters';
import { useExplorer } from '../home/Explorer';

// Three searches worth starting a playlist from; the first one also supplies the boards in the picture
const IDEAS: Array<{ title: string; query: GameQuery; sort: Sort; tail: string }> = [
  { title: 'Bullet games that ended in checkmate', query: { timeClass: 'bullet', endedBy: 'checkmate' }, sort: 'rating', tail: ' · highest rated first' },
  { title: 'Checkmate in 12 moves or fewer', query: { endedBy: 'checkmate', movesMax: '12' }, sort: 'rating', tail: '' },
  { title: 'Najdorf Sicilians by 2400+ players', query: { opening: 'Najdorf', ratingMin: '2400' }, sort: 'rating', tail: '' },
];

function useIdea(i: number) {
  const { query, sort } = IDEAS[i];
  return useQuery({ queryKey: ['games', apiQuery(query), sort, 3, null], queryFn: () => api.games(apiQuery(query), sort, 3), staleTime: 10 * 60_000, retry: false });
}

// Three overlapping boards: real final positions from the database
function Fan({ games, tag }: { games: GameSummary[]; tag?: boolean }) {
  const { openGame } = useApp();
  return (
    <div className="fan">
      {games.slice(0, 3).map((g) => (
        <div key={g.id} className="fb" title={`${g.white} – ${g.black}`}><GameThumb fen={g.finalFen} lastMove={g.lastMove} mateColor={mateColor(g)} onClick={() => openGame(g.id)} /></div>
      ))}
      {tag && games.length > 0 && <div className="tag"><BookmarkIcon on /> Saved to <b>your playlist</b></div>}
    </div>
  );
}

// Signed in, no playlists yet
export function NoPlaylists({ onNew }: { onNew: () => void }) {
  const ideas = [useIdea(0), useIdea(1), useIdea(2)];
  const all = useExplorer({});
  return (
    <>
      <div className="card bigempty">
        <div>
          <h2>Collect the games worth a second look.</h2>
          <p className="lead">A playlist is your own list of games from the database, with a private note on each one. You have none yet.</p>
          <div className="stepsl">
            <div><i>1</i><span><b>Find a game</b>Browse or filter the {all.data ? nf(all.data.scopeGames) + ' ' : ''}games on the Games page.</span></div>
            <div><i>2</i><span><b>Save it</b>Click the bookmark at the end of a row, or “Save to playlist” in the game viewer. You can name a new playlist right there.</span></div>
            <div><i>3</i><span><b>Add your note</b>Open the playlist and write what to remember about each game.</span></div>
          </div>
          <div className="cta">
            <Link className="btn dark" to="/games">Browse games →</Link>
            <button className="btn" onClick={onNew}><PlusIcon /> New playlist</button>
          </div>
        </div>
        <Fan games={ideas[0].data?.items ?? []} tag />
      </div>
      <div className="card ideas">
        <h3>Starting points</h3>
        <div className="rowx">
          {IDEAS.map((idea, i) => {
            const total = ideas[i].data?.total;
            return (
              <Link key={idea.title} className="idea" to={gamesPath(idea.query, idea.sort)}>
                <b>{idea.title}</b>
                <span>{total != null ? `${nf(total)} ${total === 1 ? 'game' : 'games'}${idea.tail}` : 'Open on the Games page'} →</span>
              </Link>
            );
          })}
        </div>
      </div>
    </>
  );
}

// Playlists belong to an account
export function SignedOut() {
  const { openAuth } = useApp();
  const idea = useIdea(0);
  return (
    <div className="card bigempty">
      <div>
        <h2>Sign in to keep your own lists of games.</h2>
        <p className="lead">Playlists belong to an account, so they are there the next time you come back. Everything else, including the Games page and the explorer, works without one.</p>
        <div className="stepsl">
          <div><i>1</i><span><b>Save any game</b>from a table row or the game viewer.</span></div>
          <div><i>2</i><span><b>Write a note on each</b>Only you can see your playlists and notes.</span></div>
        </div>
        <div className="cta">
          <button className="btn dark" onClick={() => openAuth()}>Sign in or create an account</button>
          <Link className="btn" to="/games">Browse games first →</Link>
        </div>
      </div>
      <Fan games={idea.data?.items ?? []} />
    </div>
  );
}
