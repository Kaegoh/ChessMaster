import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { api } from '../../api/client';
import { ErrorBox, Loading, nf } from '../../components/bits';
import { PlusIcon, SearchIcon } from '../../components/icons';
import { useApp } from '../../context';
import { NoPlaylists, SignedOut } from './EmptyStates';
import { NewPlaylistDialog } from './NewPlaylistDialog';
import { PlaylistTable } from './PlaylistTable';
import { filterPlaylists, LIST_SORTS, sortPlaylists, type ListSort } from './summary';

// The signed-in user's playlists
export function PlaylistsPage() {
  const { user, userLoading } = useApp();
  const q = useQuery({ queryKey: ['playlists'], queryFn: api.playlists, enabled: !!user });
  const [text, setText] = useState('');
  const [sort, setSort] = useState<ListSort>('updated');
  const [dialog, setDialog] = useState(false);
  if (userLoading) return <div className="wrap pwide page"><Loading /></div>;
  if (!user) {
    return (
      <div className="wrap pwide page view gp">
        <div className="lbhead"><div><h1>Playlists</h1><p>Your own collections of games, each with a private note per game.</p></div></div>
        <SignedOut />
      </div>
    );
  }
  const lists = q.data ?? [];
  const shown = sortPlaylists(filterPlaylists(lists, text), sort);
  const games = lists.reduce((a, l) => a + l.gameCount, 0);
  const notes = lists.reduce((a, l) => a + l.noteCount, 0);
  return (
    <div className="wrap pwide page view gp">
      <div className="lbhead">
        <div>
          <h1>Playlists</h1>
          <p>Your own collections of games, each with a private note per game. Save a game from any table row or from the game viewer.</p>
        </div>
        <div className="headside">
          {lists.length > 0 && (
            <div className="facts">
              <div><b>{nf(lists.length)}</b><span>{lists.length === 1 ? 'playlist' : 'playlists'}</span></div>
              <div><b>{nf(games)}</b><span>{games === 1 ? 'game saved' : 'games saved'}</span></div>
              <div><b>{nf(notes)}</b><span>{notes === 1 ? 'note written' : 'notes written'}</span></div>
            </div>
          )}
          <div className="headacts">
            <Link className="btn" to="/games">Browse games</Link>
            <button className="btn dark" onClick={() => setDialog(true)}><PlusIcon /> New playlist</button>
          </div>
        </div>
      </div>
      {q.isLoading ? <div className="card"><Loading /></div> : q.error ? <div className="card"><ErrorBox error={q.error} retry={() => q.refetch()} /></div>
        : !lists.length ? <NoPlaylists onNew={() => setDialog(true)} /> : (
          <div className="card tcard">
            <div className="pltools">
              <label className="sfield"><SearchIcon size={14} /><input placeholder="Search playlists" aria-label="Search playlists" autoComplete="off" value={text} onChange={(e) => setText(e.target.value)} /></label>
              <label className="lab">Sort
                <select className="in" value={sort} onChange={(e) => setSort(e.target.value as ListSort)}>
                  {LIST_SORTS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
                </select>
              </label>
              <span className="sp" />
              <span className="dim small">{shown.length === lists.length ? `${nf(lists.length)} ${lists.length === 1 ? 'playlist' : 'playlists'}` : `${nf(shown.length)} of ${nf(lists.length)} playlists`}</span>
            </div>
            {shown.length ? <PlaylistTable lists={shown} sort={sort} onSort={setSort} />
              : <div className="empty">No playlist matches “{text.trim()}”. <button className="lnk" onClick={() => setText('')}>Clear the search</button></div>}
            <div className="tfoot">
              <span>Click a playlist to open it. Deleting a playlist never deletes its games.</span>
              <span className="legend">
                <span><i className="rw" />White wins</span><span><i className="rd" />Draw</span><span><i className="rb" />Black wins</span>
              </span>
            </div>
          </div>
        )}
      {dialog && <NewPlaylistDialog onClose={() => setDialog(false)} />}
    </div>
  );
}
