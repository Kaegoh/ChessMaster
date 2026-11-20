import { useEffect, useState } from 'react';
import { Link, NavLink, Route, Routes, useLocation } from 'react-router-dom';
import { api, ApiError } from './api/client';
import { ApiLog, useLog } from './components/ApiLog';
import { AuthModal } from './components/AuthModal';
import { ErrorBoundary } from './components/ErrorBoundary';
import { GameViewer } from './components/GameViewer';
import { scrollToId, useApp } from './context';
import { EndgamesPage } from './features/endgames/EndgamesPage';
import { GamesPage } from './features/games/GamesPage';
import { Home } from './features/home/Home';
import { PlayerPage } from './features/players/PlayerPage';
import { PlayersPage } from './features/players/PlayersPage';
import { PlaylistPage } from './features/playlists/PlaylistPage';
import { PlaylistsPage } from './features/playlists/PlaylistsPage';
import { UploadPage } from './features/upload/UploadPage';

export function App() {
  const { user, setUser, openAuth, toast, toastText, toastAction, closeGame, gameId } = useApp();
  const [logOpen, setLogOpen] = useState(false);
  const log = useLog();
  const loc = useLocation();
  useEffect(() => { document.body.classList.toggle('logopen', logOpen); }, [logOpen]);
  useEffect(() => { closeGame(); }, [loc.pathname, closeGame]);
  useEffect(() => { if (loc.pathname !== '/') window.scrollTo(0, 0); }, [loc.pathname]);

  const signOut = async () => {
    try {
      await api.logout();
    } catch (e) {
      // A session that already ended counts as signed out
      if (!(e instanceof ApiError && e.status === 401)) {
        toast(e instanceof Error ? `Not signed out: ${e.message}` : 'Not signed out');
        return;
      }
    }
    setUser(null);
    toast('Signed out');
  };
  const homeAct = loc.pathname === '/' ? 'act' : '';
  return (
    <>
      <nav className="wrap">
        <Link className="brand" to="/"><span className="tile"><i className="p-bN" /></span>ChessMaster</Link>
        <Link to="/#explorer" className={homeAct} onClick={() => scrollToId('explorer')}>Explorer</Link>
        <NavLink to="/games" className={({ isActive }) => (isActive ? 'act' : '')}>Games</NavLink>
        <NavLink to="/players" className={({ isActive }) => (isActive ? 'act' : '')}>Players</NavLink>
        <NavLink to="/playlists" className={({ isActive }) => (isActive ? 'act' : '')}>Playlists</NavLink>
        <span className="sp" />
        <NavLink to="/upload" className={({ isActive }) => (isActive ? 'act' : '')}>Upload PGN</NavLink>
        <button className={`btn sm${logOpen ? ' on' : ''}`} id="logBtn" title="Show every API call the page makes" onClick={() => setLogOpen(!logOpen)}>
          API log <span className="cnt">{log.length}</span>
        </button>
        <span>
          {user ? (
            <span className="userchip"><b>{user.username}</b><button className="btn sm" onClick={signOut}>Sign out</button></span>
          ) : (
            <button className="btn" onClick={() => openAuth()}>Sign in</button>
          )}
        </span>
      </nav>
      <ErrorBoundary resetKey={loc.pathname}>
      <Routes>
        <Route path="/" element={<Home />} />
        <Route path="/games" element={<GamesPage />} />
        <Route path="/games/endgames" element={<EndgamesPage />} />
        <Route path="/players" element={<PlayersPage />} />
        <Route path="/players/:username" element={<PlayerPage />} />
        <Route path="/playlists" element={<PlaylistsPage />} />
        <Route path="/playlists/:id" element={<PlaylistPage />} />
        <Route path="/upload" element={<UploadPage />} />
        <Route path="*" element={<div className="wrap page"><div className="card blank"><h3>Page not found</h3><Link className="btn" to="/">Go home</Link></div></div>} />
      </Routes>
      </ErrorBoundary>
      <ErrorBoundary resetKey={`${loc.pathname} ${gameId ?? ''}`} onError={closeGame}><GameViewer /></ErrorBoundary>
      <AuthModal />
      <ApiLog open={logOpen} onClose={() => setLogOpen(false)} />
      <div className={`toast${toastText ? ' on' : ''}${toastAction ? ' act' : ''}`} role="status">
        <span>{toastText}</span>
        {toastAction && <button onClick={() => { toast(''); toastAction.run(); }}>{toastAction.label}</button>}
      </div>
    </>
  );
}

// Shown by Upload when signed out
export function SignInWall({ title, text }: { title: string; text: string }) {
  const { openAuth } = useApp();
  return (
    <div className="card blank">
      <h3>{title}</h3>{text}<br />
      <button className="btn dark" onClick={() => openAuth()}>Sign in or create an account</button>
    </div>
  );
}
