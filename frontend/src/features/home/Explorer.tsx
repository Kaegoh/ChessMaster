import { useEffect, useMemo, useState } from 'react';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { api } from '../../api/client';
import type { ExplorerResponse } from '../../api/types';
import { Board } from '../../components/Board';
import { ErrorBox, Loading, nf, pct, Reveal, ResultBar, Words } from '../../components/bits';
import { boardAfter, fmtLine, parseLine, plyLabel, positionKey, tryMove } from '../../chess/line';
import { Link } from 'react-router-dom';
import { useApp } from '../../context';
import { explorerQuery, gamesPath } from '../games/filters';
import { costCaption, costLabel, costly, costTitle } from './quality';

export interface Filters {
  cls: string[];
  rmin: string;
  rmax: string;
  ev: boolean;
}
export const NO_FILTERS: Filters = { cls: [], rmin: '', rmax: '', ev: false };

export function explorerParams(fen: string | null, f: Filters): Record<string, string> {
  const p: Record<string, string> = { fen: fen ?? '', timeClass: f.cls.join(','), ratingMin: f.rmin, ratingMax: f.rmax, analysed: f.ev ? 'true' : '' };
  return Object.fromEntries(Object.entries(p).filter(([, v]) => v));
}

export function useExplorer(params: Record<string, string>, enabled = true) {
  return useQuery({ queryKey: ['explorer', params], queryFn: () => api.explorer(params), placeholderData: keepPreviousData, enabled, staleTime: 5 * 60_000 });
}

const TIME_CLASSES = ['bullet', 'blitz', 'rapid', 'classical'];

interface Props {
  path: string[];
  cur: number;
  setLine: (path: string[], cur: number) => void;
  filters: Filters;
  setFilters: React.Dispatch<React.SetStateAction<Filters>>;
}

// Opening explorer (design 5.2): move list, board and filters in a window frame
export function Explorer({ path, cur, setLine, filters, setFilters }: Props) {
  const { openGame, openings, gameId, auth } = useApp();
  const shown = path.slice(0, cur);
  const ch = useMemo(() => boardAfter(shown), [shown.join(' ')]); // eslint-disable-line react-hooks/exhaustive-deps
  const key = positionKey(ch);
  const q = useExplorer(explorerParams(cur ? key : null, filters));
  const total = useExplorer({});
  const data: ExplorerResponse | undefined = q.data;

  const [flip, setFlip] = useState(false);
  const [sel, setSel] = useState<string | null>(null);
  const [hover, setHover] = useState<number | null>(null);
  const [tab, setTab] = useState<'filters' | 'games'>('filters');
  const [input, setInput] = useState(fmtLine(path));
  const [bad, setBad] = useState<string | null>(null);
  const [typing, setTyping] = useState(false);
  const [rmin, setRmin] = useState(filters.rmin);
  const [rmax, setRmax] = useState(filters.rmax);

  // The text box follows the line unless the user is typing in it
  useEffect(() => { if (!typing) { setInput(fmtLine(path)); setBad(null); } }, [path.join(' '), typing]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { setSel(null); setHover(null); }, [key]);
  // Rating boxes apply after typing stops
  useEffect(() => {
    // Updater form keeps chip changes made while the timer ran
    const t = setTimeout(() => setFilters((f) => (rmin !== f.rmin || rmax !== f.rmax ? { ...f, rmin, rmax } : f)), 400);
    return () => clearTimeout(t);
  }, [rmin, rmax]); // eslint-disable-line react-hooks/exhaustive-deps

  // Rows from the previous position stay visible while loading but cannot be played
  const stale = q.isPlaceholderData;
  const moves = (data?.moves ?? []).flatMap((m) => {
    try {
      const mv = ch.move(m.san);
      ch.undo();
      return [{ ...m, from: mv.from, to: mv.to }];
    } catch {
      return [];
    }
  });
  const cont = moves.reduce((a, m) => a + m.games, 0);
  const hot = hover !== null && moves[hover] ? hover : moves.length ? 0 : null;
  const arrowMove = hot !== null ? moves[hot] : null;

  const play = (san: string) => {
    if (stale || !tryMove(ch, san)) return;
    ch.undo();
    const next = path[cur] === san ? path : path.slice(0, cur).concat(san);
    setTyping(false);
    setLine(next, cur + 1);
  };
  const go = (k: number) => { setTyping(false); setLine(path, Math.max(0, Math.min(path.length, k))); };
  const next = () => (cur < path.length ? go(cur + 1) : !stale && moves[0] && play(moves[0].san));

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (gameId || auth || /INPUT|SELECT|TEXTAREA/.test((document.activeElement as HTMLElement)?.tagName)) return;
      if (e.key === 'ArrowLeft') go(cur - 1);
      if (e.key === 'ArrowRight') next();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  });

  const onSquare = (sq: string) => {
    if (sel) {
      const mv = ch.moves({ square: sel as never, verbose: true }).find((m) => m.to === sq && (!m.promotion || m.promotion === 'q'));
      if (mv) { setSel(null); play(mv.san); return; }
    }
    const pc = ch.get(sq as never);
    setSel(pc && pc.color === ch.turn() && sq !== sel ? sq : null);
  };

  const op = openings?.forPath(shown) ?? null;
  const hist = ch.history({ verbose: true });
  const lm = hist[hist.length - 1];
  const targets = sel ? ch.moves({ square: sel as never, verbose: true }).map((m) => m.to) : null;
  const reached = data?.position.games ?? 0;
  const toggleCls = (c: string) => setFilters({ ...filters, cls: filters.cls.includes(c) ? filters.cls.filter((x) => x !== c) : [...filters.cls, c] });

  return (
    <section className="wrap" id="explorer">
      <Reveal className="eyebrow">Explorer</Reveal>
      <div className="sec-h"><Words text="Step through any line, one move at a time" /></div>
      <Reveal className="win" base={150}>
        <div className="bar">
          <span className="dots"><i style={{ background: '#ff5f57' }} /><i style={{ background: '#febc2e' }} /><i style={{ background: '#28c840' }} /></span>
          <span className="t">{op ? `${op.eco} · ${op.name}` : 'Opening explorer'}</span>
          <span className="acts"><button className="btn sm" onClick={() => { setFlip(false); setTyping(false); setLine([], 0); }}>Reset</button></span>
        </div>
        <div className="panes">
          <div className="pane l">
            <div className={`linebox${bad ? ' bad' : ''}`}>
              <input autoComplete="off" spellCheck={false} placeholder="Type moves: e4 e5 Nf3 …" aria-label="Moves" value={input}
                onChange={(e) => {
                  const r = parseLine(e.target.value);
                  setTyping(true);
                  setInput(e.target.value);
                  setBad(r.bad);
                  setLine(r.path, r.path.length);
                }}
                onBlur={() => setTyping(false)}
                onKeyDown={(e) => { if (e.key === 'Enter') { setTyping(false); setInput(fmtLine(path)); setBad(null); } }} />
              <button title="Clear" onClick={() => { setTyping(false); setLine([], 0); }}>✕</button>
            </div>
            <div className={`help${bad ? ' bad' : ''}`}>
              {bad ? `“${bad}” isn’t a legal move here. Showing the line up to that point.`
                : path.length ? 'Keep typing, click a move below, or move a piece on the board.' : 'e.g. “e4 e5 Nf3”, “1. d4 d5 2. c4” or “pawn e4”.'}
            </div>
            <div className="crumbs">
              <button className={`crumb${cur === 0 ? ' cur' : ''}`} onClick={() => go(0)}>Start</button>
              {path.map((s, i) => (
                <button key={i} className={`crumb${i + 1 === cur ? ' cur' : i + 1 > cur ? ' future' : ''}`} onClick={() => go(i + 1)}>{plyLabel(i, s)}</button>
              ))}
            </div>
            <div className="eco">
              {op ? <><span className="code">{op.eco}</span><div className="name">{op.name}</div></>
                : <div className="name" style={{ marginTop: 0 }}>{shown.length ? 'Unnamed line' : 'Starting position'}</div>}
              {data && (
                <div className="count"><b className="tnum">{nf(reached)}</b> {reached === 1 ? 'game' : 'games'} reached this position · {pct(reached, data.scopeGames)} of {nf(data.scopeGames)}</div>
              )}
              {reached > 0 && data && <ResultBar t={data.position} />}
            </div>
            <div className="thead"><span>Move</span><span>Played</span><span style={{ textAlign: 'right' }}>Games</span><span style={{ textAlign: 'right' }} title="Average win chance lost by the move, in engine-analysed games">Cost</span><span>Results</span></div>
            <div className={q.isFetching ? 'spin' : ''} onMouseLeave={() => setHover(null)}>
              {q.error ? <ErrorBox error={q.error} retry={() => q.refetch()} />
                : !data ? <Loading />
                : moves.length ? (
                  <>
                    {moves.slice(0, 12).map((m, i) => (
                      <button key={m.uci} className={`mrow${hot === i ? ' hot' : ''}`} style={{ '--i': i } as React.CSSProperties}
                        onClick={() => play(m.san)} onMouseEnter={() => setHover(i)}>
                        <span className="san">{m.san}</span>
                        <span className="play"><span className="pv tnum">{pct(m.games, cont)}</span><span className="tr"><i style={{ width: `${(100 * m.games) / cont}%` }} /></span></span>
                        <span className="n tnum">{nf(m.games)}</span>
                        <span className={`q tnum${costly(m.quality) ? ' bad' : ''}`} title={costTitle(m.quality) || undefined}>{costLabel(m.quality)}</span>
                        <ResultBar t={m} />
                      </button>
                    ))}
                    {moves.length > 12 && <div className="more">+ {moves.length - 12} rarer moves</div>}
                    <div className="qcap">{costCaption(moves.slice(0, 12).some((m) => m.quality))}</div>
                  </>
                ) : (
                  <div className="empty">
                    {reached ? 'Every game that reached this position ended here.' : 'No games in scope reach this position.'}
                    {cur > 0 && <><br /><button className="link" style={{ marginTop: 8 }} onClick={() => go(cur - 1)}>← Back one move</button></>}
                  </div>
                )}
            </div>
          </div>
          <div className="pane stage">
            <Board id="main" placement={ch.fen().split(' ')[0]} coords flip={flip} last={lm ? [lm.from, lm.to] : null}
              sel={sel} targets={targets} arrow={sel ? null : arrowMove ? [arrowMove.from, arrowMove.to] : null} onSquare={onSquare} />
            <div className="ctrls">
              <button title="Start" disabled={cur === 0} onClick={() => go(0)}>⏮</button>
              <button title="Back (←)" disabled={cur === 0} onClick={() => go(cur - 1)}>◀</button>
              <button title="Forward (→)" disabled={cur >= path.length && !moves.length} onClick={next}>▶</button>
              <button title="End of line" disabled={cur >= path.length} onClick={() => go(path.length)}>⏭</button>
              <span className="sep" />
              <button title="Flip board" onClick={() => setFlip(!flip)}>⇅</button>
            </div>
            <div className="turn">
              {ch.isCheckmate() ? 'Checkmate' : <><i style={{ background: ch.turn() === 'w' ? '#fff' : '#2a2d33' }} />{ch.turn() === 'w' ? 'White' : 'Black'} to move</>}
            </div>
            <div className="turn cap">
              {arrowMove && (
                <>
                  <svg width="22" height="10" viewBox="0 0 22 10"><path d="M1 5h14" stroke="rgba(24,118,62,.85)" strokeWidth="2.4" strokeLinecap="round" /><path d="M21 5l-7-4.2v8.4z" fill="rgba(24,118,62,.85)" /></svg>
                  <span>{hover !== null ? 'Showing' : 'Green arrow = most played next move'}: <b style={{ color: 'var(--text)' }}>{plyLabel(cur, arrowMove.san)}</b>, played in {pct(arrowMove.games, cont)} of games here</span>
                </>
              )}
            </div>
          </div>
          <div className="pane r">
            <div className="tabs">
              <button className={tab === 'filters' ? 'on' : ''} onClick={() => setTab('filters')}>Filters</button>
              <button className={tab === 'games' ? 'on' : ''} onClick={() => setTab('games')}>Games ({nf(reached)})</button>
            </div>
            {tab === 'filters' ? (
              <div>
                <div className="grp"><h4>Time control</h4>
                  <div className="chips">{TIME_CLASSES.map((c) => (
                    <button key={c} className={`chk${filters.cls.includes(c) ? ' on' : ''}`} onClick={() => toggleCls(c)}>{c[0].toUpperCase() + c.slice(1)}</button>
                  ))}</div></div>
                <div className="grp"><h4>Average rating</h4>
                  <div className="row">
                    <input className="in" inputMode="numeric" placeholder="Min" value={rmin} onChange={(e) => setRmin(e.target.value.replace(/\D/g, '').slice(0, 4))} />
                    <span className="dash">–</span>
                    <input className="in" inputMode="numeric" placeholder="Max" value={rmax} onChange={(e) => setRmax(e.target.value.replace(/\D/g, '').slice(0, 4))} />
                  </div></div>
                <div className="grp"><h4>Games</h4>
                  <div className="prop"><span>Only with engine analysis</span>
                    <span className="seg">
                      <button className={!filters.ev ? 'on' : ''} onClick={() => setFilters({ ...filters, ev: false })}>Off</button>
                      <button className={filters.ev ? 'on' : ''} onClick={() => setFilters({ ...filters, ev: true })}>On</button>
                    </span></div></div>
                <div className="scope">
                  <span>{data ? <><b className="tnum">{nf(data.scopeGames)}</b> of {total.data ? nf(total.data.scopeGames) : '…'} games in scope</> : '…'}</span>
                  <button className="link" onClick={() => { setRmin(''); setRmax(''); setFilters(NO_FILTERS); }}>Reset</button>
                </div>
              </div>
            ) : (
              <div>
                {data?.topGames.length ? (
                  <>
                    {data.topGames.map((g) => (
                      <button key={g.id} className="grow" onClick={() => openGame(g.id)}>
                        <div className="l1"><span>{g.white} – {g.black}</span><span>{g.result}</span></div>
                        <div className="l2">{g.whiteRating ?? '–'} vs {g.blackRating ?? '–'}{g.moveCount != null && ` · ${g.moveCount} moves`}</div>
                      </button>
                    ))}
                    <Link className="newlink" to={gamesPath(explorerQuery(shown, filters), 'rating')}>
                      {reached === 1 ? 'See this game on the Games page →' : `See all ${nf(reached)} games ${shown.length ? 'on this line' : 'on the Games page'} →`}
                    </Link>
                  </>
                ) : <div className="empty">No games on this line.</div>}
              </div>
            )}
          </div>
        </div>
      </Reveal>
    </section>
  );
}
