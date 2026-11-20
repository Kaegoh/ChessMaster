import { useRef, useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { Link, useNavigate } from 'react-router-dom';
import { api } from '../../api/client';
import type { PlaylistDetail } from '../../api/types';
import { PenIcon, PlusIcon } from '../../components/icons';
import { useApp } from '../../context';
import { DESCRIPTION_MAX, NAME_MAX } from './NewPlaylistDialog';
import { localDate, updatedLabel } from './summary';

// Title and description, both edited in place, with the playlist's own actions
export function PlaylistHead({ p, notes }: { p: PlaylistDetail; notes: number }) {
  const { toast } = useApp();
  const qc = useQueryClient();
  const navigate = useNavigate();
  const [editing, setEditing] = useState<'none' | 'name' | 'description'>('none');
  const [name, setName] = useState(p.name);
  const [description, setDescription] = useState(p.description);
  const [err, setErr] = useState('');
  const [asking, setAsking] = useState(false);
  const sent = useRef('');
  const refresh = () => { for (const k of ['playlist', 'playlists', 'gamePlaylists']) qc.invalidateQueries({ queryKey: [k] }); };
  const update = useMutation({
    mutationFn: (body: { name?: string; description?: string }) => api.updatePlaylist(p.id, body),
    onSuccess: (r, body) => {
      setErr('');
      setEditing('none');
      // Shown at once; the refetch brings the new "updated" time
      qc.setQueryData<PlaylistDetail>(['playlist', p.id], (d) => d && { ...d, name: r.name, description: r.description, updatedAt: r.updatedAt });
      toast(body.name !== undefined ? 'Playlist renamed' : r.description ? 'Description saved' : 'Description removed');
      refresh();
    },
    onError: (e: Error) => { sent.current = ''; setErr(e.message); },
  });
  const remove = useMutation({
    mutationFn: () => api.deletePlaylist(p.id),
    onSuccess: () => {
      toast('Playlist deleted');
      qc.removeQueries({ queryKey: ['playlist', p.id] });
      for (const k of ['playlists', 'gamePlaylists', 'containing']) qc.invalidateQueries({ queryKey: [k] });
      navigate('/playlists');
    },
    onError: (e: Error) => toast(e.message),
  });
  const start = (what: 'name' | 'description') => { sent.current = ''; setErr(''); setName(p.name); setDescription(p.description); setEditing(what); };
  const cancel = () => { setEditing('none'); setErr(''); };
  const commitName = () => {
    const v = name.trim();
    if (!v || v === p.name) cancel();
    else if (sent.current !== 'n:' + v) { sent.current = 'n:' + v; update.mutate({ name: v }); }
  };
  const commitDescription = () => {
    const v = description.trim();
    if (v === p.description) cancel();
    else if (sent.current !== 'd:' + v) { sent.current = 'd:' + v; update.mutate({ description: v }); }
  };
  const n = p.items.length;
  return (
    <div className="plhead">
      <div className="pid">
        {editing === 'name' ? (
          <div>
            <input className="in h1in" autoFocus aria-label="Playlist name" maxLength={NAME_MAX} value={name} onChange={(e) => { setName(e.target.value); setErr(''); sent.current = ''; }}
              onBlur={() => { if (!err) commitName(); }} onKeyDown={(e) => { if (e.key === 'Enter') commitName(); if (e.key === 'Escape') cancel(); }} />
            <div className={`edhint${err ? ' bad' : ''}`}>{err || 'Enter saves, Escape cancels'}</div>
          </div>
        ) : (
          <h1><button title="Click to rename" onClick={() => start('name')}><span>{p.name}</span><PenIcon /></button></h1>
        )}
        {editing === 'description' ? (
          <div className="desc">
            <textarea className="in" autoFocus aria-label="Description" placeholder="What is this collection for?" maxLength={DESCRIPTION_MAX} value={description}
              onChange={(e) => { setDescription(e.target.value); setErr(''); sent.current = ''; }} onBlur={() => { if (!err) commitDescription(); }}
              onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); commitDescription(); } if (e.key === 'Escape') cancel(); }} />
            <div className={`edhint${err ? ' bad' : ''}`}>{err || `Enter saves, Escape cancels · ${[...description].length} / ${DESCRIPTION_MAX}`}</div>
          </div>
        ) : (
          <button className={`desc${p.description ? '' : ' none'}`} title="Click to edit the description" onClick={() => start('description')}>
            {p.description || 'Add a description…'}
          </button>
        )}
        <div className="idchips">
          <span><b>{n}</b> {n === 1 ? 'game' : 'games'}</span>
          <span><b>{notes}</b> with a note</span>
          <span>created <b>{localDate(p.createdAt)}</b></span>
          <span title={new Date(p.updatedAt).toLocaleString()}>updated <b>{updatedLabel(p.updatedAt).toLowerCase()}</b></span>
        </div>
      </div>
      {asking ? (
        <div className="acts confirm">
          <span>Delete this playlist? {n === 0 ? 'It has no games.' : `Its ${n} ${n === 1 ? 'game stays' : 'games stay'} in the database.`}</span>
          <button className="btn del" disabled={remove.isPending} onClick={() => remove.mutate()}>Delete playlist</button>
          <button className="btn" onClick={() => setAsking(false)}>Cancel</button>
        </div>
      ) : (
        <div className="acts">
          <Link className="btn dark" to="/games"><PlusIcon /> Add games</Link>
          <button className="btn" onClick={() => start('name')}>Rename</button>
          <button className="btn danger" onClick={() => setAsking(true)}>Delete</button>
        </div>
      )}
    </div>
  );
}
