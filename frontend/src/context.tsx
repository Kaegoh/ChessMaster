import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useNavigate } from 'react-router-dom';
import { api, ApiError } from './api/client';
import type { GameQuery, User } from './api/types';
import { loadOpenings, type Openings } from './chess/openings';
import { gamesPath } from './features/games/filters';

interface AppState {
  user: User | null;
  userLoading: boolean;
  setUser: (u: User | null) => void;
  auth: { why: string | null } | null;
  openAuth: (why?: string, after?: () => void) => void;
  closeAuth: (signedIn: boolean) => void;
  needUser: (why: string, fn: () => void) => void;
  gameId: string | null;
  openGame: (id: string) => void;
  closeGame: () => void;
  // An action adds a button to the toast (Undo) and keeps it up longer
  toast: (text: string, action?: ToastAction) => void;
  toastText: string | null;
  toastAction: ToastAction | null;
  explore: (path: string[]) => void;
  runSearch: (query: GameQuery) => void;
  openings: Openings | null;
}

export interface ToastAction {
  label: string;
  run: () => void;
}

const Ctx = createContext<AppState | null>(null);

export function useApp(): AppState {
  const v = useContext(Ctx);
  if (!v) throw new Error('useApp outside AppProvider');
  return v;
}

let stopFollowing: (() => void) | null = null;

export function scrollToId(id: string) {
  stopFollowing?.();
  const go = () => document.getElementById(id)?.scrollIntoView({ block: 'start' });
  // After navigation renders the home page
  const first = setTimeout(go, 30);
  // The sections above keep loading and growing after that, which pushes the target down the page:
  // follow it until the layout settles or the user takes over
  const ro = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(go) : null;
  const events = ['wheel', 'touchstart', 'keydown', 'mousedown'];
  const stop = () => {
    clearTimeout(first);
    clearTimeout(listen);
    clearTimeout(end);
    ro?.disconnect();
    events.forEach((e) => window.removeEventListener(e, stop));
    if (stopFollowing === stop) stopFollowing = null;
  };
  // Not in this tick: the key press that asked for the scroll is still being dispatched
  const listen = setTimeout(() => {
    ro?.observe(document.body);
    events.forEach((e) => window.addEventListener(e, stop, { passive: true }));
  }, 0);
  const end = setTimeout(stop, 2500);
  stopFollowing = stop;
}

export function AppProvider({ children }: { children: ReactNode }) {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const me = useQuery({
    queryKey: ['me'],
    queryFn: async () => {
      try {
        return (await api.me()).user;
      } catch (e) {
        if (e instanceof ApiError && e.status === 401) return null;
        throw e;
      }
    },
    staleTime: Infinity,
    retry: false,
  });
  const openingsQ = useQuery({ queryKey: ['openings'], queryFn: loadOpenings, staleTime: Infinity });

  const [auth, setAuth] = useState<{ why: string | null } | null>(null);
  const after = useRef<(() => void) | null>(null);
  const [gameId, setGameId] = useState<string | null>(null);
  const [toastText, setToastText] = useState<string | null>(null);
  const [toastAction, setToastAction] = useState<ToastAction | null>(null);
  const toastTimer = useRef<ReturnType<typeof setTimeout>>();

  const setUser = useCallback((u: User | null) => {
    qc.setQueryData(['me'], u);
    // The previous user's private data must not show to the next one
    if (!u) for (const k of ['playlists', 'playlist', 'uploads', 'gamePlaylists', 'containing']) qc.removeQueries({ queryKey: [k] });
    // Signed-in state changes isMine and playlists everywhere
    qc.invalidateQueries({ predicate: (q) => q.queryKey[0] !== 'me' && q.queryKey[0] !== 'openings' });
  }, [qc]);

  const openAuth = useCallback((why?: string, fn?: () => void) => {
    after.current = fn ?? null;
    setAuth({ why: why ?? null });
  }, []);
  const closeAuth = useCallback((signedIn: boolean) => {
    setAuth(null);
    const fn = after.current;
    after.current = null;
    if (signedIn && fn) fn();
  }, []);
  const user = me.data ?? null;
  const needUser = useCallback((why: string, fn: () => void) => {
    if (user) fn();
    else openAuth(why, fn);
  }, [user, openAuth]);

  const toast = useCallback((text: string, action?: ToastAction) => {
    setToastText(text);
    setToastAction(action ?? null);
    clearTimeout(toastTimer.current);
    toastTimer.current = setTimeout(() => setToastText(null), action ? 7000 : 2200);
  }, []);

  // A signed-in call answered 401: the session ended on the server
  useEffect(() => {
    const onEnded = () => {
      if (qc.getQueryData(['me'])) {
        setUser(null);
        toast('Your session ended. Sign in again.');
      }
    };
    window.addEventListener('cm:unauthorized', onEnded);
    return () => window.removeEventListener('cm:unauthorized', onEnded);
  }, [qc, setUser, toast]);

  // Stable so effects keyed on it (close on route change) run only when intended
  const closeGame = useCallback(() => setGameId(null), []);

  const explore = useCallback((path: string[]) => {
    setGameId(null);
    navigate(path.length ? `/?line=${encodeURIComponent(path.join(' '))}` : '/');
    scrollToId('explorer');
  }, [navigate]);

  // A game search opens on the Games page, with the filters in its address
  const runSearch = useCallback((query: GameQuery) => {
    setGameId(null);
    navigate(gamesPath(query));
  }, [navigate]);

  const value = useMemo<AppState>(() => ({
    user, userLoading: me.isLoading, setUser, auth, openAuth, closeAuth, needUser,
    gameId, openGame: setGameId, closeGame, toast, toastText, toastAction, explore, runSearch,
    openings: openingsQ.data ?? null,
  }), [user, me.isLoading, setUser, auth, openAuth, closeAuth, needUser, gameId, closeGame, toast, toastText, toastAction, explore, runSearch, openingsQ.data]);

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}
