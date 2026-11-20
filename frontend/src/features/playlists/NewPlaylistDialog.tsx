import { useEffect, useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { Link, useNavigate } from 'react-router-dom';
import { api } from '../../api/client';
import { useApp } from '../../context';

export const NAME_MAX = 100;
export const DESCRIPTION_MAX = 500;

// "New playlist": a name, an optional description, and where to go next
export function NewPlaylistDialog({ onClose }: { onClose: () => void }) {
  const { toast } = useApp();
  const qc = useQueryClient();
  const navigate = useNavigate();
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [err, setErr] = useState('');
  const create = useMutation({
    mutationFn: (_then: 'open' | 'browse') => api.createPlaylist(name.trim(), { description: description.trim() }),
    onSuccess: (p, then) => {
      qc.invalidateQueries({ queryKey: ['playlists'] });
      onClose();
      if (then === 'browse') {
        toast(`${p.name} created. Bookmark a game to add it.`);
        navigate('/games');
      } else {
        toast('Playlist created');
        navigate(`/playlists/${p.id}`);
      }
    },
    onError: (e: Error) => setErr(e.message),
  });
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose(); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);
  const ready = !!name.trim() && !create.isPending;
  return (
    <div className="modal open" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <form className="sheet dlg" role="dialog" aria-label="New playlist" onSubmit={(e) => { e.preventDefault(); if (ready) create.mutate('open'); }}>
        <div className="bar">
          <span className="dots"><i style={{ background: '#ff5f57', cursor: 'pointer' }} onClick={onClose} /><i style={{ background: '#febc2e' }} /><i style={{ background: '#28c840' }} /></span>
          <span className="t">New playlist</span>
          <span className="acts"><button type="button" className="btn sm" onClick={onClose}>Close</button></span>
        </div>
        <div className="body">
          <div className="f">
            <label htmlFor="npl-name"><span>Name</span><em>{[...name].length} / {NAME_MAX}</em></label>
            <input id="npl-name" className="in" autoFocus autoComplete="off" maxLength={NAME_MAX} value={name} onChange={(e) => { setName(e.target.value); setErr(''); }} />
            {err && <div className="err">{err}</div>}
          </div>
          <div className="f">
            <label htmlFor="npl-desc"><span>Description <em>(optional)</em></span><em>{[...description].length} / {DESCRIPTION_MAX}</em></label>
            <textarea id="npl-desc" className="in" placeholder="What is this collection for?" maxLength={DESCRIPTION_MAX} value={description} onChange={(e) => setDescription(e.target.value)} />
          </div>
          <div className="how">
            <b>How games get into a playlist</b>
            <ol>
              <li>On the <Link className="lnk" to="/games" onClick={onClose}>Games</Link> page, click the bookmark at the end of any row.</li>
              <li>Or open any game and press “Save to playlist”.</li>
              <li>Then write a note on each game from the playlist page.</li>
            </ol>
          </div>
          <div className="foot">
            <button type="button" className="btn" onClick={onClose}>Cancel</button>
            <button type="submit" className="btn" disabled={!ready}>Create</button>
            <button type="button" className="btn dark" disabled={!ready} onClick={() => create.mutate('browse')}>Create and browse games →</button>
          </div>
        </div>
      </form>
    </div>
  );
}
