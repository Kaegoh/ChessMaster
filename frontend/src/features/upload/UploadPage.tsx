import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api, ApiError } from '../../api/client';
import { editBody, GAME_KEYS } from '../../api/edits';
import type { GameSummary, Result, UploadResult } from '../../api/types';
import { SignInWall } from '../../App';
import { day, ErrorBox, Loading, nf } from '../../components/bits';
import { parseLine } from '../../chess/line';
import { batches, moveText, splitGames } from '../../chess/pgn';
import { useApp } from '../../context';

const SAMPLE_PGN = `[Event "Club night"]
[White "Ana"]
[Black "Ben"]
[Result "1-0"]
[UTCDate "2026.11.02"]
[UTCTime "19:30:00"]
[TimeControl "600+5"]
[ECO "C23"]
[Opening "Bishop's Opening"]

1. e4 e5 2. Bc4 Nc6 3. Qh5 Nf6 4. Qxf7# 1-0

[Event "Club night"]
[White "Chen"]
[Black "Dev"]
[Result "0-1"]
[UTCDate "2026.11.02"]
[UTCTime "19:45:00"]
[ECO "A00"]
[Opening "Barnes Opening: Fool's Mate"]

1. f3 e5 2. g4 Qh4# 0-1

[Event "Typo example"]
[White "Eli"]
[Black "Fay"]
[Result "*"]

1. e4 e5 2. Nf3 Nc6 3. Bb5 a6 4. Bxc7 *`;

const SHOWN = 500;

function countMoves(text: string, fen?: string): number | null {
  try {
    return Math.ceil(parseLine(moveText(text), fen).path.length / 2);
  } catch {
    return null;
  }
}

interface Row {
  white: string;
  black: string;
  result: string;
  moves: number | null;
  text: string | null;
  status: UploadResult['status'] | 'unchecked';
  message?: string;
}

// Sends games in batches within the backend limits; results come back in input order
async function send(texts: string[], dryRun: boolean, progress: (done: number) => void): Promise<Array<UploadResult | null>> {
  const out: Array<UploadResult | null> = texts.map(() => null);
  let done = 0;
  for (const batch of batches(texts)) {
    let results: UploadResult[] | null = null;
    try {
      results = (await api.upload(batch.map((i) => texts[i]).join('\n\n'), dryRun)).results;
    } catch (e) {
      // A 422 for the whole batch (for example the server counting more than 100 games) falls back to one game per request
      if (!(dryRun && e instanceof ApiError && e.status === 422)) throw e;
    }
    // The server splits the text itself; matching counts means matching games
    if (results && results.length === batch.length) results.forEach((r, k) => { out[batch[k]] = r; });
    else if (!dryRun) {
      // Added games are already stored, so a resend would only report duplicates
      batch.forEach((i) => { out[i] = { index: i, status: 'invalid', message: 'The server read this batch differently; check Your uploads' }; });
    } else {
      for (const i of batch) {
        try {
          const one = (await api.upload(texts[i], dryRun)).results;
          out[i] = one.length === 1 ? one[0] : { index: i, status: 'invalid', message: `The server reads this as ${one.length} games; separate games with a blank line and their own tags` };
        } catch (e) {
          out[i] = { index: i, status: 'invalid', message: e instanceof Error ? e.message : 'Not read' };
        }
      }
    }
    done += batch.length;
    progress(done);
  }
  return out;
}

export function UploadPage() {
  const { user, userLoading, toast } = useApp();
  const qc = useQueryClient();
  const [text, setText] = useState('');
  const [rows, setRows] = useState<Row[]>([]);
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState('');
  const [over, setOver] = useState(false);
  const mine = useQuery({ queryKey: ['uploads'], queryFn: api.myUploads, enabled: !!user });

  if (userLoading) return <div className="wrap page"><Loading /></div>;
  if (!user) {
    return <div className="wrap page view"><SignInWall title="Upload your own games" text="Paste or drop a PGN file. Every move is checked before a game is added, and only you can edit or delete your uploads." /></div>;
  }

  const check = async (value: string) => {
    setErr('');
    const games = splitGames(value);
    if (!games.length) { setRows([]); toast('Paste a PGN first'); return; }
    const base: Row[] = games.map((g, i) => ({
      white: g.headers.White || '?', black: g.headers.Black || '?', result: g.headers.Result || '*',
      // Display only, for the rows shown; a FEN chess.js rejects leaves a dash
      moves: i < SHOWN ? countMoves(g.text, g.headers.FEN) : null, text: g.text, status: 'unchecked',
    }));
    setRows(base);
    setBusy(`Checking 0 of ${nf(games.length)}…`);
    try {
      // dryRun: nothing is stored; the server is the authority on legality and duplicates
      const results = await send(games.map((g) => g.text), true, (d) => setBusy(`Checking ${nf(d)} of ${nf(games.length)}…`));
      setRows(base.map((r, i) => ({ ...r, status: results[i]?.status ?? 'invalid', message: results[i]?.message })));
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'Check failed');
    } finally {
      setBusy(null);
    }
  };
  const readFile = (f: File | undefined) => {
    if (!f) return;
    f.text().then((s) => { setText(s); check(s); });
  };
  const ready = rows.filter((r) => r.status === 'ok');
  const add = async () => {
    setErr('');
    setBusy(`Adding 0 of ${nf(ready.length)}…`);
    try {
      const results = await send(ready.map((r) => r.text!), false, (d) => setBusy(`Adding ${nf(d)} of ${nf(ready.length)}…`));
      const added = results.filter((r) => r?.status === 'added').length;
      const failed = results.length - added;
      toast(`${nf(added)} ${added === 1 ? 'game' : 'games'} added${failed ? `, ${nf(failed)} not added` : ''}`);
      const after = ready.map((r, i) => ({ ...r, status: results[i]?.status ?? 'invalid', message: results[i]?.message }));
      const left = [...rows.filter((r) => r.status !== 'ok'), ...after.filter((r) => r.status !== 'added')];
      setRows(left);
      if (!left.length) setText('');
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'Upload failed');
    } finally {
      setBusy(null);
      // New games appear in search, the explorer and the uploads list, also after a partial failure
      qc.invalidateQueries({ predicate: (q) => GAME_KEYS.includes(q.queryKey[0] as string) });
    }
  };

  const badge = (r: Row) => r.status === 'invalid' ? <span className="badge err">{r.message ?? 'Invalid'}</span>
    : r.status === 'duplicate' ? <span className="badge dup">{r.message ?? 'Already in the database'}</span>
    : r.status === 'ok' ? <span className="badge ok">All moves legal</span>
    : r.status === 'added' ? <span className="badge ok">Added</span> : <span className="badge dup">Checking…</span>;
  return (
    <div className="wrap page view">
      <div className="eyebrow">Upload</div>
      <div className="sec-h"><div><h2>Upload PGN</h2><div style={{ color: 'var(--muted)', marginTop: 4 }}>Paste one or more games, or drop a .pgn file onto the box. Nothing is added until every move has been checked.</div></div></div>
      <div className="card panel">
        <div className={`drop${over ? ' over' : ''}`} onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)}
          onDrop={(e) => { e.preventDefault(); setOver(false); readFile(e.dataTransfer.files[0]); }}>
          <textarea className="in" spellCheck={false} value={text} onChange={(e) => setText(e.target.value)}
            placeholder={'[White "You"]\n[Black "Opponent"]\n[Result "1-0"]\n\n1. e4 e5 2. Nf3 Nc6 …'} />
        </div>
        <div className="inline" style={{ marginTop: 12, flexWrap: 'wrap' }}>
          <button className="btn dark" disabled={!!busy} onClick={() => check(text)}>Check games</button>
          <button className="btn" disabled={!!busy} onClick={() => { setText(SAMPLE_PGN); check(SAMPLE_PGN); }}>Use sample games</button>
          <label className="btn" style={{ cursor: 'pointer' }}>Choose file<input type="file" accept=".pgn,.txt" hidden onChange={(e) => { readFile(e.target.files?.[0]); e.target.value = ''; }} /></label>
          <span style={{ flex: 1 }} />
          {busy ? <span style={{ color: 'var(--muted)' }}>{busy}</span> : rows.length > 0 && (
            <>
              <span style={{ color: 'var(--muted)' }}>{nf(ready.length)} of {nf(rows.length)} ready</span>
              <button className="btn dark" disabled={!ready.length} onClick={add}>Add {nf(ready.length)} {ready.length === 1 ? 'game' : 'games'}</button>
            </>
          )}
        </div>
        {err && <div className="err">{err}</div>}
        <div className="upnote">Large files are checked and added 100 games at a time. The date comes from the UTCDate and UTCTime tags, or Date and Time when those are missing, and the opening from the ECO and Opening tags.</div>
        {rows.length > 0 && (
          <table className="tbl" style={{ marginTop: 16 }}>
            <thead><tr><th>#</th><th>White</th><th>Black</th><th>Result</th><th className="num">Moves</th><th>Check</th></tr></thead>
            <tbody>
              {rows.slice(0, SHOWN).map((r, i) => (
                <tr key={i}><td style={{ color: 'var(--faint)' }}>{i + 1}</td><td>{r.white}</td><td>{r.black}</td><td>{r.result}</td><td className="num">{r.moves ?? '–'}</td><td>{badge(r)}</td></tr>
              ))}
            </tbody>
          </table>
        )}
        {rows.length > SHOWN && <div className="upnote">Showing the first {nf(SHOWN)} of {nf(rows.length)} games.</div>}
      </div>
      <div className="sec-h" style={{ marginTop: 40 }}>
        <h2>Your uploads</h2>
        <div className="aside">{mine.data ? `${nf(mine.data.length)} ${mine.data.length === 1 ? 'game' : 'games'} · ` : ''}visible to everyone, editable only by you</div>
      </div>
      {mine.isLoading ? <Loading /> : mine.error ? <ErrorBox error={mine.error} retry={() => mine.refetch()} /> : mine.data && mine.data.length ? (
        <div className="card panel">
          <table className="tbl">
            <thead><tr><th>White</th><th>Black</th><th>Result</th><th>Opening</th><th className="num">Moves</th><th>Date</th><th /></tr></thead>
            <tbody>{mine.data.map((g) => <UploadRow key={g.id} g={g} />)}</tbody>
          </table>
        </div>
      ) : <div className="card blank"><h3>Nothing uploaded yet</h3>Games you add appear here, and in search and the explorer like any other game.</div>}
    </div>
  );
}

function UploadRow({ g }: { g: GameSummary }) {
  const { openGame, toast } = useApp();
  const qc = useQueryClient();
  const [mode, setMode] = useState<'view' | 'edit' | 'delete'>('view');
  const [white, setWhite] = useState(g.white);
  const [black, setBlack] = useState(g.black);
  const [result, setResult] = useState<Result>(g.result);
  const [date, setDate] = useState(g.playedAt ? g.playedAt.slice(0, 10) : '');
  const [err, setErr] = useState('');
  const refresh = () => qc.invalidateQueries({ predicate: (q) => GAME_KEYS.includes(q.queryKey[0] as string) });
  const save = useMutation({
    mutationFn: () => {
      const body = editBody(g, { white, black, result, date });
      return Object.keys(body).length ? api.editGame(g.id, body) : Promise.resolve(g);
    },
    onSuccess: () => { setMode('view'); setErr(''); toast('Game updated'); refresh(); },
    onError: (e: Error) => setErr(e.message),
  });
  const remove = useMutation({
    mutationFn: () => api.deleteGame(g.id),
    onSuccess: () => { toast('Game deleted'); refresh(); },
    onError: (e: Error) => setErr(e.message),
  });
  if (mode === 'edit') {
    return (
      <tr>
        <td><input className="in" value={white} maxLength={50} onChange={(e) => setWhite(e.target.value)} /></td>
        <td><input className="in" value={black} maxLength={50} onChange={(e) => setBlack(e.target.value)} /></td>
        <td><select className="in" value={result} onChange={(e) => setResult(e.target.value as Result)}>{['1-0', '1/2-1/2', '0-1', '*'].map((r) => <option key={r}>{r}</option>)}</select></td>
        <td style={{ color: 'var(--muted)' }}>{g.opening ?? 'Unknown opening'}{err && <div className="err">{err}</div>}</td>
        <td className="num">{g.moveCount ?? '–'}</td>
        <td><input className="in" type="date" value={date} onChange={(e) => setDate(e.target.value)} /></td>
        <td style={{ textAlign: 'right', whiteSpace: 'nowrap' }}>
          <button className="btn sm dark" disabled={save.isPending} onClick={() => save.mutate()}>Save</button>{' '}
          <button className="btn sm" onClick={() => { setMode('view'); setErr(''); setWhite(g.white); setBlack(g.black); setResult(g.result); setDate(g.playedAt ? g.playedAt.slice(0, 10) : ''); }}>Cancel</button>
        </td>
      </tr>
    );
  }
  return (
    <tr>
      <td>{g.white}</td><td>{g.black}</td><td>{g.result}</td>
      <td>{g.eco && <b style={{ fontWeight: 600 }}>{g.eco}</b>}{g.eco && ' · '}{g.opening ?? 'Unknown opening'}{err && <div className="err">{err}</div>}</td>
      <td className="num">{g.moveCount ?? '–'}</td><td>{day(g.playedAt)}</td>
      <td style={{ textAlign: 'right', whiteSpace: 'nowrap' }}>
        {mode === 'delete' ? (
          <><span style={{ color: 'var(--muted)', marginRight: 6 }}>Delete for good?</span>
            <button className="btn sm danger" disabled={remove.isPending} onClick={() => remove.mutate()}>Delete</button>{' '}
            <button className="btn sm" onClick={() => setMode('view')}>Cancel</button></>
        ) : (
          <><button className="btn sm" onClick={() => openGame(g.id)}>View</button>{' '}
            <button className="btn sm" onClick={() => setMode('edit')}>Edit</button>{' '}
            <button className="btn sm danger" onClick={() => setMode('delete')}>Delete</button></>
        )}
      </td>
    </tr>
  );
}
