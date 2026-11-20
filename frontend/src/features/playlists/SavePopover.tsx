import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { api } from '../../api/client';
import type { GameSummary, Playlist, PlaylistSaved } from '../../api/types';
import { ErrorBox } from '../../components/bits';
import { PlusIcon } from '../../components/icons';
import { useApp } from '../../context';
import { RESULT_TEXT } from '../games/GamesTable';
import { place, type Placement } from './place';

interface Props {
  game: Pick<GameSummary, 'id' | 'white' | 'black' | 'result' | 'opening'>;
  anchor: HTMLElement;
  onClose: () => void;
}

// Save a game to playlists: a checklist where a tick saves at once, a new playlist made with the game in
// it, and a confirmation that takes a note. Opened from a bookmark in the Games page and from the viewer.
export function SavePopover({ game, anchor, onClose }: Props) {
  const { toast } = useApp();
  const qc = useQueryClient();
  const lists = useQuery({ queryKey: ['playlists'], queryFn: api.playlists });
  const mine = useQuery({ queryKey: ['gamePlaylists', game.id], queryFn: () => api.gamePlaylists(game.id) });
  const [busy, setBusy] = useState<string[]>([]);
  const [naming, setNaming] = useState(false);
  const [name, setName] = useState('');
  const [err, setErr] = useState('');
  const [made, setMade] = useState<PlaylistSaved | null>(null);
  const [note, setNote] = useState('');
  const savedNote = useRef('');
  const [noteState, setNoteState] = useState('');

  const refresh = () => {
    for (const k of ['playlists', 'playlist', 'containing']) qc.invalidateQueries({ queryKey: [k] });
    qc.invalidateQueries({ queryKey: ['gamePlaylists', game.id] });
  };
  // The tick moves at once; the lists follow from the server
  const mark = (id: string, on: boolean) =>
    qc.setQueryData<string[]>(['gamePlaylists', game.id], (d = []) => (on ? [...d.filter((x) => x !== id), id] : d.filter((x) => x !== id)));

  const add = async (l: Pick<Playlist, 'id' | 'name'>, noteText?: string) => {
    await api.saveToPlaylist(l.id, game.id, noteText);
    mark(l.id, true);
    refresh();
  };
  const remove = async (l: Pick<Playlist, 'id' | 'name'>) => {
    await api.removeFromPlaylist(l.id, game.id);
    mark(l.id, false);
    refresh();
  };
  const toggle = async (l: Playlist, has: boolean) => {
    if (busy.includes(l.id)) return;
    setBusy((b) => [...b, l.id]);
    try {
      if (has) {
        // The note goes with the entry, so it is read first and Undo can put it back
        const old = l.noteCount > 0 ? (await api.playlist(l.id)).items.find((x) => x.game.id === game.id)?.note : undefined;
        await remove(l);
        toast(`Removed from ${l.name}`, { label: 'Undo', run: () => { add(l, old || undefined).then(() => toast(`Back in ${l.name}`), (e: Error) => toast(e.message)); } });
      } else {
        await add(l);
        toast(`Saved to ${l.name}`, { label: 'Undo', run: () => { remove(l).then(() => toast(`Removed from ${l.name}`), (e: Error) => toast(e.message)); } });
      }
    } catch (e) {
      toast(e instanceof Error ? e.message : 'Not saved');
    } finally {
      setBusy((b) => b.filter((x) => x !== l.id));
    }
  };
  const create = useMutation({
    mutationFn: (n: string) => api.createPlaylist(n, { gameId: game.id }),
    onSuccess: (p) => { setMade(p); setNaming(false); setName(''); setErr(''); mark(p.id, true); refresh(); },
    onError: (e: Error) => setErr(e.message),
  });
  const undoCreate = useMutation({
    mutationFn: (p: PlaylistSaved) => api.deletePlaylist(p.id),
    onSuccess: (_, p) => { setMade(null); setNote(''); savedNote.current = ''; mark(p.id, false); refresh(); toast(`${p.name} removed`); },
    onError: (e: Error) => toast(e.message),
  });
  const saveNote = async () => {
    const text = note.trim();
    if (!made || text === savedNote.current) return;
    setNoteState('Saving…');
    try {
      await api.saveToPlaylist(made.id, game.id, text);
      savedNote.current = text;
      setNoteState(text ? 'Note saved' : '');
      qc.invalidateQueries({ queryKey: ['playlist'] });
      qc.invalidateQueries({ queryKey: ['playlists'] });
    } catch (e) {
      setNoteState(e instanceof Error ? `Not saved: ${e.message}` : 'Not saved');
    }
  };
  const done = () => { saveNote(); onClose(); };

  // Placed beside its button and kept there: the button moves when the page scrolls, the window resizes or
  // the dialog it sits in changes height, so its position is read on every frame while the popover is open
  const ref = useRef<HTMLDivElement>(null);
  const [pos, setPos] = useState<Placement | null>(null);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    let frame = 0;
    const read = () => {
      const a = anchor.getBoundingClientRect();
      // The button is gone (its row left the page): nothing to point at
      if (!anchor.isConnected || (!a.width && !a.height)) { onClose(); return; }
      const next = place(a, { w: el.offsetWidth, h: el.offsetHeight }, { w: window.innerWidth, h: window.innerHeight });
      setPos((p) => (p && p.left === next.left && p.top === next.top && p.side === next.side && p.arrow === next.arrow ? p : next));
      frame = requestAnimationFrame(read);
    };
    read();
    return () => cancelAnimationFrame(frame);
  }, [anchor]); // eslint-disable-line react-hooks/exhaustive-deps
  const doneRef = useRef(done);
  doneRef.current = done;
  useEffect(() => {
    const onDown = (e: MouseEvent) => {
      const t = e.target as Element;
      // The toast's Undo belongs to this popover's own ticks
      if (!ref.current?.contains(t) && !anchor.contains(t) && !t.closest?.('.toast')) doneRef.current();
    };
    // Before the game viewer's own Escape handler, so Escape closes only the popover
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') { e.stopPropagation(); doneRef.current(); } };
    document.addEventListener('mousedown', onDown);
    document.addEventListener('keydown', onKey, true);
    return () => { document.removeEventListener('mousedown', onDown); document.removeEventListener('keydown', onKey, true); };
  }, [anchor]);

  const ids = new Set(mine.data ?? []);
  const none = lists.data?.length === 0;
  const head = (
    <div className="ph">
      <b>Save game to…</b>
      <span>{game.white} – {game.black} · {RESULT_TEXT[game.result] ?? game.result}{game.opening ? ` · ${game.opening}` : ''}</span>
    </div>
  );
  const body = made ? (
    <>
      <div className="okline">
        <span className="tick" />
        <div><b>Saved to {made.name}</b><div className="sub">New playlist · 1 game</div></div>
      </div>
      <div className="new">
        <input className="in" placeholder="Add a note for this game (optional)" aria-label="Note for this game" maxLength={2000} autoFocus value={note}
          onChange={(e) => { setNote(e.target.value); setNoteState(''); }} onBlur={saveNote} onKeyDown={(e) => { if (e.key === 'Enter') saveNote(); }} />
        <div className="hint">{noteState || 'Saved with the entry. Press Enter to save the note.'}</div>
      </div>
      <div className="pf">
        <span>
          <button className="lnk" disabled={undoCreate.isPending} onClick={() => undoCreate.mutate(made)}>Undo</button> &nbsp;·&nbsp;{' '}
          <Link className="lnk" to={`/playlists/${made.id}`} onClick={done}>Open playlist</Link>
        </span>
        <button className="btn sm dark" onClick={done}>Done</button>
      </div>
    </>
  ) : (
    <>
      {head}
      <div className="plst">
        {lists.isLoading || mine.isLoading ? <div className="msg">Loading…</div>
          : lists.error ? <ErrorBox error={lists.error} retry={() => lists.refetch()} />
          : mine.error ? <ErrorBox error={mine.error} retry={() => mine.refetch()} />
          : none ? <div className="msg">No playlists yet. Name one below and this game goes into it.</div>
          : lists.data!.map((l) => {
            const on = ids.has(l.id);
            return (
              <button key={l.id} className={`opt2${on ? ' on' : ''}`} role="checkbox" aria-checked={on} disabled={busy.includes(l.id)} onClick={() => toggle(l, on)}>
                <i /><span>{l.name}</span><small>{l.gameCount}</small>
              </button>
            );
          })}
      </div>
      <div className="new">
        {naming || none ? (
          <form onSubmit={(e) => { e.preventDefault(); if (name.trim()) create.mutate(name.trim()); }}>
            <div className="row">
              <input className="in" placeholder="New playlist name" aria-label="New playlist name" maxLength={100} autoFocus value={name} onChange={(e) => { setName(e.target.value); setErr(''); }} />
              <button className="btn sm dark" disabled={create.isPending || !name.trim()}>Create and save</button>
            </div>
            <div className={`hint${err ? ' bad' : ''}`}>{err || 'Enter creates the playlist with this game in it'}</div>
          </form>
        ) : <button className="addl" onClick={() => setNaming(true)}><PlusIcon /> New playlist</button>}
      </div>
      <div className="pf"><span>Ticks save at once</span><button className="btn sm dark" onClick={done}>Done</button></div>
    </>
  );
  return createPortal(
    <div ref={ref} className={`pop2 float${pos ? ' ' + pos.side : ''}`} role="dialog" aria-label="Save game to a playlist"
      style={pos ? { left: pos.left, top: pos.top } : { left: 0, top: 0, visibility: 'hidden' }}
      onClick={(e) => e.stopPropagation()}>
      {body}
      {pos?.arrow != null && <i className="arr" style={{ top: pos.arrow }} />}
    </div>,
    document.body,
  );
}
