import { useMemo } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Link, useParams } from 'react-router-dom';
import { api, ApiError } from '../../api/client';
import type { PlaylistDetail } from '../../api/types';
import { ErrorBox, Loading } from '../../components/bits';
import { DitherDefs } from '../../components/Charts';
import { PlusIcon } from '../../components/icons';
import { useApp } from '../../context';
import { SignedOut } from './EmptyStates';
import { PlaylistHead } from './PlaylistHead';
import { PlaylistItems } from './PlaylistItems';
import { PlaylistSummary } from './PlaylistSummary';
import { summarise } from './summary';

// One playlist: its summary and its games, each with the user's note
export function PlaylistPage() {
  const { id = '' } = useParams();
  const { user, userLoading } = useApp();
  const q = useQuery({ queryKey: ['playlist', id], queryFn: () => api.playlist(id), enabled: !!user });
  if (userLoading) return <div className="wrap pwide page"><Loading /></div>;
  if (!user) {
    return (
      <div className="wrap pwide page view gp">
        <div className="lbhead"><div><h1>Playlists</h1><p>Your own collections of games, each with a private note per game.</p></div></div>
        <SignedOut />
      </div>
    );
  }
  return (
    <div className="wrap pwide page view gp">
      <DitherDefs />
      <Link className="back" to="/playlists">← All playlists</Link>
      {q.isLoading ? <div className="card"><Loading /></div> : q.error ? (
        q.error instanceof ApiError && q.error.status === 404
          ? <div className="card blank"><h3>Playlist not found</h3>It may have been deleted.<br /><Link className="btn" to="/playlists">All playlists</Link></div>
          : <div className="card"><ErrorBox error={q.error} retry={() => q.refetch()} /></div>
      ) : q.data && <Detail key={q.data.id} p={q.data} />}
    </div>
  );
}

function Detail({ p }: { p: PlaylistDetail }) {
  const s = useMemo(() => summarise(p.items), [p.items]);
  return (
    <>
      <PlaylistHead p={p} notes={s.notes} />
      {p.items.length ? (
        <>
          <PlaylistSummary s={s} />
          <PlaylistItems p={p} notes={s.notes} />
        </>
      ) : (
        <div className="card blank">
          <h3>No games here yet</h3>
          On the Games page, click the bookmark at the end of a row and tick this playlist. Or open any game and choose “Save to playlist”.<br />
          <Link className="btn dark" to="/games"><PlusIcon /> Add games</Link>
        </div>
      )}
    </>
  );
}
