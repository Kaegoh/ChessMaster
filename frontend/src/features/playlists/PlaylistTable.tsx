import { useRef, useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { Link, useNavigate } from 'react-router-dom';
import { api } from '../../api/client';
import type { Playlist } from '../../api/types';
import { ResultBar } from '../../components/bits';
import { BinIcon, PenIcon } from '../../components/icons';
import { useApp } from '../../context';
import { NAME_MAX } from './NewPlaylistDialog';
import { updatedLabel, type ListSort } from './summary';
import { PreviewThumbs } from './Thumbs';

interface Props {
  lists: Playlist[];
  sort: ListSort;
  onSort: (s: ListSort) => void;
}

// The playlists as rows: latest games, name, size, results, main openings, notes and last change
export function PlaylistTable({ lists, sort, onSort }: Props) {
  const [renaming, setRenaming] = useState<string | null>(null);
  const [asking, setAsking] = useState<string | null>(null);
  const th = (label: string, k: ListSort, cls: string, width?: number | string, up = false) => (
    <th className={`${cls} sort${sort === k ? ' on' : ''}`} style={{ width }} aria-sort={sort === k ? (up ? 'ascending' : 'descending') : undefined} onClick={() => onSort(k)}>
      {label}{sort === k && <span className="ar">{up ? '▲' : '▼'}</span>}
    </th>
  );
  return (
    <div className="gscroll">
      <table className="tbl dense pls">
        <thead>
          <tr>
            <th style={{ width: 176 }}>Latest games</th>
            {th('Playlist', 'name', '', undefined, true)}
            {th('Games', 'games', 'num', 74)}
            <th style={{ width: 190 }}>Results</th>
            <th className="m-hide" style={{ width: '19%' }}>Main openings</th>
            <th className="s-hide" style={{ width: 86 }}>Notes</th>
            {th('Updated', 'updated', 's-hide', 112)}
            <th style={{ width: 84 }} aria-label="Rename or delete" />
          </tr>
        </thead>
        <tbody>
          {lists.map((l) => (
            <Row key={l.id} l={l} renaming={renaming === l.id} asking={asking === l.id}
              setRenaming={(on) => setRenaming(on ? l.id : null)} setAsking={(on) => setAsking(on ? l.id : null)} />
          ))}
        </tbody>
      </table>
    </div>
  );
}

interface RowProps {
  l: Playlist;
  renaming: boolean;
  asking: boolean;
  setRenaming: (on: boolean) => void;
  setAsking: (on: boolean) => void;
}

function Row({ l, renaming, asking, setRenaming, setAsking }: RowProps) {
  const { toast } = useApp();
  const qc = useQueryClient();
  const navigate = useNavigate();
  const [name, setName] = useState(l.name);
  const [err, setErr] = useState('');
  // The name being saved, so the blur that follows Enter does not send it twice
  const sent = useRef('');
  const refresh = () => { for (const k of ['playlists', 'playlist', 'gamePlaylists', 'containing']) qc.invalidateQueries({ queryKey: [k] }); };
  const rename = useMutation({
    mutationFn: (n: string) => api.updatePlaylist(l.id, { name: n }),
    onSuccess: () => { setErr(''); setRenaming(false); toast('Playlist renamed'); refresh(); },
    onError: (e: Error) => setErr(e.message),
  });
  const remove = useMutation({
    mutationFn: () => api.deletePlaylist(l.id),
    onSuccess: () => { setAsking(false); toast('Playlist deleted'); qc.removeQueries({ queryKey: ['playlist', l.id] }); refresh(); },
    onError: (e: Error) => toast(e.message),
  });
  const stop = (e: React.SyntheticEvent) => e.stopPropagation();
  const startRename = () => { sent.current = ''; setName(l.name); setErr(''); setAsking(false); setRenaming(true); };
  const cancel = () => { setRenaming(false); setErr(''); };
  const commit = () => {
    const v = name.trim();
    if (!v || v === l.name) cancel();
    else if (v !== sent.current) { sent.current = v; rename.mutate(v); }
  };
  const n = l.gameCount;
  return (
    <tr className="click" onClick={() => navigate(`/playlists/${l.id}`)}>
      <td><PreviewThumbs games={l.preview} /></td>
      <td>
        {renaming ? (
          <div onClick={stop}>
            <input className="in rename" autoFocus aria-label="Playlist name" maxLength={NAME_MAX} value={name} onChange={(e) => { setName(e.target.value); setErr(''); sent.current = ''; }}
              onBlur={() => { if (!err) commit(); }}
              onKeyDown={(e) => { if (e.key === 'Enter') commit(); if (e.key === 'Escape') { e.stopPropagation(); cancel(); } }} />
            <div className={`pldesc${err ? ' bad' : ' none'}`}>{err || 'Enter saves, Escape cancels'}</div>
          </div>
        ) : (
          <>
            <Link className="plnm" to={`/playlists/${l.id}`} onClick={stop}>{l.name}</Link>
            <div className={`pldesc${l.description ? '' : ' none'}`} title={l.description || undefined}>{l.description || 'No description'}</div>
          </>
        )}
      </td>
      <td className="num"><b className="cntb">{n}</b></td>
      {asking ? (
        <td colSpan={5} onClick={stop}>
          <div className="confirm">
            <span>Delete <b>{l.name}</b>? {n === 0 ? 'It has no games.' : `Its ${n} ${n === 1 ? 'game stays' : 'games stay'} in the database.`}</span>
            <button className="btn sm del" disabled={remove.isPending} onClick={() => remove.mutate()}>Delete playlist</button>
            <button className="btn sm" onClick={() => setAsking(false)}>Cancel</button>
          </div>
        </td>
      ) : (
        <>
          <td>
            {n ? <div className="rmix"><ResultBar t={l.results} /><span>{l.results.white}–{l.results.draws}–{l.results.black}</span></div> : <span className="fnt">No games yet</span>}
          </td>
          <td className="m-hide">
            {n ? <div className="opl">{l.openings.slice(0, 2).map((o) => <div key={o.name}>{o.name}<small>{o.games}</small></div>)}</div>
              : <Link className="lnk" to="/games" onClick={stop}>Add games →</Link>}
          </td>
          <td className="s-hide">{l.noteCount ? <><b className="semi">{l.noteCount}</b> <span className="dim">of {n}</span></> : <span className="fnt">–</span>}</td>
          <td className="dim s-hide" title={new Date(l.updatedAt).toLocaleString()}>{updatedLabel(l.updatedAt)}</td>
          <td onClick={stop}>
            <div className="racts">
              <button className="ico" title="Rename" aria-label={`Rename ${l.name}`} onClick={startRename}><PenIcon /></button>
              <button className="ico danger" title="Delete" aria-label={`Delete ${l.name}`} onClick={() => { setRenaming(false); setAsking(true); }}><BinIcon /></button>
            </div>
          </td>
        </>
      )}
    </tr>
  );
}
