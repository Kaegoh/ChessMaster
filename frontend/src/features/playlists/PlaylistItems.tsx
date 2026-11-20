import { useEffect, useRef, useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { api } from '../../api/client';
import type { PlaylistDetail, PlaylistItem } from '../../api/types';
import { END_LABEL, nf } from '../../components/bits';
import { BinIcon, PlusIcon, SearchIcon } from '../../components/icons';
import { useApp } from '../../context';
import { NameCell, OpeningCell, ResultMark, TimeCell } from '../games/GamesTable';
import { fdayYear } from '../players/format';
import { Seg } from '../players/parts';
import { filterItems, ITEM_SORTS, sortItems, updatedLabel, type ItemSort, type NoteFilter, type ResultFilter } from './summary';
import { MiniBoard } from './Thumbs';

export const NOTE_MAX = 2000;

// The games of one playlist: search, filters and sort in the browser, the note edited in the row
export function PlaylistItems({ p, notes }: { p: PlaylistDetail; notes: number }) {
  const [q, setQ] = useState('');
  const [result, setResult] = useState<ResultFilter>('all');
  const [noteFilter, setNoteFilter] = useState<NoteFilter>('all');
  const [sort, setSort] = useState<ItemSort>('added');
  const n = p.items.length;
  const shown = sortItems(filterItems(p.items, { q, result, notes: noteFilter }), sort);
  const clear = () => { setQ(''); setResult('all'); setNoteFilter('all'); };
  return (
    <div className="card tcard">
      <div className="tabhead">
        <label className="sfield"><SearchIcon size={14} /><input placeholder="Player, opening or note" aria-label="Search this playlist" autoComplete="off" value={q} onChange={(e) => setQ(e.target.value)} /></label>
        <Seg value={result} options={[['all', 'All'], ['1-0', 'White wins'], ['1/2-1/2', 'Draws'], ['0-1', 'Black wins']]} onChange={setResult} />
        <Seg value={noteFilter} options={[['all', 'All'], ['with', `With notes ${notes}`], ['without', `No note ${n - notes}`]]} onChange={setNoteFilter} />
        <span className="sp" />
        <select className="in" aria-label="Sort" value={sort} onChange={(e) => setSort(e.target.value as ItemSort)}>
          {ITEM_SORTS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
        </select>
      </div>
      <div className="gscroll">
        <table className="tbl dense items">
          <thead>
            <tr>
              <th style={{ width: 78 }}>Final</th>
              <th style={{ width: '20%' }}>Players</th>
              <th style={{ width: 164 }}>Result</th>
              <th className="m-hide" style={{ width: '24%' }}>Opening</th>
              <th>Your note</th>
              <th className="s-hide" style={{ width: 74 }}>Added</th>
              <th style={{ width: 108 }} aria-label="Open or remove" />
            </tr>
          </thead>
          <tbody>
            {shown.length ? shown.map((it) => <Row key={it.game.id} playlistId={p.id} it={it} />)
              : <tr><td colSpan={7} className="empty">No game here matches. <button className="lnk" onClick={clear}>Show all {n}</button></td></tr>}
          </tbody>
        </table>
      </div>
      <div className="tfoot">
        <span>{nf(shown.length)} of {nf(n)} {n === 1 ? 'game' : 'games'}. Notes save by themselves a moment after you stop typing; up to {nf(NOTE_MAX)} characters.</span>
        <Link className="btn sm dark" to="/games"><PlusIcon /> Add games</Link>
      </div>
    </div>
  );
}

function Row({ playlistId, it }: { playlistId: string; it: PlaylistItem }) {
  const { openGame, toast } = useApp();
  const qc = useQueryClient();
  const g = it.game;
  const [busy, setBusy] = useState(false);
  // Read by the note: a PUT is an upsert, so it must not run once the game is being removed
  const removed = useRef(false);
  const refresh = () => { for (const k of ['playlist', 'playlists', 'gamePlaylists', 'containing']) qc.invalidateQueries({ queryKey: [k] }); };
  const remove = async () => {
    // The note as last saved (the cache follows every save), so Undo can put it back
    const note = qc.getQueryData<PlaylistDetail>(['playlist', playlistId])?.items.find((x) => x.game.id === g.id)?.note ?? it.note;
    removed.current = true;
    setBusy(true);
    try {
      await api.removeFromPlaylist(playlistId, g.id);
      refresh();
      toast('Removed from the playlist', {
        label: 'Undo',
        run: () => { api.saveToPlaylist(playlistId, g.id, note).then(() => { refresh(); toast('Back in the playlist'); }, (e: Error) => toast(e.message)); },
      });
    } catch (e) {
      removed.current = false;
      setBusy(false);
      toast(e instanceof Error ? e.message : 'Not removed');
    }
  };
  return (
    <tr className={`click${busy ? ' spin' : ''}`} onClick={() => openGame(g.id)}>
      <td><MiniBoard g={g} /></td>
      <td>
        <div className="two-l">
          <span className="nmrow"><NameCell g={g} side="white" /><span className="elo">{g.whiteRating ?? '–'}</span></span>
          <span className="nmrow"><NameCell g={g} side="black" /><span className="elo">{g.blackRating ?? '–'}</span></span>
        </div>
      </td>
      <td><ResultMark result={g.result} /><div className="l2">{END_LABEL[g.endedBy]} · {g.moveCount ?? '–'} moves</div></td>
      <td className="m-hide" title={g.opening ?? undefined}>
        <div className="clip"><OpeningCell g={g} /></div>
        <div className="l2"><TimeCell g={g} /> · {fdayYear(g.playedAt)}</div>
      </td>
      <td className="notecell" onClick={(e) => e.stopPropagation()}><NoteCell playlistId={playlistId} it={it} removed={removed} /></td>
      <td className="dim s-hide" title={new Date(it.addedAt).toLocaleString()}>{updatedLabel(it.addedAt).replace(/^Today.*/, 'Today')}</td>
      <td onClick={(e) => e.stopPropagation()}>
        <div className="racts">
          <button className="btn sm" onClick={() => openGame(g.id)}>Open</button>
          <button className="ico danger" title="Remove from this playlist (the game stays in the database)" aria-label="Remove from this playlist" disabled={busy} onClick={remove}><BinIcon /></button>
        </div>
      </td>
    </tr>
  );
}

type NoteStatus = { kind: 'idle' | 'typing' | 'saving' | 'saved' } | { kind: 'error'; message: string };

// The note of one saved game: click to edit, saved about half a second after typing stops
function NoteCell({ playlistId, it, removed }: { playlistId: string; it: PlaylistItem; removed: React.MutableRefObject<boolean> }) {
  const qc = useQueryClient();
  const gameId = it.game.id;
  const [note, setNote] = useState(it.note);
  const [editing, setEditing] = useState(false);
  const [status, setStatus] = useState<NoteStatus>({ kind: 'idle' });
  const timer = useRef<ReturnType<typeof setTimeout>>();
  const saved = useRef(it.note);
  const sending = useRef<string | null>(null);
  const latest = useRef(note);
  latest.current = note;
  const area = useRef<HTMLTextAreaElement>(null);

  const save = async (text: string) => {
    clearTimeout(timer.current);
    // The same text is not sent twice (a blur followed at once by leaving the page)
    if (text === saved.current || text === sending.current || removed.current) return;
    sending.current = text;
    setStatus({ kind: 'saving' });
    try {
      await api.saveToPlaylist(playlistId, gameId, text);
      saved.current = text;
      // Text typed while the request ran is still waiting for its own save
      setStatus(latest.current === text ? { kind: 'saved' } : { kind: 'typing' });
      // The cached playlist must carry the new note for the next visit, the filters and Undo
      qc.setQueryData<PlaylistDetail>(['playlist', playlistId], (d) => d && { ...d, updatedAt: new Date().toISOString(), items: d.items.map((x) => (x.game.id === gameId ? { ...x, note: text } : x)) });
      qc.invalidateQueries({ queryKey: ['playlists'] });
    } catch (e) {
      setStatus({ kind: 'error', message: e instanceof Error ? e.message : 'Not saved' });
    } finally {
      if (sending.current === text) sending.current = null;
    }
  };
  // Typing sets the text and its status together; the effect below only runs the timer
  const change = (text: string) => {
    setNote(text);
    setStatus((s) => (text !== saved.current ? { kind: 'typing' } : s.kind === 'typing' ? { kind: 'idle' } : s));
  };
  // Saves about half a second after typing stops. Back at the saved text before then: nothing to send.
  useEffect(() => {
    clearTimeout(timer.current);
    if (note !== saved.current) timer.current = setTimeout(() => save(note), 500);
  }, [note]); // eslint-disable-line react-hooks/exhaustive-deps
  // Leaving the page saves a pending note at once
  useEffect(() => () => { save(latest.current); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  // The box grows with its text
  useEffect(() => {
    const el = area.current;
    if (!editing || !el) return;
    el.style.height = 'auto';
    el.style.height = `${el.scrollHeight}px`;
  }, [editing, note]);

  const meta = status.kind === 'typing' ? 'Typing…' : status.kind === 'saving' ? 'Saving…' : status.kind === 'saved' ? '✓ Saved'
    : status.kind === 'error' ? `Not saved: ${status.message}` : '';
  if (!editing) {
    return (
      <>
        <button className={`notebox${note ? '' : ' none'}`} title="Click to edit" onClick={() => setEditing(true)}><span>{note || 'Add a note…'}</span></button>
        {meta && <div className="notemeta"><span className={status.kind === 'error' ? 'bad' : 'ok'}>{meta}</span><span /></div>}
      </>
    );
  }
  return (
    <>
      <textarea ref={area} className="notebox edit" autoFocus rows={2} aria-label="Your note on this game" placeholder="Add a note…" maxLength={NOTE_MAX} value={note}
        onFocus={(e) => e.target.setSelectionRange(e.target.value.length, e.target.value.length)}
        onChange={(e) => change(e.target.value)} onBlur={() => { save(note); setEditing(false); }}
        onKeyDown={(e) => { if (e.key === 'Escape') (e.target as HTMLTextAreaElement).blur(); }} />
      <div className="notemeta"><span className={status.kind === 'error' ? 'bad' : 'ok'}>{meta || 'Saves by itself'}</span><span>{nf([...note].length)} / {nf(NOTE_MAX)}</span></div>
    </>
  );
}
