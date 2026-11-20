import { useEffect, useMemo, useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '../api/client';
import { editBody, formOf, GAME_KEYS, type EditForm } from '../api/edits';
import type { GameDetail, Result } from '../api/types';
import { evalLabel, shownEval } from '../chess/evals';
import { judgementTitle, MARK } from '../chess/judgements';
import { boardAfter, matedKing, plyLabel } from '../chess/line';
import { useApp } from '../context';
import { CriticalMoments, MoveTimes, SideSummary } from './AnalysisViews';
import { Board } from './Board';
import { day, END_LABEL, ErrorBox, Loading } from './bits';
import { EndgameChip } from './EndgameChip';
import { EvalBar, EvalGraph } from './EvalViews';
import { PgnButton } from './PgnButton';
import { PlayerName } from './PlayerName';
import { BookmarkButton } from '../features/playlists/BookmarkButton';

// Game viewer modal (design 5.5)
export function GameViewer() {
  const { gameId, closeGame, auth } = useApp();
  const open = gameId !== null;
  const q = useQuery({ queryKey: ['game', gameId], queryFn: () => api.game(gameId!), enabled: open });
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape' && !auth) closeGame(); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, closeGame, auth]);
  return (
    <div className={`modal${open ? ' open' : ''}`} onClick={(e) => { if (e.target === e.currentTarget) closeGame(); }}>
      <div className="sheet">
        <div className="bar">
          <span className="dots"><i style={{ background: '#ff5f57', cursor: 'pointer' }} onClick={closeGame} /><i style={{ background: '#febc2e' }} /><i style={{ background: '#28c840' }} /></span>
          <span className="t">{q.data ? `${q.data.white} vs ${q.data.black}` : ''}</span>
          <span className="acts">{open && q.data && <PgnButton key={q.data.id} game={q.data} />}<button className="btn sm" onClick={closeGame}>Close</button></span>
        </div>
        {open && (q.isLoading ? <Loading /> : q.error ? <ErrorBox error={q.error} retry={() => q.refetch()} /> : q.data && <ViewerBody key={q.data.id} g={q.data} />)}
      </div>
    </div>
  );
}

function ViewerBody({ g }: { g: GameDetail }) {
  const { explore, user } = useApp();
  // The signed-in user's playlists that hold this game, for the save button
  const mine = useQuery({ queryKey: ['gamePlaylists', g.id], queryFn: () => api.gamePlaylists(g.id), enabled: !!user });
  // Judgements and move times are computed by the server on demand; uploads without scores or a time control
  // have neither, so nothing is asked for them
  const wantsAnalysis = g.moves.length > 0 && (g.hasAnalysis || !!g.timeControl);
  const an = useQuery({ queryKey: ['gameAnalysis', g.id], queryFn: () => api.gameAnalysis(g.id), enabled: wantsAnalysis, staleTime: 300000 });
  const a = an.data;
  const [ply, setPly] = useState(g.moves.length);
  const [flip, setFlip] = useState(false);
  const listRef = useRef<HTMLDivElement>(null);
  const ch = useMemo(() => boardAfter(g.moves.slice(0, ply), g.initialFen ?? undefined), [g, ply]);
  const hist = ch.history({ verbose: true });
  const lm = hist[hist.length - 1];
  const go = (p: number) => setPly(Math.max(0, Math.min(g.moves.length, p)));

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (/INPUT|SELECT|TEXTAREA/.test((document.activeElement as HTMLElement)?.tagName)) return;
      if (e.key === 'ArrowLeft') setPly((p) => Math.max(0, p - 1));
      if (e.key === 'ArrowRight') setPly((p) => Math.min(g.moves.length, p + 1));
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [g.moves.length]);
  useEffect(() => {
    const box = listRef.current;
    const on = box?.querySelector<HTMLElement>('button.on');
    if (box) box.scrollTop = on ? on.offsetTop - box.offsetTop - box.clientHeight / 2 : 0;
  }, [ply]);

  // Black to move first after a custom start position shifts the numbering
  const offset = g.initialFen && g.initialFen.split(' ')[1] === 'b' ? 1 : 0;
  const evals = g.evaluations;
  const shown = evals ? shownEval(evals, ply, ch.isCheckmate() ? ch.turn() : null) : null;
  const cell = (i: number) => {
    const j = a?.plies[i]?.judgement;
    return (
      <button key={i} className={ply === i + 1 ? 'on' : ''} title={j ? judgementTitle(a!.plies[i]) : undefined} onClick={() => go(i + 1)}>
        <span>{g.moves[i]}{j && <i className={`jm ${j}`}>{MARK[j]}</i>}</span>{evals?.[i] && <span className="ev tnum">{evalLabel(evals[i])}</span>}
      </button>
    );
  };
  const label = ply ? plyLabel(ply - 1 + offset, g.moves[ply - 1]) : '';
  // Until the answer arrives the clock rows are assumed for a game with a time control, so the layout holds still
  const showQuality = wantsAnalysis && !an.error && (a ? a.hasEvaluations : g.hasAnalysis);
  const showClock = wantsAnalysis && !an.error && (a ? a.hasClocks : !!g.timeControl);
  const cells = [];
  for (let i = -offset; i < g.moves.length; i += 2) {
    const n = (i + offset) / 2 + 1;
    cells.push(<span key={'n' + i} className="no">{n}.</span>);
    cells.push(i < 0 ? <span key={'e' + i} /> : cell(i));
    cells.push(g.moves[i + 1] ? cell(i + 1) : <span key={'b' + i} />);
  }
  return (
    <div className="vbody">
      <div className="vleft">
        <div className={`vstage${evals ? ' ev' : ''}`}>
          {evals && <EvalBar value={shown} flip={flip} />}
          <Board id="vboard" placement={ch.fen().split(' ')[0]} coords flip={flip} last={lm ? [lm.from, lm.to] : null} mate={matedKing(ch)} />
        </div>
        <div className="ctrls">
          <button disabled={ply === 0} onClick={() => go(0)}>⏮</button>
          <button disabled={ply === 0} onClick={() => go(ply - 1)}>◀</button>
          <button disabled={ply === g.moves.length} onClick={() => go(ply + 1)}>▶</button>
          <button disabled={ply === g.moves.length} onClick={() => go(1e9)}>⏭</button>
          <span className="sep" />
          <button onClick={() => setFlip(!flip)}>⇅</button>
        </div>
        {evals && <EvalGraph evals={evals} ply={ply} shown={shown} label={label} marks={a?.hasEvaluations ? a.plies : undefined} onPick={go} />}
        {wantsAnalysis && (an.error
          ? <div className="evgraph mtimes"><ErrorBox error={an.error} retry={() => an.refetch()} /></div>
          : !a ? (g.timeControl ? <div className="evgraph mtimes wait"><Loading text="Loading move times…" /></div> : null)
          : a.hasClocks && <MoveTimes a={a} ply={ply} flip={flip} label={label} onPick={go} />)}
      </div>
      <div className="vright">
        <div>
          <div className={`pl ${g.result === '1-0' ? 'won' : ''}`}><span className="who"><i className="sw" style={{ background: '#fff' }} /><PlayerName name={g.white} uploaded={!!g.uploadedBy} /></span><span className="elo tnum">{g.whiteRating ?? '–'}</span></div>
          <div className={`pl ${g.result === '0-1' ? 'won' : ''}`}><span className="who"><i className="sw" style={{ background: '#2a2d33' }} /><PlayerName name={g.black} uploaded={!!g.uploadedBy} /></span><span className="elo tnum">{g.blackRating ?? '–'}</span></div>
          <div className="gop" style={{ height: 'auto' }}>{g.eco && <b>{g.eco}</b>}{g.eco && ' · '}{g.opening ?? 'Unknown opening'}</div>
          <div className="pills">
            <span className="pill res">{g.result}</span>
            <span className="pill">{END_LABEL[g.endedBy]}</span>
            <EndgameChip endgame={g.endgame} as="full" />
            <span className="pill">{day(g.playedAt)}</span>
            {g.timeControl && <span className="pill">{g.timeControl}</span>}
            {g.hasAnalysis && <span className="pill">Analysed</span>}
            {g.uploadedBy && <span className="pill" style={{ background: 'var(--accent-soft)', color: '#1d4fc4' }}>Uploaded by {g.uploadedBy}</span>}
          </div>
        </div>
        <SideSummary a={a} quality={showQuality} clock={showClock} onPick={go} />
        {showQuality && <CriticalMoments a={a} ply={ply} labelOf={(p, san) => plyLabel(p - 1 + offset, san)} onPick={go} />}
        <div className="mvlist" ref={listRef}>{g.moves.length ? cells : <span style={{ gridColumn: '1/-1', color: 'var(--muted)' }}>No moves</span>}</div>
        <ManageBox g={g} />
        <div className="inline">
          <BookmarkButton labelled game={g} saved={user ? mine.data?.length ?? 0 : 0} />
          <button className="btn" style={{ flex: 1, justifyContent: 'center' }} disabled={!!g.initialFen}
            title={g.initialFen ? 'This game starts from a custom position' : undefined}
            onClick={() => explore(g.moves.slice(0, ply))}>
            Open in explorer
          </button>
        </div>
      </div>
    </div>
  );
}

// Owner or superuser controls; the backend enforces the same rule
function ManageBox({ g }: { g: GameDetail }) {
  const { user, toast, closeGame } = useApp();
  const qc = useQueryClient();
  const [mode, setMode] = useState<'none' | 'edit' | 'delete'>('none');
  const [f, setF] = useState<EditForm>(formOf(g));
  const [err, setErr] = useState('');
  const superuser = user?.role === 'superuser';
  const canEdit = !!g.uploadedBy && (g.isMine || superuser);
  const canDelete = (!!g.uploadedBy && g.isMine) || superuser;
  const refresh = () => qc.invalidateQueries({ predicate: (q) => GAME_KEYS.includes(q.queryKey[0] as string) });
  const save = useMutation({
    mutationFn: () => {
      const body = editBody(g, f);
      return Object.keys(body).length ? api.editGame(g.id, body) : Promise.resolve(g);
    },
    onSuccess: () => { setMode('none'); setErr(''); toast('Game updated'); refresh(); },
    onError: (e: Error) => setErr(e.message),
  });
  const remove = useMutation({
    mutationFn: () => api.deleteGame(g.id),
    onSuccess: () => {
      toast('Game deleted');
      closeGame();
      // Everything that lists games is refreshed, except this game itself, which is gone
      qc.invalidateQueries({ predicate: (q) => GAME_KEYS.includes(q.queryKey[0] as string) && !(q.queryKey[0] === 'game' && q.queryKey[1] === g.id) });
      setTimeout(() => qc.removeQueries({ queryKey: ['game', g.id] }), 0);
    },
    onError: (e: Error) => setErr(e.message),
  });
  if (!canEdit && !canDelete) return null;
  const who = g.isMine ? '' : ' (superuser)';
  return (
    <div className="savebox open">
      {mode === 'edit' ? (
        <>
          <div style={{ fontSize: 12, color: 'var(--muted)', marginBottom: 8 }}>Edit game{who}</div>
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 6 }}>
            <input className="in" aria-label="White" value={f.white} maxLength={50} onChange={(e) => setF({ ...f, white: e.target.value })} />
            <input className="in" aria-label="Black" value={f.black} maxLength={50} onChange={(e) => setF({ ...f, black: e.target.value })} />
            <select className="in" aria-label="Result" value={f.result} onChange={(e) => setF({ ...f, result: e.target.value as Result })}>{['1-0', '1/2-1/2', '0-1', '*'].map((r) => <option key={r}>{r}</option>)}</select>
            <input className="in" type="date" aria-label="Date played" value={f.date} onChange={(e) => setF({ ...f, date: e.target.value })} />
          </div>
          <div className="inline" style={{ marginTop: 8 }}>
            <button className="btn sm dark" disabled={save.isPending} onClick={() => save.mutate()}>Save</button>
            <button className="btn sm" onClick={() => { setMode('none'); setErr(''); setF(formOf(g)); }}>Cancel</button>
          </div>
        </>
      ) : mode === 'delete' ? (
        <div className="inline" style={{ flexWrap: 'wrap' }}>
          <span style={{ color: 'var(--muted)' }}>Delete this game for good{who}? It leaves search, the explorer and every playlist.</span>
          <button className="btn sm danger" disabled={remove.isPending} onClick={() => remove.mutate()}>Delete</button>
          <button className="btn sm" onClick={() => setMode('none')}>Cancel</button>
        </div>
      ) : (
        <div className="inline">
          <span style={{ color: 'var(--muted)', flex: 1 }}>{g.isMine ? 'Your upload' : 'Superuser'}</span>
          {canEdit && <button className="btn sm" onClick={() => setMode('edit')}>Edit</button>}
          {canDelete && <button className="btn sm danger" onClick={() => setMode('delete')}>Delete</button>}
        </div>
      )}
      {err && <div className="err">{err}</div>}
    </div>
  );
}

